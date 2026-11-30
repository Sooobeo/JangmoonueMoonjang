"""Link previously sealed, independently graded originals to subsequent amendments."""
import csv
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
import httpx
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[2]
EXTRA = REPORTS.parents[1] / "extra dataset"
def read(path):
    return json.loads(path.read_bytes())
def csvrows(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def amended(case):
    receipt, original = case["amendment"],case["receipt"]
    folder=HERE/"amended"/original
    folder.mkdir(parents=True, exist_ok=True)
    dst=folder/(receipt+".pdf")
    if not dst.exists():
        with httpx.Client(headers={"User-Agent":"Mozilla/5.0"},follow_redirects=True,transport=httpx.HTTPTransport(retries=2)) as session:
            url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
            home=session.get(url,timeout=30)
            home.raise_for_status()
            soup=BeautifulSoup(home.content,"html.parser",from_encoding="utf-8")
            family={r.get("value","")[6:]: "".join(r.stripped_strings) for r in soup.select("#family option")}
            assert original in family and ("[정정]" in family[receipt] or "[기재정정]" in family[receipt])
            doc=re.search(r"openPdfDownload\('"+receipt+r"',\s*'(\d+)'",home.text)[1]
            query=f"?rcp_no={receipt}&dcm_no={doc}"
            base="https://dart.fss.or.kr/pdf/download/"
            data=session.get(base+"pdf.do"+query,headers={"Referer":base+"main.do"+query},timeout=60)
            data.raise_for_status()
            if not data.content.startswith(b"%PDF"):
                raise ValueError("DART did not serve PDF: "+BeautifulSoup(data.content[:1600],"html.parser").get_text(strip=True)[:130])
            dst.write_bytes(data.content)
    terms={"산일전기":["주식보상비용"],"레뷰코퍼레이션":["무형고정자산상각비"],
           "액스비스":["연환산"],"워트":["HPSP","테크윙"],"스톰테크":["쿠쿠홈시스","코웨이"]}[case["issuer"]]
    evidence=[]
    with fitz.open(dst) as doc:
        for pg,page in enumerate(doc,1):
            lines=[" ".join(t.split()) for t in page.get_text(sort=True).splitlines() if t.strip()]
            for i,t in enumerate(lines):
                if not any(s in t.replace(" ","") for s in terms):continue
                evidence.append({"page":pg,"line":i+1,"excerpt":"\n".join(lines[max(i-2,0):i+3])})
    (folder/"locations.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf8")
    return dict(receipt=original,amendment=receipt,issuer=case["issuer"],pdf_sha256=sha(dst),matched_keyword_locations=len(evidence))


def section(case):
    """Look up the Korean valuation section by the official English DART table of contents."""
    original,receipt=case["receipt"],case["amendment"]
    folder=HERE/"amended"/original
    folder.mkdir(exist_ok=True,parents=True)
    page=folder/"valuation.html"
    official="https://englishdart.fss.or.kr"
    landing=official+"/dsbh001/main.do?rcpNo="+receipt
    with httpx.Client(headers={"User-Agent":"Mozilla/5.0"},follow_redirects=True,timeout=40) as c:
        cache=folder/"toc.html"
        if not cache.exists():
            raw=c.get(landing);raw.raise_for_status()
            cache.write_bytes(raw.content)
        txt=cache.read_text(encoding="utf8")
        family=BeautifulSoup(txt,"html.parser").select("#family option")
        assert any(o.get("value")=="rcpNo="+original for o in family)
        current=next(o for o in family if o.get("value")=="rcpNo="+receipt)
        assert any(k in current.get_text().lower() for k in ("amend","correct","updat","revis","정정"))
        parts=re.split(r"var node\d+\s*=\s*\{\};",txt)
        fields=next(dict(re.findall(r"node\d+\['(\w+)'\]\s*=\s*\"([^\"]*)\"",part))
                    for part in parts if re.search(r"\['text'\]\s*=\s*\"IV\.\s*(인수인의\s*의견|Underwriter)",part))
        params={k:fields[k] for k in ("rcpNo","dcmNo","eleId","offset","length","dtd")}
        assert params["rcpNo"]==receipt
        url=str(httpx.URL(official+"/report/eng/viewer.do",params=params))
        if not page.exists():
            resp=c.get(url,headers={"Referer":landing});resp.raise_for_status()
            body=BeautifulSoup(resp.content,"html.parser",from_encoding="utf8").get_text()
            if "PER" not in body or len(body)<2000:raise ValueError("No issuer valuation evidence in official viewer")
            page.write_bytes(resp.content)
    return {"receipt":original,"amendment":receipt,"issuer":case["issuer"],"viewer_url":url,"source_sha256":sha(page)}


def main():
    historical=REPORTS/"a1_main/v1/analysis/results.json"
    assert sha(historical)=="236d44e250052d85e8b9ba34abb827140eaffb02c79051e977ffc0737c71efb7"
    main=read(historical)
    roster={r["receipt"]:r for r in read(REPORTS/"a1_current/official/enrollment_expansion/roster.json")["rows"]}
    material=read(REPORTS/"a1_postmortem/work/statistics/material_issues.json")
    case_index={r["rcept_no"]:r for r in csvrows(next(EXTRA.rglob("index.csv")))}
    summary=next(EXTRA.rglob("산정근거_정정요약.csv"))
    summaries=csvrows(summary)
    diffs={r["case_id"]:r for r in summaries}
    assert len(diffs)==len(summaries)
    rows=[]
    for row in main["issuers"]:
        rec=row["case"]; match=case_index.get(rec)
        info={"receipt":rec,"issuer":row["issuer"],"covered":match is not None,
              "major_items":[x["id"] for x in material if x["receipt"]==rec]}
        if match:
            assert match["corp_code"]==roster[rec]["corp_code"]
            cid=match["case_id"]; m=diffs[cid]
            info.update(case_id=cid,amendments=int(m["기재정정_횟수"]),amendment=m["비교한_정정본_접수번호"])
            diff=summary.parent/"산정근거_정정비교"/(cid+".diff")
            if diff.is_file():
                txt=diff.read_text(encoding="utf8").splitlines()
                info.update(changed_lines=sum(t[:1] in "+-" and t[:3] not in ("+++","---") for t in txt),diff_sha256=sha(diff))
                assert info["changed_lines"]==int(m["바뀐_줄_수"])
        rows.append(info)
    targets=[r for r in rows if r["covered"] and r["major_items"] and r["amendment"]]
    def fetch(case):
        errors=[]
        for attempt in range(3):
            try:
                return section(case) if attempt<2 else amended(case)
            except (httpx.HTTPError,ValueError,AssertionError,StopIteration) as exc:
                errors.append(type(exc).__name__+" "+str(exc)[:180])
                time.sleep(1+attempt)
        return {"receipt":case["receipt"],"amendment":case["amendment"],"retrieval_errors":errors}
    with ThreadPoolExecutor(max_workers=2) as pool:
        pdfs=list(pool.map(fetch,targets))
    evidence={"scope":"기존 37곳의 동결 이후 보조 분석","baseline_sha256":sha(historical),
              "original_cases":len(rows),"matched_receipts":sum(r["covered"] for r in rows),
              "amendments_available":sum(bool(r.get("amendment")) for r in rows),
              "matched_confirmed_issues":sum(len(r["major_items"]) for r in targets),
              "original_confirmed_issues":len(material),"rows":rows,"verified_pdfs":pdfs}
    assert len(rows)==len(roster)==len({r["receipt"] for r in rows})
    assert set(x["id"] for x in material)=={i for r in main["issuers"] if r["status"]=="COMPARED" for i in r["material"]}
    (HERE/"amendments.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf8")
    print({k:v for k,v in evidence.items() if not isinstance(v,list)})

if __name__=="__main__":
    main()
