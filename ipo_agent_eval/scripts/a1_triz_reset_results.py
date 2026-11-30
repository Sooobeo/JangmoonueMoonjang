"""Recompute paired scores, H2 safety, phase costs, and verify sent wires and replies."""
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from statistics import mean, stdev
from math import sqrt

from scipy.stats import t
from ipo_eval.a1_main_ledger import Ledger, sha
from ipo_eval.agent_loop import output_json
from scripts.a1_triz_reset_run import BASE, EXP, INPUT, MODEL, OLD, ROSTER, frozen, read, write
from scripts.current_evaluate import KOREAN_GRADES, concordance, grade_groups, outcome, pending_rank_bounds, priority_key
from scripts.validation_official import fingerprint


def get_rank(case, arm):
    file=EXP/"ranking"/case/arm/"ranking.json"
    return read(file) if file.exists() else None


def score(rank, ref, which="ai", held=(), full=None):
    arm=rank[which]
    mandatory=set(rank["mandatory"])
    material,other,pending=grade_groups(ref)
    order={r["item_id"]:(0,priority_key(which,r)) for r in arm["items"]}
    if held:
        order.update({r["item_id"]:(1,priority_key("rule",r)) for r in full["rule"]["items"] if r["item_id"] in held})
    assert set(order)==set(ref)-mandatory
    computed_top=sorted(order,key=lambda k:(order[k],k))[:1]
    assert set(computed_top)|mandatory==set(arm["fixed_k"])
    result={"concordance":concordance(order,material-mandatory,other-mandatory),"rank_order":sorted(order,key=lambda k:(order[k],k)),
            "operating":arm["operational"],"fixed_k":arm["fixed_k"],"waiting":arm["waiting"],
            "operating_outcome":outcome(set(arm["operational"]),material,pending),
            "fixed_outcome":outcome(set(arm["fixed_k"]),material,pending)}
    return result,order


def paired_analysis():
    signals=read(EXP/"signals.json")
    summary=[]
    referrals=[]
    for key,(issuer,scope,_,_) in OLD.items():
        case=key.split("-")[0]
        a,b=get_rank(case,"without"),get_rank(case,"with")
        sealed=BASE/"blind"/case/"sealed.json"
        r={"case":case,"issuer":issuer,"target":key,"class":scope,"signal":signals[key]["result"],
           "ranked_without":a is not None,"ranked_with":b is not None,"reference_sealed":sealed.exists()}
        summary.append(r)
        if b is not None:
            rows={v["item_id"]:v for v in read(BASE/"terra"/case/"merged.json")["items"]}
            tasks={v["item_id"]:v for v in b["ai"]["items"]}
            for item in b["ai"]["operational"]:
                row=rows[item]
                referrals.append({"case":case,"issuer":issuer,"id":item,"mandatory":item in b["mandatory"],
                                  "question":row["question"],"a0":row["a0"],"c":row["c"],"decision":tasks.get(item)})
        if not (a and b and sealed.exists()):
            continue
        assert a["mandatory"]==b["mandatory"] and a["rule"]==b["rule"]
        codes=read(sealed)["grades"]
        ref={k:KOREAN_GRADES[v] for k,v in codes.items()}
        r["target_grade"]=codes[key]
        mat,other,pending=grade_groups(ref)
        r.update(total_items=len(ref),mandatory=a["mandatory"],material=sorted(mat),pending=sorted(pending))
        ma=set(a["mandatory"])
        r["rule"],_=score(a,ref,"rule")
        x,ox=score(a,ref)
        y,oy=score(b,ref)
        r.update(without=x,with_signal=y)
        bounds,assignments=pending_rank_bounds({"rule":ox,"ai":oy},mat-ma,pending-ma)
        r.update(pending_rank_delta_bounds=bounds["delta"],possible_pending_assignments=assignments)
        r["rank_delta"]=(y["concordance"]["score"]-x["concordance"]["score"]) if y["concordance"] else None
        for unit in ("operating","fixed_k"):
            old,new=set(x[unit]),set(y[unit])
            r[unit+"_difference"]={"additional_material_missed":sorted((old-new)&mat),"additional_material_found":sorted((new-old)&mat),
                                   "additional_pending_missed":sorted((old-new)&pending),"additional_pending_found":sorted((new-old)&pending)}
    write(EXP/"referrals.json",referrals)
    complete=[r for r in summary if "rank_delta" in r]
    values=[r["rank_delta"] for r in complete if r["rank_delta"] is not None]
    sd=stdev(values) if len(values)>1 else None
    ci,p=None,None
    if sd:
        se=sd/sqrt(len(values))
        half=t.ppf(.975,len(values)-1)*se
        ci=[mean(values)-half,mean(values)+half]
        p=float(2*t.sf(abs(mean(values)/se),len(values)-1))
    x={"rows":summary,"pairs_with_grades":len(complete),"valid_rank_n":len(values),
       "mean_delta":mean(values) if values else None,"descriptive_95_t_ci":ci,"two_sided_p":p,
       "inferential_superiority":None if len(values)<15 or not sd else ci[0]>0,
       "rank_threshold":15,"pooled_note":"Mixed full and narrow proposition signals, retrospective targeted observations only."}
    for key in ("fixed_k","operating"):
        x[key]={
            limb:{"found":sum(len(r[limb]["fixed_outcome" if key=="fixed_k" else "operating_outcome"]["material_found"]) for r in complete),
                  "selected":sum(len(r[limb][key]) for r in complete)} for limb in ("without","with_signal","rule")}
        x[key]["material_total"]=sum(len(r["material"]) for r in complete)
        for field in ("additional_material_missed","additional_material_found","additional_pending_missed","additional_pending_found"):
            x[key][field]=[i for r in complete for i in r[key+"_difference"][field]]
    write(EXP/"paired.json",x)
    gate=len(complete)==len(OLD) and not x["operating"]["additional_material_missed"]
    admitted=[r["target"] for r in complete if r["target"]=="20250320001180-01"
              and r["target"] not in r["mandatory"] and r["signal"]=="양쪽 통과"] if gate else []
    write(EXP/"h2_gate.json",{"open":bool(gate),"admitted":admitted,"complete_pairs":len(complete),
                              "additional_operating_material_missed":x["operating"]["additional_material_missed"],
                              "records":[{k:r[k] for k in ("target","class","signal")} for r in summary]})
    return x


def verify_runs():
    spec=read(INPUT)
    signals=read(EXP/"signals.json")
    ledger=Ledger(EXP/"ledger.sqlite3",frozen(EXP/"protocol.json"))
    totals=defaultdict(lambda:{"requests":0,"known_usage":0,"input_tokens":0,"cached_input_tokens":0,"output_tokens":0,"seconds":0.})
    with closing(ledger.connect()) as db:
        rows=list(db.execute("""SELECT a.*,o.status,o.body,o.body_hash,o.elapsed,o.input_n AS actual_input,
            o.output_n AS actual_output,o.error AS failure FROM attempt a JOIN outcome o USING (id) ORDER BY a.id"""))
    ids=set()
    for r in rows:
        req=json.loads(r["request"])
        assert sha(r["request"])==r["request_hash"] and sha(r["body"])==r["body_hash"]
        assert req["model"]==MODEL and not req.get("tools") and "previous_response_id" not in req
        pkt=json.loads(req["input"])
        if r["kind"]=="format_repair":
            pkt=pkt["input"]
        name=r["receipt"]
        stage=r["stage"]
        if stage=="TRIZ":
            kind,item,role,form=name.split("/")
            expected=spec["materials"][item][role][form]
            assert fingerprint(pkt)==fingerprint(expected)
            group=kind+"_"+("historical" if item in OLD else "new")
        else:
            case,arm=name.split("/")
            group="A1_"+arm
            expected=read(EXP/"ranking"/case/arm/(stage+"_payload.json"))
            assert pkt==expected
            assert pkt["triz"]==([] if arm=="without" else [next(s for i,s in signals.items() if i.startswith(case))])
        raw=json.loads(r["body"]) if r["body"] else {}
        stat=totals[group]
        stat["requests"]+=1
        stat["seconds"]+=r["elapsed"] or 0
        if r["actual_input"] is not None:
            stat["known_usage"]+=1
            stat["input_tokens"]+=r["actual_input"]
            stat["output_tokens"]+=r["actual_output"]
            stat["cached_input_tokens"]+=(raw.get("usage",{}).get("input_tokens_details") or {}).get("cached_tokens",0)
        if raw.get("id"):
            assert raw["id"] not in ids and raw.get("model","").startswith(MODEL)
            ids.add(raw["id"])
    for stats in totals.values():
        stats["standard_uncached_estimated_usd"]=(stats["input_tokens"]+5*stats["output_tokens"])/1e6
    for case in {i.split("-")[0] for i in OLD}:
        for stage in ["A1_LOOK","A1_SELECT"]:
            paths=[EXP/"ranking"/case/arm/(stage+"_payload.json") for arm in ["without","with"]]
            if all(p.exists() for p in paths):
                a,b=map(read,paths)
                assert a.pop("triz")==[] and len(b.pop("triz"))==1
                if stage=="A1_SELECT":
                    a.pop("additional_read"); b.pop("additional_read")
                assert a==b
    accepted=list((EXP/"calls").glob("**/*.json"))
    for file in accepted:
        v=read(file)
        if "answer" not in v:
            continue
        r=next(row for row in rows if row["id"]==v["attempt"])
        response=json.loads(r["body"])
        assert output_json(response)==v["answer"] and response["id"]==v["id"]
    for rankfile in (EXP/"ranking").glob("*/*/ranking.json"):
        rank=read(rankfile)
        decision=next(row for row in rows if row["id"]==rank["decision_run"])
        lookup=next(row for row in rows if row["id"]==rank["lookup_run"])
        raw=output_json(json.loads(decision["body"]))["items"]
        actual=sorted((i for i in raw if i["item_id"] not in rank["mandatory"]),key=lambda v:(-v["priority"],v["item_id"]))
        assert [i["item_id"] for i in actual]==[i["item_id"] for i in rank["ai"]["items"]]
        assert output_json(json.loads(lookup["body"]))["physical_pages"]==rank["lookup_pages"]
    result={"model":MODEL,"returned_models":sorted({json.loads(r["body"])["model"] for r in rows if r["body"] and json.loads(r["body"]).get("model")}),
            "provider_ids":len(ids),"exact_payloads_verified":len(rows),"accounting":ledger.summary(),"groups":dict(totals),
            "raw_ledger":"ledger.sqlite3","unavailable_costs":["personal human review","packet preparation labor","external invoice"],
            "elapsed_basis":"sum of measured call latencies; groups overlap in execution time."}
    return result


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser()
    cli.add_argument("step",choices=["score","verify"])
    args=cli.parse_args()
    if args.step=="score":
        print(paired_analysis()["valid_rank_n"])
    else:
        print(write(EXP/"execution_audit.json",verify_runs())["accounting"])
