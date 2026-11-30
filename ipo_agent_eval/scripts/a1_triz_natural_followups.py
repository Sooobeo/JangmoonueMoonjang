"""Validate natural-sample tests, and run the conditional full-scope hold after H1."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime

from ipo_eval.agent_loop import output_json
from scripts import a1_triz_reset_run as reset
from scripts.a1_triz_natural import NAT, digest, ensure_model, inputs, put, read, terra
from scripts.a1_triz_reset_followups import usage
from scripts.a1_triz_reset_results import score
from scripts.current_evaluate import KOREAN_GRADES

def validate_trials():
    folder=NAT/"agreement"
    f=read(folder/"freeze_v3.json")
    with closing(sqlite3.connect(NAT/"ledger.sqlite3")) as db:
        db.row_factory=sqlite3.Row
        rows=list(db.execute("SELECT a.*,o.body,o.status,o.body_hash,o.error FROM attempt a JOIN outcome o USING(id) WHERE a.stage='TRIZ'"))
        starts=[r["started"] for r in rows]
        assert min(starts)>datetime.fromisoformat(f["frozen_utc"]).timestamp()
        tasks={t["item"]+"/"+t["role"]+"/"+t["form"]:t for t in f["tasks"]}
        ids=set()
        for row in rows:
            assert reset.sha(row["request"])==row["request_hash"] and reset.sha(row["body"])==row["body_hash"]
            key=row["receipt"].removeprefix("trial/")
            t=tasks[key]; i,r,form=[t[k] for k in ("item","role","form")]
            q=json.loads(row["request"])
            assert q["model"]==reset.MODEL and q["instructions"]==reset.TRIAL_RULE and q["text"]["format"]["schema"]==reset.TRIAL
            assert not q.get("tools") and "previous_response_id" not in q
            pkt=json.loads(q["input"])
            if row["kind"]=="format_repair":pkt=pkt["input"]
            assert pkt==f["materials"][i][r][form] and reset.fingerprint(pkt)==t["payload_hash"]
            response=json.loads(row["body"])
            if response.get("id"):
                assert response["id"] not in ids and response["model"].startswith(reset.MODEL)
                ids.add(response["id"])
            path=folder/"calls/trial"/i/r/(form+".json")
            if path.exists():
                saved=read(path)
                if row["id"]==saved["attempt"]:
                    assert saved["id"]==response["id"] and output_json(response)==saved["answer"]
        group=usage(db,lambda r:r["stage"]=="TRIZ")
    cases=[]
    for p in sorted((NAT/"roles").glob("*/merged.json")):
        case=p.parent.name
        m=read(p);items=m["items"]
        ac=read(p.parent/"accepted_candidates.json")
        sg=read(NAT/"signals"/(case+".json"))
        assert set(ac)=={v["item_id"] for v in sg}
        assert all(set(v["original_evidence_ids"])<=set(m["sources"]) for v in sg)
        cases.append({"case":case,"all":len(items),"comparable":sum(all(t[r]["comparable"] for r in ("a0","c")) for t in items),
                      "accepted":ac,"signals":sg})
    return put(folder/"trial_audit.json",{"freeze_sha":digest(folder/"freeze_v3.json"),"no_prior_version_sent":True,
              "exact_requests":len(rows),"unique_id_count":len(ids),"cost":group,"cases":cases,
              "checks":["Recomputed per-item original physical source and redacted evidence spans before dispatch.",
                        "Matched exact request, hash, original/format/removal, start time and distinct official response per trial.",
                        "Rejoined original A0/C scope, accepted list, delivered safe signal IDs and role-level results."]})


def hold():
    a=ensure_model()
    spec=read(NAT/"agreement/freeze_v3.json")
    gates=[]; cohorts=[]; all_ready=True; misses=[]
    for pp in sorted((NAT/"roles").glob("*/merged.json")):
        case=pp.parent.name; sig=read(NAT/"signals"/(case+".json"))
        if not sig:continue
        cohorts.append(case)
        paths=[NAT/"ranking"/case/arm/"ranking.json" for arm in ["with","without"]]
        gp=NAT/"blind"/case/"sealed.json"
        if not (all(p.exists() for p in paths) and gp.exists()):
            # Wait for an explicitly terminal failure; a worker is allowed to finish before classification.
            if not any(p.with_name("failure.json").exists() for p in paths) and not (gp.parent/"unsealed.json").exists():
                raise RuntimeError("waiting for full active-signal ranking/grade pairs "+case)
            all_ready=False
            continue
        full,plain=map(read,paths)
        grades=read(gp)["grades"]
        m={k for k,v in grades.items() if KOREAN_GRADES[v]=="material"}
        misses+=sorted((set(plain["ai"]["operational"])-set(full["ai"]["operational"]))&m)
        gates.extend(v["item_id"] for v in sig if v["item_id"] not in full["mandatory"]
                     and spec["eligibility"][v["item_id"]]["whole_original"] and v["result"]=="양쪽 통과")
    admitted=gates if all_ready and not misses else []
    put(NAT/"agreement/h2_gate.json",{"signal_cohort":cohorts,"all_active_h1_pairs_sealed":all_ready,
          "added_operating_material_misses":misses,"double_pass_full_nonmandatory_candidates":gates,"admitted":admitted})
    compared=[]
    for item in admitted:
        case=item.split("-")[0]; data=inputs(case)
        m=read(NAT/"roles"/case/"merged.json")
        full=read(NAT/"ranking"/case/"with/ranking.json")
        plain=read(NAT/"ranking"/case/"without/ranking.json")
        sig=read(NAT/"signals"/(case+".json"))
        for r in data["items"]:
            p=r["pages"][0]
            m["sources"][f"PDF-{p}"]=data["catalog"]["pages"][str(p)]
        data["items"]=[r for r in data["items"] if r["id"]!=item]
        items=[r for r in m["items"] if r["item_id"]!=item]
        dest=NAT/"ranking"/case/"hold"
        class Wrapper:
            def run(self,receipt,stage,payload,check):
                wire={**payload,"triz":sig}
                put(dest/(stage+"_payload.json"),wire)
                return a.run(receipt+"/hold",stage,wire,check)
        rankpath=dest/"ranking.json"
        if rankpath.exists():
            ranked=read(rankpath)
        else:
            try:
                ranked=terra.rank(case,data,items,m["sources"],Wrapper(),dest)
            except terra.StopBatch:
                raise
            except terra.StageFailure as exc:
                put(dest/"failure.json",{"error":str(exc),"case":case,"item":item})
                compared.append({"case":case,"held":item,"failure":str(exc)})
                continue
            ranked.update(triz=sig,held=[item],arm="hold")
            put(rankpath,ranked)
        ref0=read(NAT/"blind"/case/"sealed.json")["grades"]
        ref={k:KOREAN_GRADES[v] for k,v in ref0.items()}
        results={name:score(r,ref,held=[item] if name=="hold" else [],full=full)[0] for name,r in [("with",full),("without",plain),("hold",ranked)]}
        with closing(sqlite3.connect(NAT/"ledger.sqlite3")) as db:
            db.row_factory=sqlite3.Row
            trigger=usage(db,lambda r:r["stage"]=="TRIZ" and r["receipt"].startswith("trial/"+case+"-"))
            for arm,v in results.items():
                lookup=usage(db,lambda r:r["receipt"]==case+"/"+arm)
                v["selector_resources"]=lookup
                v["resources_including_trial"]={k:z+(trigger[k] if arm!="without" else 0) for k,z in lookup.items()}
        compared.append({"case":case,"held":item,"held_grade":ref0[item],"arms":results})
    return put(NAT/"agreement/h2.json",{"compared":compared,"gate":"h2_gate.json"})


if __name__=="__main__":
    import sys
    for c in sys.argv[1:]:
        print(c,{"trials":validate_trials,"hold":hold}[c]())
