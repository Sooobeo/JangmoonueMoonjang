"""Recheck each previously confirmed issue against actual rows of the official last amendment."""
from bs4 import BeautifulSoup
from amendments import HERE, EXTRA, REPORTS, read, sha
import json
import re

def norm(x):
    return re.sub(r"[^0-9A-Z가-힣]", "", x.upper())

SPECS={
    "20240621000553":("주식보상비용 일회성 비용",["6,827,412,000"],"주식보상비용의 가산 유지. 최초 주석 6,872백만원에서 마지막 정정 주석 6,827백만원으로 설명 수치 변경"),
    "20230823000258":("2023년 반기 LTM 무형고정자산상각비",["685,567,560"],"무형고정자산상각비 685,567,560원의 가산"),
    "20230912000404":("구분",["HPSP","유니셈","에프에스티","테크윙"],"최종 PER 표에 HPSP와 테크윙 포함"),
    "20230918000204":("구분",["한독크린텍","피코그램","쿠쿠홈시스","코웨이"],"최종 PER 표에 쿠쿠홈시스와 코웨이 포함"),
    "20251223000517":("적용 재무수치",["2025년 3분기 연환산 기준 순이익"],"2025년 3분기 연환산 이익 적용"),
}

def main():
    document=read(HERE/"amendments.json")
    index={r["receipt"]:r for r in document["rows"] if r["covered"] and r["major_items"]}
    comparisons=[]
    for official in document["verified_pdfs"]:
        n=official["receipt"]; row=index[n]
        p=HERE/"amended"/n/"valuation.html"
        assert sha(p)==official["source_sha256"]
        html=BeautifulSoup(p.read_bytes(),"html.parser",from_encoding="utf8")
        folder=next(EXTRA.glob("IPO_dataset_*/IPO_dataset/cases/"+row["case_id"]))
        original=next((folder/"A0_원문").glob("01_*.md"))
        old=original.read_text(encoding="utf8").splitlines()
        label,tokens,fact=SPECS[n]
        def matches(t):return all(norm(k) in norm(t) for k in [label,*tokens])
        if n=="20240621000553":
            a=[(i," ".join(old[i-1:i+2])) for i in range(1,len(old)) if
               "주식보상비용" in old[i-1] and "6,872" in " ".join(old[i-1:i+2])]
        else:
            a=[(i,t) for i,t in enumerate(old,1) if matches(t)]
        b=[]
        for i,tr in enumerate(html.select("tr"),1):
            t=" ".join(tr.stripped_strings)
            if not matches(t):continue
            if n in ("20230912000404","20230918000204") and "PER" not in tr.find_parent("table").get_text().upper():continue
            b.append((i,t))
        assert a and b,(n,len(a),len(b))
        oa=min(a,key=lambda z:len(z[1]));ob=min(b,key=lambda z:len(z[1]))
        comparisons.append(dict(issuer=row["issuer"],receipt=n,amendment=official["amendment"],issue_ids=row["major_items"],
            focal_choice=fact,status="확인한 판단 요소 유지",original_row=oa,amended_row=ob,
            original_sha256=sha(original),amendment_sha256=sha(p),official_url=official["viewer_url"]))
    out={"issuer_count":len(comparisons),"issues_with_focal_choice_retained":sum(len(r["issue_ids"]) for r in comparisons),
         "issue_denominator":len(read(REPORTS/"a1_postmortem/work/statistics/material_issues.json")),
         "scope":"기존 등급이 지적한 선택 또는 적용 금액의 존속을 대조했다. 정정 경위나 심사자 판단·설명 변경 여부는 별도다.",
         "cases":comparisons}
    (HERE/"amendment_issue_comparison.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
    print(out["issuer_count"],out["issues_with_focal_choice_retained"])

if __name__=="__main__":main()
