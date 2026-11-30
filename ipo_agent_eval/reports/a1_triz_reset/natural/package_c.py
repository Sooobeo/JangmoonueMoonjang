"""Prepare role packets and the private page-level evidence index. No model calls."""
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

import fitz

import prepare_c as m
from ipo_eval.blind_reviewer import load_packet


def compact(s):
    return "".join(s.split()).casefold()


def official_foreign():
    specs={
        "EssilorLuxottica":("EL.PA","Essilor.pdf","2026-10-20","2026.09",
             "https://www.essilorluxottica.com/api/getCapContent?id=307258&download=false",
             [("business",2,"Optical and sun banners both positively contributed to the overall performance.","안경 및 선글라스 소매 채널이 모두 실적에 기여했다."),
              ("business",2,"In lenses, innovation continued to drive the category’s performance","렌즈 사업에서 혁신 제품이 이 제품군의 실적을 뒷받침했다."),
              ("financials",2,"Professional Solutions 3,393 3,223","2026년 3분기 전문가 대상 사업 매출 3,393백만 유로."),
              ("financials",2,"Direct to Consumer 4,093 3,644","2026년 3분기 소비자 직접 판매 매출 4,093백만 유로.")]),
        "Fielmann Group":("FIE.DE","Fielmann.html","2026-11-05","2026.09",
             "https://www.fielmann-group.com/en/newsroom/detail/fielmann-group-accelerates-q3-sales-growth-to-51-supported-by-price-leadership-and-network-expansion",
             [("business","About the Group","primary eyecare services, eyewear, contact lenses and hearing aids","기초 안과 진료 서비스, 안경, 콘택트렌즈 및 보청기를 취급한다."),
              ("business","About the Group","an omnichannel platform consisting of digital sales channels and about 1,300 stores","디지털 판매 채널과 약 1,300개 매장을 결합한 유통망을 운영한다."),
              ("financials","9M/2026","International sales increased by +4.4% and accounted for 39% of Group sales.","2026년 1~9월 해외 매출이 그룹 매출의 39%를 차지했다.")]),
        "JINS Holdings":("3046.T","JINS.pdf","2026-10-09","2026.08",
             "https://www2.jpx.co.jp/disc/30460/140120261009548555.pdf",
             [("business",5,"レンズ・フレームともに高単価商品が好調だった","일본 내 안경 사업에서 고단가 렌즈와 안경테의 판매가 양호했다."),
              ("business",5,"国内店舗数は591店舗","일본 내 매장 수는 591개다."),
              ("financials",5,"国内アイウエア事業 84,707百万円 76.2％","2026년 8월 결산연도 일본 내 안경 사업 매출 84,707백만 엔, 전체의 76.2%."),
              ("financials",5,"海外アイウエア事業 26,512百万円 23.8％","같은 결산연도 해외 안경 사업 매출 26,512백만 엔, 전체의 23.8%.")])
    }
    result={}
    for name,(ticker,file,pub,period,url,rows) in specs.items():
        path=m.SOURCE/"foreign"/file;blob=path.read_bytes();facts={"business":[],"financials":[]}
        for field,loc,original,rendered in rows:
            if file.endswith(".pdf"):
                with fitz.open(path) as pdf: txt=pdf[loc-1].get_text(sort=True)
            else:txt=m.doc(blob).get_text(" ",strip=True)
            assert compact(original) in compact(txt),(name,original)
            facts[field].append(dict(field=field,quote=original,text=rendered,physical_page=loc if isinstance(loc,int) else None,
                       location=str(loc),period=period,receipt=file,sha256=m.digest(blob),url=url,published=pub,
                       precision="day",snapshot=path.relative_to(m.BASE).as_posix(),
                       translation="독립 자료 편집자의 한국어 번역. 표 안의 기간·단위 머리글을 함께 표기."))
        result[name]=(ticker,facts,{"published":pub,"period":period,"url":url,
            "snapshot":path.relative_to(m.BASE).as_posix(),"sha256":m.digest(blob)})
    return result


def explicit_rows(report,numbers):
    sec=next(x for x in report["sections"] if compact(x["section"]).startswith("2.주요제품"))
    path=m.BASE/sec["snapshot"]; soup=m.doc(path.read_bytes())
    els=soup.select("p,tr")
    def txt(i):return m.clean(els[i-1].get_text(" ",strip=True))
    return [{**sec,"period":report["period"],"receipt":report["receipt"],"published":report["published"],"precision":"day",
             "location":sec["section"]+" / tr "+str(i),"quote":txt(i),"table_headers":[txt(j) for j in numbers[:-2]]}
            for i in numbers[-2:]]


@lru_cache
def page_cache(receipt, section):
    path=m.SOURCE/"pdf_source"/(receipt+".pdf")
    section=re.sub(r"\s","",section)
    with fitz.open(path) as doc:
        toc=doc.get_toc()
        begin=next((p for level,t,p in toc if compact(t)==section),1)
        end=next((p for level,t,p in toc if level<=2 and p>begin),min(begin+20,len(doc)))
        return [(p,compact(doc[p-1].get_text(sort=True))) for p in range(begin,min(end+1,len(doc)+1))]


def pdf_match(fact):
    body=compact(fact["quote"])
    pages=page_cache(fact["receipt"],fact["section"])
    # HTML rows and PDF text can interleave table cells across columns.
    pieces={body[i:i+9] for i in range(0,max(1,len(body)-8),4)} if len(body)>=9 else {body}
    ranks=sorted(((sum(w in full for w in pieces),p) for p,full in pages),key=lambda x:(-x[0],x[1]))
    if not ranks or ranks[0][0]==0:
        nums=re.findall(r"[0-9]{1,3}(?:,[0-9]{3})+",body)
        ranks=sorted(((sum(w in full for w in nums),p) for p,full in pages),key=lambda x:(-x[0],x[1]))
    if not ranks or not ranks[0][0]:
        raise ValueError(("PDF page alignment failed",fact["receipt"],fact["location"],body[:45]))
    return ranks[0][1]


def domestic(name,ticker,cutoff):
    rpt=m.read(m.SOURCE/"reports"/cutoff/ticker/"report.json")
    facts=m.prep.report_facts(rpt)
    # Remove HTML header rows and parent/affiliate financial statements that do
    # not identify a product. Use first product rows in published order instead.
    facts["business"]=[r for r in facts["business"] if not (len(r["quote"])<60 and
        r["quote"].endswith(("회사명 주요사업","주요 서비스","사업부문의 구분")))]
    if name in ["농심","엠에스씨"]:
        ix={"농심":[5,6,7,8],"엠에스씨":[4,5,6,7]}[name]
        facts["financials"]=explicit_rows(rpt,ix)
    if name=="하림지주":
        # The first product table represents one subsidiary, while the parent
        # operates across multiple segments. The consolidated segment table has
        # the correct scope for this holding company.
        sec=rpt["sections"][0];tb=m.doc((m.BASE/sec["snapshot"]).read_bytes()).select("p,tr")
        headers=[m.clean(tb[j-1].get_text(" ",strip=True)) for j in [22,23,24]]
        facts["financials"]=[{**sec,"period":rpt["period"],"receipt":rpt["receipt"],"published":rpt["published"],"precision":"day",
                             "location":sec["section"]+" / tr "+str(i),"quote":m.clean(tb[i-1].get_text(" ",strip=True)),
                             "table_headers":headers,"section_heading_quote":"내부거래 제거 전 사업부문별 매출"} for i in [25,26]]
    for field,rows in facts.items():
        for fact in rows:
            fact["physical_page"]=pdf_match(fact)
            fact["pdf_snapshot"]="c_source/pdf_source/"+rpt["receipt"]+".pdf"
            fact["pdf_sha256"]=m.digest((m.BASE/fact["pdf_snapshot"]).read_bytes())
            if field=="financials" and " / tr " in fact["location"]:
                elements=m.doc((m.BASE/fact["snapshot"]).read_bytes()).select("p,tr")
                before=int(fact["location"].split(" / tr ")[1])-1
                for el in reversed(elements[max(0,before-24):before]):
                    match=re.search(r"단\s*위\s*[:：]\s*(?:백만원|천원|억원|원)(?:\s*,\s*%)?",el.get_text(" ",strip=True))
                    if match:
                        fact["table_headers"]=[match[0],*fact.get("table_headers",[])]
                        break
    return ticker,facts,rpt


def issuer_facts(rc,row,fields):
    path=m.FILE_DIR/"filings_source"/(rc+".pdf")
    with fitz.open(path) as doc:
        base=m.prep.issuer_facts(row,doc)
        # Keep contiguous public table headers including their preceding row,
        # even when the corresponding income line continues on the next page.
        headers={
            "20261110000330":[(339,"(2026년 3분기말)"),(340,"지배지분으로 귀속되는 이익")],
            "20261112000748":[(437,"(2026.01.01")],
            "20261117000140":[(338,"2026년도 3분기"),(338,"지배기업 소유주지분")],
            "20261117000221":[(322,"2026년 3분기")],
        }
        for page,token in headers[rc]:
            lines=doc[page-1].get_text(sort=True).splitlines()
            matches=[line.strip() for line in lines if compact(token) in compact(line)]
            assert matches,(rc,token)
            new={**base[-1],"quote":matches[-1] if token=="지배기업 소유주지분" else matches[0],"physical_page":page}
            idx=next((i for i,r in enumerate(base) if "이익" in r["quote"] and len(r["quote"])<120),len(base))
            base.insert(idx,new)
        for r in base:
            r["snapshot"]=path.relative_to(m.BASE.parent).as_posix()
            r["snapshot_root"]="reports/a1_triz_reset"
    return base


def build_all():
    active=m.read(m.SOURCE/"selection.json");fore=official_foreign()
    docs={r["receipt"]:r for r in m.read(m.FILE_DIR/"extension_documents.json")}
    # Known issuer and branded products are substituted before any packet can be sent.
    extra=("브레라 해리메이슨 서포트라이트 ToKpay ToKmarket 카나브 듀카브 투베로 듀카로 카브 게보린 플래리스 "
        "듀오로반 그로트로핀 모티리톤 케이캡 로바젯 아킨지오 바이오아스트릭스 타우로린 페르본 하메론 티어린프리 "
        "갤럭시아콘 BillGate 빌게이트 Galaxiacon CashGate 캐시게이트 머니트리 아가방 락피쉬 Rockfish Weatherwear "
        "clor 에뜨와 디어베이비 신라면 안성탕면 새우깡 포테토칩 양파링 삼양로지스틱스 라운드어스 하림닭고기 "
        "하림너겟 하림사료 삼진어묵 박재덕").split()+["AU BRANDZ HANGZHOU TRADING","동아쏘시오홀딩스","동아제약",
        "HK inno.N","ROCKFISH WEATHERWEAR","한미약품","AAD","FIE.DE","EL.PA","3046.T",
        "이가탄F","메이킨Q","컨디션","헛개수","비원츠","한일약품","알포틴연질캡슐","자이데나","스티렌",
        "슈가논","가스터","박종수","아가방앤컴퍼니","아펙스","디자인스킨","에이앤씨아시아","AGABANG U.S.A.",
        "연태아가방복식유한공사","북경아가방무역유한공사","퓨토","NONGSHIM USA, INC.","SHANGHAI NONGSHIM FOODS CO., LTD.",
        "NONGSHIM","ZENNAR LIMITED","Moneytree","삼양제분","삼양라운드어스","육포깡","누룽지팝","고메포테토","포스에스엠"]
    for rc,cutoff,proof,tasks in active:
        folder=m.BASE/"issuers"/rc;issuer,peers=m.CASES[rc];d=docs[rc]
        brands=set(extra+[issuer,*peers]+[n for n,t in tasks])
        records={name:domestic(name,ticker,cutoff) for name,ticker in tasks}
        if rc=="20261112000748":records.update(fore)
        pkt={"issuer_evidence":[],"candidates":[]};links={};sources={};files={}
        def add(claims,field):
            out=[]
            for f in claims:
                eid="E"+str(len(sources)+1); fact={**f,"field":field}
                original=fact.get("text") or m.clean(fact["quote"])
                pre={}
                def redact(term):
                    pre[term[0]]="[기업]"
                    return "[기업]"
                pattern="|".join(m.prep.alias_pattern(b) for b in sorted(brands,key=len,reverse=True) if b)
                fact["text"]=re.sub(pattern,redact,original,flags=re.I)
                visible,masked=m.prep.mask(fact,brands)
                assert len(visible)<=350
                out.append({"evidence_id":eid,"text":visible});sources[eid]={**f,"field":field,"masked_excerpt":visible,"redactions":{**pre,**masked}}
            return out
        pkt["issuer_evidence"]=add(issuer_facts(rc,{**d,"date_kst":cutoff},None),"issuer")
        for i,(name,(ticker,facts,document)) in enumerate(sorted(records.items(),key=lambda v:m.digest((rc+"/"+v[1][0]).encode())),1):
            cid="C"+str(i)
            links[cid]={"peer":name,"name":name,"ticker":ticker,"item_id":None,
                        "is_original":name in peers,"supplementary":name not in peers}
            files[ticker]=document
            pkt["candidates"].append({"candidate_id":cid,"business":add(facts["business"],"business"),
                                      "financials":add(facts["financials"],"financials"),"multiples":[]})
        assert sum(v["supplementary"] for v in links.values())==1
        assert {v["peer"] for v in links.values() if not v["supplementary"]}==set(peers)
        assert all(c["business"] for c in pkt["candidates"])
        text=compact(json.dumps(pkt,ensure_ascii=False))
        assert all(compact(x) not in text for x in [*peers,issuer,rc,"http://","https://","공모가","비교기업","최종선정"])
        assert all(str(f["published"]).replace("-","")[:8] < rc[:8] for f in files.values())
        private={"receipt":rc,"cutoff":cutoff,"sector":proof["application"],"market_search":proof,"links":links,
            "sources":sources,"candidate_documents":files,"candidate_issues":[],
            "identifiability":"상호와 브랜드는 가림. 고유 제품 조합·금액으로 법인을 추정할 가능성은 남는다."}
        m.dump(folder/"c_private.json",private);m.dump(folder/"c.json",pkt)
        load_packet(folder/"c.json",m.digest((folder/"c.json").read_bytes()))
        m.dump(folder/"c_status.json",{"receipt":rc,"ready":True,"original_j2":len(peers),"original_with_business":len(peers),
            "issuer_excerpts":len(pkt["issuer_evidence"]),"supplementary_ticker":proof["first_eligible"]["종목코드"],
            "excluded_j2":[],"reasons":[],"sha256":m.digest((folder/"c.json").read_bytes()),
            "candidate_count":len(links),"sources":len(sources)})
        print(rc,len(links),len(sources),flush=True)


if __name__=="__main__":build_all()
