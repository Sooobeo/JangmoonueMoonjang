"""Check proposed W12 probes against source passages before inspecting any W13 results."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import fitz

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
WORK=HERE.parent
EXTRA=ROOT.parent/"extra dataset"

# Operator reading of the entire matched passage. These observations only describe the filing.
NOT_CRITERIA={
    "01217245-P01":"발행사 자체 수출 비중을 설명하는 수치다.",
    "01540903-P01":"연결 제거 후 매출 비중이 100%를 넘은 회계 설명이다.",
    "01880139-P04":"PER 이상치 배제 문장을 흑자 요건으로 잘못 분류했다.",
    "00618173-P02":"발행사의 과거 순이익 흑자 이력이다.",
}
SAME_RULE={"01217245-P05":"01217245-P04","01880139-P02":"01880139-P01"}
# As printed, all these specific rules exclude values strictly below/above the endpoints.
MULTIPLES={"00185301-P02":(10,40),"00683061-P01":(10,45),"00683061-P02":(10,50),
           "01445024-P01":(10,50),"01749559-P01":(5,50),"01880139-P01":(10,None),
           "01880139-P02":(10,50),"00618173-P01":(5,70)}


def flat(s):
    return re.sub(r"[\W_]+","",s).casefold()


def main():
    roster=json.loads((WORK/"enrollment/roster.json").read_bytes())
    result=[]
    for row in roster["records"]:
        pdf=ROOT/row["pdf_path"]
        assert hashlib.sha256(pdf.read_bytes()).hexdigest()==row["pdf_sha256"]
        with fitz.open(pdf) as doc:
            pages={i:flat(p.get_text()) for i,p in enumerate(doc,1)}
        d=EXTRA/("IPO_dataset_"+row["date"][:4])/"IPO_dataset/cases"/row["case_id"]
        probes=json.loads((d/"probes.json").read_bytes())["items"]
        raw=next((d/"A0_원문").glob("01_*.md")).read_text(encoding="utf8")
        original=flat(raw)
        for p in probes:
            key=p["item_id"]; quote=p["matched_text"]; token=flat(quote)
            hits=[i for i,s in pages.items() if token in s]
            out={"receipt":row["receipt"],"issuer":row["issuer"],"cohort":row["cohort"],"probe_id":key,"rule":p["rule"],
                 "kind":p["relation"],"quote":quote,"original_markup_match":token in original,"pdf_exact_normalized_pages":hits,
                 "source_file":str((d/"probes.json").relative_to(ROOT.parent))}
            if key in NOT_CRITERIA:
                out.update(disposition="선정 요건으로 사용 제외",reason=NOT_CRITERIA[key])
            elif key in SAME_RULE:
                out.update(disposition="동일 요건의 다른 문맥",related=SAME_RULE[key])
            elif key.startswith("00683061-P0") and key in MULTIPLES:
                out.update(disposition="공시 내 PER 상한의 서로 다른 표현",reason="요약표 45배·상세표 50배를 각각 보존")
            elif p["relation"]=="문턱":
                out.update(disposition="근거 확인 대상 선정 요건")
            else:
                out.update(disposition="방향 문항 후보·두 역할 근거 대조 필요")
            if key in MULTIPLES:
                lo,hi=MULTIPLES[key]
                thresholds=[(lo-.01,False),(lo+.01,True)]
                if hi:thresholds.extend([(hi-.01,True),(hi+.01,False)])
                out["operator_threshold_check"]=[{"per":round(x,2),"within":x>=lo and (hi is None or x<=hi)}
                                                 for x,expected in thresholds]
                assert all(t["within"]==ex for t,(_,ex) in zip(out["operator_threshold_check"],thresholds))
            result.append(out)
    assert len({r["probe_id"] for r in result})==len(result)
    assert all(r["original_markup_match"] for r in result)
    report={"records":result,"total":len(result),"by_kind":dict(Counter(r["kind"] for r in result)),
            "dispositions":dict(Counter(r["disposition"] for r in result)),
            "physical_locator_available":sum(bool(r["pdf_exact_normalized_pages"]) for r in result),
            "T2_rows_with_boundary_substitution":sum("operator_threshold_check" in r for r in result),
            "scope":"연구자에 의한 후보 규칙 검산. A0·C 또는 A1의 신호·성과로 집계하지 않는다."}
    (HERE/"probe_source_audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print({k:v for k,v in report.items() if k!="records"})

if __name__=="__main__":main()
