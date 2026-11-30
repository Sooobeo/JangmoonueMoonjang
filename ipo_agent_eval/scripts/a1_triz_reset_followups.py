"""Summarize only registered conditional follow-ups after paired H1 and check both ledgers."""
import json
from contextlib import closing
import sqlite3

from scripts import a1_triz_reset_run as run
from scripts.a1_triz_reset_results import get_rank, score
from scripts.current_evaluate import KOREAN_GRADES
from ipo_eval.agent_loop import output_json


def usage(db,selector):
    rows=[r for r in db.execute("""SELECT a.*,o.elapsed,o.input_n AS actual_input,o.output_n AS actual_output,o.body FROM attempt a JOIN outcome o USING(id)""") if selector(r)]
    i=sum(r["actual_input"] for r in rows)
    o=sum(r["actual_output"] for r in rows)
    return {"requests":len(rows),"input_tokens":i,"output_tokens":o,"cumulative_service_seconds":sum(r["elapsed"] for r in rows),
            "standard_uncached_estimated_usd":(i+5*o)/1e6}


def h2():
    gate=run.read(run.EXP/"h2_gate.json")
    results=[]
    for key in gate["admitted"]:
        case=key.split("-")[0]
        held=get_rank(case,"hold")
        assert held and held["held"]==[key] and key not in held["mandatory"]
        full=get_rank(case,"with")
        plain=get_rank(case,"without")
        grade=run.read(run.BASE/"blind"/case/"sealed.json")["grades"]
        ref={k:KOREAN_GRADES[v] for k,v in grade.items()}
        arms={name:score(r,ref,held=([key] if name=="hold" else []),full=full)[0]
              for name,r in [("with",full),("without",plain),("hold",held)]}
        for stage in ["A1_LOOK","A1_SELECT"]:
            w=run.read(run.EXP/"ranking"/case/"with"/(stage+"_payload.json"))
            h=run.read(run.EXP/"ranking"/case/"hold"/(stage+"_payload.json"))
            assert h["triz"]==w["triz"] and h["triz"][0]["item_id"]==key
            if stage=="A1_SELECT":
                assert w["original_sources"]==h["original_sources"] and w["mandatory"]==h["mandatory"]
        with closing(sqlite3.connect(run.EXP/"ledger.sqlite3")) as db:
            db.row_factory=sqlite3.Row
            trigger=usage(db,lambda r:r["receipt"].startswith("trial/"+key+"/"))
            for arm in arms:
                costs=usage(db,lambda r:r["receipt"]==case+"/"+arm)
                arms[arm]["selector_resources"]=costs
                arms[arm]["including_trial_resources"]={k:v+(trigger[k] if arm!="without" else 0) for k,v in costs.items()}
        results.append({"case":case,"held":[key],"held_grade":grade[key],"original_count":len(grade),
                        "referral_scope":"Conditional workflow stress test of the period item. Latest complete-year verification does not resolve representativeness or earnings variability.",
                        "arms":arms,"trial_resources":trigger,"original_items_all_graded":True})
    return run.write(run.EXP/"h2.json",{"registered_gate":gate,"cases":results})


def disagreement():
    reasons={
        "20250320001180-08":"원문에서 전력망 기자재와 가스·수소 사업의 차이를 확인했다. A0는 사업 구성 자료가 부족해 후보의 포함 여부를 판단하지 않았다. C의 제외 의견에 대한 찬성 측 견해가 없다.",
        "20230912000404-11":"두 역할 모두 테스트 핸들러와 전공정 환경제어 장치의 차이를 현안으로 제시했다. 공통 업종과 온도 관련 사양이 주력 공정 차이를 보완하는지가 남았다.",
        "20250325000608-09":"A0는 최종 포함 사실을 기록하고 개별 유사성 검증을 유보했다. C가 제시한 생활용품·음료 58%는 A1이 원문에서 확인했다. A0가 포함의 타당성을 주장하지 않았다.",
        "20250328002012-10":"A0는 선정표 안에서 PER 5배·10배 하한의 불일치를 찾았다. C에게 해당 연간 PER·하한 기준이 주어지지 않아 반대 기준을 주장하지 않았다. 양쪽 모두 사업 비교에 제약을 제시했다.",
    }
    refs=run.read(run.EXP/"referrals.json")
    assert set(reasons)=={r["id"] for r in refs}
    return run.write(run.EXP/"requestion.json",{"operating_referrals":len(refs),"different_issuers":len({r["case"] for r in refs}),
        "reviewed":[{"id":r["id"],"issuer":r["issuer"],"a0":r["a0"]["state"],"c":r["c"]["state"],"opposing_grounded_positions":False,"reason":reasons[r["id"]]} for r in refs],
        "repeated_unresolved_opposed_mechanisms":0,"extra_mutual_calls":0,"open":False})


def wording():
    work=run.EXP/"wording"
    spec=run.read(work/"freeze.json")
    result=run.read(work/"comparison.json")
    with closing(sqlite3.connect(work/"ledger.sqlite3")) as db:
        db.row_factory=sqlite3.Row
        groups={"trials":usage(db,lambda r:r["stage"]=="TRIZ"),
                **{a:usage(db,lambda r:r["receipt"].endswith("/"+a)) for a in ["with","without"]}}
        rows=list(db.execute("SELECT a.*,o.body,o.body_hash FROM attempt a JOIN outcome o USING(id)"))
        n=0
        ids=set()
        for row in rows:
            assert run.sha(row["request"])==row["request_hash"] and run.sha(row["body"])==row["body_hash"]
            raw=json.loads(row["body"])
            assert raw["id"] not in ids and raw["model"].startswith(run.MODEL)
            ids.add(raw["id"])
            request=json.loads(row["request"])
            assert request["model"]==run.MODEL and not request.get("tools") and "previous_response_id" not in request
            pkt=json.loads(request["input"])
            if row["kind"]=="format_repair": pkt=pkt["input"]
            if row["stage"]=="TRIZ":
                _,i,r,f=row["receipt"].split("/")
                assert pkt==spec["materials"][i][r][f]
                saved=run.read(work/"calls/trial"/i/r/(f+".json"))
                if row["id"]==saved["attempt"]:
                    assert output_json(raw)==saved["answer"]
                    n+=1
            else:
                k,a=row["receipt"].split("/")
                pth=work/"ranking"/k/a
                assert pkt==run.read(pth/(row["stage"]+"_payload.json"))
                assert pkt["triz"]==([] if a=="without" else list(run.read(work/"signals.json").values()))
                rank=run.read(pth/"ranking.json")
                if row["stage"]=="A1_LOOK" and row["id"]==rank["lookup_run"]: assert output_json(raw)["physical_pages"]==rank["lookup_pages"]
                if row["stage"]=="A1_SELECT" and row["id"]==rank["decision_run"]:
                    orig=output_json(raw)["items"]
                    orig=sorted((v for v in orig if v["item_id"] not in rank["mandatory"]),key=lambda v:(-v["priority"],v["item_id"]))
                    assert [v["item_id"] for v in orig]==[v["item_id"] for v in rank["ai"]["items"]]
        assert n==6
        case="20230912000404"
        for stage in ["A1_LOOK","A1_SELECT"]:
            a,b=[run.read(work/"ranking"/case/arm/(stage+"_payload.json")) for arm in ["with","without"]]
            a.pop("triz");b.pop("triz")
            if stage=="A1_SELECT":a.pop("additional_read");b.pop("additional_read")
            assert a==b
        return run.write(work/"execution_audit.json",{"groups":groups,"verified_wire_hashes":len(rows),"separate_ids":sorted(ids),"usage":result["usage"]})


if __name__=="__main__":
    import sys
    for command in sys.argv[1:]:
        print(command, {"h2":h2,"requestion":disagreement,"wording":wording}[command]().keys())
