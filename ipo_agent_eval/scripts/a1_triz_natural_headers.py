"""Post-primary repair of table headings and stricter source-pointer sensitivity."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from random import Random
import sqlite3
import json

from scripts import a1_triz_reset_run as r
from scripts.a1_triz_natural import NAT, digest, inputs, put, read, terra
from scripts.a1_triz_natural_trials import DRUG, excerpt
from scripts.a1_triz_reset_results import score
from scripts.a1_triz_reset_followups import usage
from scripts.current_evaluate import KOREAN_GRADES
from ipo_eval.agent_loop import output_json

WORK=NAT/"agreement/header_sensitivity"


def prepare():
    base=read(NAT/"agreement/freeze_v3.json")
    path=WORK/"freeze.json"
    data=inputs(DRUG)
    chosen={DRUG+"-11",DRUG+"-12"}
    items={item:base["materials"][item] for item in sorted(chosen)}
    metadata={}
    for item,vals in items.items():
        page=244 if item.endswith("11") else 245
        assert page in next(row["pages"] for row in data["items"] if row["id"]==item)
        original=data["a0"]["original_physical_pages"][str(page)]
        header=excerpt(original,"매출액(비율)")
        unit=excerpt(original,"(단위 : 백만원)")
        for form,packet in vals["A0"].items():
            context=[{"id":"F0","subject":"후보 자료","text":unit},{"id":"F00","subject":"후보 자료","text":header}]
            packet["evidence"]=(packet["evidence"]+context[::-1] if form=="format" else context+packet["evidence"])
        metadata[item]={"A0_context_source_page":page,"added_shared_header":[unit,header],"pivots_unchanged":True}
    src=terra.c_sources(data["c"])["E15"]
    start=src.index("제약부문은 제품과 상품")
    stop=src.index("상품매출이 약 27%")+len("상품매출이 약 27%")
    word=src[start:stop]
    item=DRUG+"-12"
    metadata[item]["C_pivotal_source"]="E15"
    for f,p in items[item]["C"].items():
        if f=="directional":
            assert "상품" not in str(p["evidence"])
        else:
            next(row for row in p["evidence"] if row["id"]=="F3")["text"]=word
    tasks=[{**t,"payload_hash":r.fingerprint(items[t["item"]][t["role"]][t["form"]])}
           for t in base["tasks"] if t["item"] in chosen]
    Random(261130).shuffle(tasks)
    for i,roles in items.items():
        for role,d in roles.items():
            assert d["original"]["evidence"]==list(reversed(d["format"]["evidence"]))
            piv=next(t["pivots"] for t in tasks if t["item"]==i and t["role"]==role)
            assert d["directional"]["evidence"]==[row for row in d["original"]["evidence"] if row["id"] not in piv]
    f={"frozen_utc":read(path)["frozen_utc"] if path.exists() else datetime.now(UTC).isoformat(),"runner_sha":digest(Path(__file__)),
       "prior_spec":digest(NAT/"agreement/freeze_v3.json"),"selection":"After original responses, only two explicitly missing source-heading cases. The changed records restore context already seen by the original roles.",
       "paired_design":"Comparisons use four fresh, full company A1 arms. corrected_three (11,12,13) then fresh no-signal; no-signal then strict_two (11,12). The initially published three signals and H1 scores remain immutable. Cases 11–12 are limited propositions even when recovered.",
       "excluded_in_strict":"13: A0 initially quoted a sales amount rather than own manufacturing. The answer reason and original p246 directly mention own manufacturing, but original role quote does not prove the positive claim. A1 direct evidence IDs for this claim are C E7/E8 only, with A0 physical page 246 as a locator.",
       "scope":"Single treated company, after diagnostic failures; no independent extension or causal decomposition of header and signal-membership effects.",
       "materials":items,"tasks":tasks,"provenance":metadata}
    put(path,f)
    return f


def main():
    f=prepare(); r.EXP=WORK
    ledger=r.Ledger(WORK/"ledger.sqlite3",digest(WORK/"freeze.json"))
    a=r.Assessor(ledger,r.Transport());a.specs["TRIZ"]=(r.TRIAL_RULE,r.TRIAL)
    with ThreadPoolExecutor(4) as pool:
        calls=list(pool.map(lambda t:r.trial(a,f,t),f["tasks"]))
    fixed=[]
    old=read(NAT/"signals"/(DRUG+".json"))
    for s in old:
        item=s["item_id"]
        if item not in f["materials"]:
            fixed.append(s)
            continue
        checks={role:{t["form"]:v.get("expected") for t,v in zip(f["tasks"],calls) if t["item"]==item and t["role"]==role} for role in r.ROLES}
        unknown=not all(c["original"] for c in checks.values()) or any(x is None for c in checks.values() for x in c.values())
        status="원본 또는 응답 미확인" if unknown else "양쪽 통과" if all(all(c.values()) for c in checks.values()) else "변형 시험 실패"
        fixed.append({**s,"role_checks":checks,"result":status})
    conditions={"corrected_three":fixed,"strict_two":[s for s in fixed if s["item_id"] in f["materials"]],"without_three":[],"without_two":[]}
    put(WORK/"signals.json",conditions)
    def arm(name):
        dest=WORK/"ranking"/name
        out=dest/"ranking.json"
        if out.exists():return
        m=read(NAT/"roles"/DRUG/"merged.json")
        class Wrapped:
            def run(self,receipt,stage,pkt,check):
                assert pkt["triz"]==[]
                pk={**pkt,"triz":conditions[name]}
                put(dest/(stage+"_payload.json"),pk)
                return a.run(DRUG+"/"+name,stage,pk,check)
        try:
            rank=terra.rank(DRUG,inputs(DRUG),m["items"],m["sources"],Wrapped(),dest)
        except terra.StopBatch:
            raise
        except terra.StageFailure as e:
            put(dest/"failure.json",{"condition":name,"reason":str(e)})
            return
        put(out,{**rank,"triz":conditions[name],"arm":name})
    def pair(names):
        for name in names:arm(name)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(pair,[["corrected_three","without_three"],["without_two","strict_two"]]))
    grade=read(NAT/"blind"/DRUG/"sealed.json")["grades"]
    ref={k:KOREAN_GRADES[v] for k,v in grade.items()}
    arms={}
    for name in conditions:
        path=WORK/"ranking"/name/"ranking.json"
        arms[name]=score(read(path),ref)[0] if path.exists() else read(path.with_name("failure.json"))
    groups={}
    with closing(ledger.connect()) as db:
        groups["trials"]=usage(db,lambda v:v["stage"]=="TRIZ")
        for name in conditions:
            groups[name]=usage(db,lambda v:v["receipt"]==DRUG+"/"+name)
        rows=list(db.execute("SELECT a.*,o.body,o.body_hash FROM attempt a JOIN outcome o USING(id)"))
        ids=set()
        for row in rows:
            assert r.sha(row["request"])==row["request_hash"] and r.sha(row["body"])==row["body_hash"]
            req=json.loads(row["request"]);pkt=json.loads(req["input"])
            if row["kind"]=="format_repair":pkt=pkt["input"]
            raw=json.loads(row["body"])
            assert req["model"]==r.MODEL and not req.get("tools") and not req.get("previous_response_id")
            if raw.get("id"):
                assert raw["id"] not in ids and raw["model"].startswith(r.MODEL)
                ids.add(raw["id"])
            if row["stage"]=="TRIZ":
                _,item,role,form=row["receipt"].split("/")
                assert pkt==f["materials"][item][role][form]
                saved=read(WORK/"calls/trial"/item/role/(form+".json"))
                if saved["attempt"]==row["id"]:assert output_json(raw)==saved["answer"]
            else:
                _,name=row["receipt"].split("/")
                assert pkt==read(WORK/"ranking"/name/(row["stage"]+"_payload.json")) and pkt["triz"]==conditions[name]
        for arm1,arm2 in [("corrected_three","without_three"),("strict_two","without_two")]:
            for s in ["A1_LOOK","A1_SELECT"]:
                packets=[]
                for armname in [arm1,arm2]:
                    p=WORK/"ranking"/armname/(s+"_payload.json")
                    if not p.exists(): continue
                    q=read(p);q.pop("triz");q.pop("additional_read",None);packets.append(q)
                if len(packets)==2:assert packets[0]==packets[1]
    put(WORK/"results.json",{"arms":arms,"usage":ledger.summary(),"groups":groups,"all_wire_digests_checked":len(rows),"distinct_ids":len(ids)})
    print(ledger.summary())


if __name__=="__main__":
    main()
