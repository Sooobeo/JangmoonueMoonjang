"""Reproduce the three design checks per experimental stage from frozen sources and responses."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import sqlite3

import fitz

HERE=Path(__file__).resolve().parent
WORK=HERE.parent
EXP=WORK/"experiment"
ROOT=HERE.parents[3]
def read(p):
    return json.loads(p.read_bytes())
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def flat(s):
    return "".join(s.split())


def main():
    roster=read(WORK/"enrollment/roster.json")
    rows=roster["records"]
    assert len(rows)==len({r["corp_code"] for r in rows})==len({r["receipt"] for r in rows})
    assert roster["status"]=="frozen" and all(all(r["eligibility"]["checks"].values()) for r in rows)
    assert sha(WORK/"enrollment/roster.json")==read(EXP/"protocol.json")["roster_sha256"]
    receipts={r["receipt"] for r in rows}
    items,checked_quotes=0,0
    for r in rows:
        folder=EXP/"issuers"/r["receipt"]
        spec=read(folder/"basis_release.json")
        assert spec["receipt"]==r["receipt"] and sha(ROOT/r["pdf_path"])==r["pdf_sha256"]==spec["sha256"]
        assert sha(folder/"basis.json")==read(folder/"basis_review.json")["draft_sha256"]
        with fitz.open(ROOT/r["pdf_path"]) as pdf:
            pg={}
            for i,q in enumerate(spec["items"],1):
                assert q["id"]==f'{r["receipt"]}-{i:02d}' and q["pages"]
                first=q["pages"][0]
                if first not in pg:pg[first]=flat(pdf[first-1].get_text(sort=True))
                assert flat(q["quote"]) in pg[first]
                checked_quotes+=1
        items+=len(spec["items"])
    input_review=read(EXP/"c_input_audit.json")
    input_checks={}
    for key, base in (("canonical", EXP), ("exploratory", EXP/"exploratory")):
        audit = input_review[key]
        assert len(audit)==len(receipts) and {r["receipt"] for r in audit}==receipts
        verified_excerpts=0
        for record in audit:
            assert "audit_error" not in record, record
            folder=base/"issuers"/record["receipt"]
            released=(folder/"c.json").is_file()
            assert record["ready"]==released, record["receipt"]
            if released:
                assert sha(folder/"c.json")==record["sha256"]
                assert sum(record["source_checks"].values())==record["excerpts"]>0
                verified_excerpts+=record["excerpts"]
            else:
                assert record["reasons"]
        input_checks[key]={"registered":len(audit),"released":sum(r["ready"] for r in audit),"verified_excerpts":verified_excerpts}
    answer_counts=Counter()
    transport=[]
    faults=[]
    for root in (EXP,EXP/"exploratory"):
        dbpath=root/"ledger.sqlite3"
        if not dbpath.is_file():continue
        db=sqlite3.connect("file:"+str(dbpath)+"?mode=ro",uri=True)
        log=db.execute("SELECT a.stage,a.request,a.request_hash,o.body,o.body_hash,o.status FROM attempt a LEFT JOIN outcome o USING(id)").fetchall()
        db.close()
        for stage,req,r_hash,body,b_hash,status in log:
            assert hashlib.sha256(req).hexdigest()==r_hash
            if body is not None:assert hashlib.sha256(body).hexdigest()==b_hash
            payload=json.loads(req)
            assert not payload.get("tools") and payload.get("model")=="gpt-6.1-terra"
            transport.append((root.name,stage,status))
        for p in (root/"terra").glob("*/roles.json"):
            linked=read(p)
            assert linked["A0"]["id"]!=linked["C"]["id"]
            answer_counts[root.name]+=1
        for p in (root/"triz").glob("*/signals.json"):
            g=read(p)
            assert set(g["strong_candidates"])<=set(g["dual_accepts"])
            assert all(s["item_id"] in g["strong_candidates"] for s in g["signals"])
            if g["valid_violation"]:
                assert any(v.get("expectation_review",{}).get("method")=="independent_human" for v in g["records"].values())
        for p in (root/"stage_errors").glob("*/*.json"):
            faults.append({"scope":root.name,"receipt":p.parent.name,"file":p.name,"reason":read(p).get("reason")})
    seals=0
    sealed_item_count=0
    for p in (EXP/"blind").glob("*/sealed.json"):
        original=read(EXP/"issuers"/p.parent.name/"items.json")
        assert {r["id"] for r in original}==set(read(p)["grades"])
        seals+=1
        sealed_item_count+=len(original)
    omitted=read(HERE/"grade_missingness.json")
    assert checked_quotes==sealed_item_count+omitted["ungraded_items"]
    assert receipts-{p.parent.name for p in (EXP/"blind").glob("*/sealed.json")}=={r["receipt"] for r in omitted["cases"]}
    summary=read(HERE/"summary.json")
    assert receipts=={r["receipt"] for r in summary["records"]}
    assert seals==summary["stages"].get("sealed",0)
    comparisons=[]
    for key,records,tables in [("동결 규칙",summary["records"],summary["comparison"]),("보조 가림",summary["exploratory"]["records"],summary["exploratory"]["comparison"])]:
        for cohort in ("calibration","confirmation"):
            group=[r for r in records if r["cohort"]==cohort]
            complete=[r for r in group if r["stages"]["sealed"] and "A1-N" in r["arms"] and "A1-S" in r["arms"]]
            categories=[("actual_signal",[r for r in complete if r["signal_count"]]),
                        ("empty_input_repeat",[r for r in complete if not r["signal_count"]]),
                        ("primary_valid_violation",[r for r in complete if r["valid_violation"]])]
            for label,sample in categories:
                result=tables[cohort][label]
                assert len(sample)==result["matched"]
                if sample:
                    for a in ("A1-N","A1-S"):
                        ids=[(r["receipt"],i) for r in sample for i in r["arms"][a]["operating"]]
                        mat={(r["receipt"],i) for r in sample for i in r["major_item_ids"]}
                        assert len(ids)==len(set(ids)) and len(set(ids)&mat)==result["arms"][a]["found_actual"]
                else:assert result["arms"]["A1-S"]["found_actual"] is None
                comparisons.append(dict(scope=key,cohort=cohort,group=label,complete=len(sample),rank_valid=result["rank_valid"]))
    corrections=read(HERE/"amendment_issue_comparison.json")
    live_file=EXP/"checks/live_verification.json"
    live=read(live_file)
    for arm, name in (("canonical","experiment"),("exploratory","exploratory")):
        counts=live[arm]["usage"]
        assert counts["requests"]==counts["finished"]==counts["response_usage_records"]
        assert counts["requests"]==sum(scope==name for scope, *_ in transport)
    assert sum(live[route]["usage"]["requests"] for route in live)==len(transport)
    checked={"W12":[{"check":"접수번호·법인·공개 시점·원본 해시","cases":len(rows)},
        {"check":"두 번째 편집자가 복원한 산식과 최초 PDF 직접 인용","items":items,"physical_quotes":checked_quotes},
        {"check":"실제 C 전송 후보 익명성·출처·시점","source":"../experiment/c_input_audit.json","audit":input_checks}],
        "W13":[{"check":"실제 요청·응답 바이트 해시와 실행 모델·도구 권한","attempts":len(transport),
                "verified_transports_sha256":sha(live_file)},
        {"check":"역할별 별도 응답 ID·강한 합의·신호 승인 출처","paired_role_sessions":dict(answer_counts)},
        {"check":"원문 전 문항 독립 등급표·실패 분모","sealed_issuers":seals,"sealed_items":sealed_item_count,
         "ungraded_items":omitted["ungraded_items"],"stage_failures":faults}],
        "W14":[{"check":"기업별 원장과 분석 명단의 일대일 연결","companies":len(rows)},
        {"check":"별도 계산한 고정 K·실제 이관·중대 교집합과 신호별 분모","groups":comparisons},
        {"check":"판정 불가와 실측 0의 구분·별도 사후 정정 대조","external_issues":corrections["issues_with_focal_choice_retained"],"original_issues":corrections["issue_denominator"]}],
        "summary_sha256":sha(HERE/"summary.json")}
    (HERE/"stage_reviews.json").write_text(json.dumps(checked,ensure_ascii=False,indent=2),encoding="utf8")
    print("W12",items,"W13",len(transport),seals,"W14",len(comparisons))

if __name__=="__main__":main()
