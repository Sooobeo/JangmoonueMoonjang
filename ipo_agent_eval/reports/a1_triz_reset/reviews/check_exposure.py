"""Match natural issuers and role candidates to historical enrollment/identity ledgers."""
import json,re
from pathlib import Path

HERE=Path(__file__).resolve().parent
REPORTS=HERE.parents[1]
read=lambda p:json.loads(p.read_text("utf-8"))
def key(s):return re.sub(r"[^0-9a-z가-힣]","",str(s or "").casefold().replace("주식회사",""))


def main():
    corpus=[]
    def add(role,case,name,ticker=None,corp=None):
        corpus.append(dict(role=role,case=case,name=name,ticker=ticker,corp_code=corp))
    for row in read(REPORTS/"a1_current/official/enrollment_expansion/roster.json")["rows"]:
        rc=row["receipt"]; firm=row["issuer"]; p=REPORTS/"a1_main/v1/issuers"/rc
        add("본평가 발행사",firm,firm,corp=row["corp_code"])
        private=read(p/"c_private.json")
        mapped=set()
        for link in private["links"].values():
            name=link["name"];ticker=link["ticker"];mapped.add(name)
            add("본평가 C 보조 후보" if link["supplementary"] else "본평가 실사용 비교기업",firm,name,ticker,
                private.get("candidate_documents",{}).get(ticker,{}).get("corp_code"))
        for i in read(p/"items.json"):
            if i["family"]=="J2" and i["target"] not in mapped:
                add("본평가 원본 J2, 동결 C 매핑 없음",firm,i["target"])
    cases={"HDMS":"HD현대마린솔루션","MELCON":"멜콘","GIGAVIS":"기가비스","MANYO":"마녀공장",
           "PHILENERGY":"필에너지","TRUEN":"트루엔"}
    for case,issuer in cases.items():
        add("개발 또는 검증 발행사",issuer,issuer)
        if case in ("HDMS","MELCON"):
            identity=read(REPORTS/"a1_current/j2/operator"/(case+"_sources.json"))
            for cid,n in identity["candidate_identity"].items():
                add("개발 원본 비교기업" if identity["candidate_items"][cid] else "개발 보조 후보",issuer,n)
        else:
            priv=read(REPORTS/"a1_current/validation_roles"/case/"c_private.json")
            for v in priv["links"].values():
                add("검증 보조 후보" if v["supplementary"] else "검증 원본 비교기업",issuer,v["name"],v["ticker"])
    ext=HERE.parent/"natural"
    result=[]
    def check(issuer,role,name,ticker=None,corp=None):
        hit=[]
        for v in corpus:
            how=[]
            if v["corp_code"] and corp and v["corp_code"]==corp:how.append("DART 법인코드")
            if v["ticker"] and ticker and v["ticker"].upper()==ticker.upper():how.append("거래소 종목코드")
            if key(v["name"])==key(name):how.append("정규화 법인명")
            if how:hit.append({**v,"match":how})
        result.append(dict(issuer=issuer,role=role,name=name,ticker=ticker,corp_code=corp,hits=hit))
    rows=read(HERE/"natural/extension_documents.json")
    for p in sorted((ext/"issuers").glob("*/c_private.json")):
        rc=p.parent.name;src=next(x for x in rows if x["receipt"]==rc)
        check(src["issuer"],"새 발행사",src["issuer"],corp=src["corp_code"])
        v=read(p)
        for c in v["links"].values():
            ticker=c["ticker"];doc=v["candidate_documents"][ticker]
            check(src["issuer"],"신규 표본의 원 비교기업" if c["is_original"] else "신규 표본의 보조 후보",c["peer"],
                  ticker,doc.get("corp_code"))
    out=HERE/"법인과_후보_중복_대조.json"
    out.write_text(json.dumps({"scope":"37 본평가 발행사와 원본 J2/가림 후보, 2 개발·4 검증 발행사 및 가림 후보. 순위·기준표·역할 답변 미열람.",
        "historical_records":len(corpus),"historical_identity_rows":corpus,"matches":result},ensure_ascii=False,indent=2)+"\n","utf-8")
    for x in result:
        if x["hits"]:print(x["issuer"],x["name"],x["hits"])
    print("rows",len(result),"historical",len(corpus))


if __name__=="__main__":main()
