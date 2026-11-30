"""Run the separately registered evidence-change checks and paired real Terra selectors."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from random import Random

from ipo_eval.a1_main_ledger import LIMITS, Ledger, StageFailure, StopBatch, sha
from scripts.a1_main_terra import Assessor, BASE, MODEL, ROSTER, Transport, lock_json, rank, read
from scripts.current_b import ROOT
from scripts.validation_official import TRIAL, TRIAL_RULE, fingerprint

OUT = ROOT / "reports/a1_triz_reset"
EXP = OUT / "experiment"
INPUT = OUT / "inputs/freeze.json"
OLD = {
    "20250320001180-01": ("원일티엔아이", "원래 이익 기간 문항", "이익 산정 기간의 완전성", ["A01", "E4"]),
    "20230912000404-09": ("워트", "원래 사업 비교 문항의 일부", "특정 장비 기능의 부분 중첩", ["A09","E1","E2","E13"]),
    "20250325000608-01": ("달바글로벌", "별도 축소 명제", "표에 표시된 최신 이익 연도", ["A01","E4"]),
    "20250328002012-01": ("키스트론", "별도 축소 명제", "표에 표시된 최신 이익 연도", ["A01","E3"]),
}
NEW = {"20260402003261", "20260407003401", "20260729000302"}
FORMS = ("original", "format", "directional")
ROLES = ("A0", "C")
LIMITS["TRIZ"] = (1050, 2, 2100, 600_000, 90)


def write(path, obj):
    lock_json(path, obj)
    return obj


def frozen(path):
    return sha(path.read_bytes())


def register():
    roster = read(ROSTER)["rows"]
    flow = []
    for r in roster:
        k = r["receipt"]
        path = BASE / "terra" / k / "merged.json"
        items = read(path)["items"] if path.exists() else []
        both = [i for i in items if all(i[key]["comparable"] for key in ("a0","c"))]
        accepted = [i["item_id"] for i in both if all(i[key]["state"] == "수용" for key in ("a0","c"))]
        flow.append({"case":k,"items":len(items),"comparable":len(both),"accepted":accepted,
                     "merged_sha256":frozen(path) if items else None})
    assert len(flow)==37 and sum(r["items"] for r in flow)==357
    assert sum(r["comparable"] for r in flow)==84 and {k for r in flow for k in r["accepted"]}==set(OLD)
    assert frozen(BASE/"analysis/results.json")=="236d44e250052d85e8b9ba34abb827140eaffb02c79051e977ffc0737c71efb7"
    path=EXP/"protocol.json"
    issued=read(path)["utc"] if path.exists() else datetime.now(UTC).isoformat()
    return write(path, {
        "utc":issued,"model":MODEL,"reasoning":"medium","model_lookup_verified":True,
        "historical_flow":flow,"historical_targets":OLD,"targeted_new_receipts":sorted(NEW),
        "trial_prompt_hash":fingerprint(TRIAL_RULE),"trial_schema_hash":fingerprint(TRIAL),
        "trial_rule":"An explicit original/format decision accepting the local proposition supported by a cited pivotal fact is required. Removal uses preregistered support for that local proposition only. Keep broader comparative suitability open to other evidence.",
        "gating":"4 prior dual accepts subject to source/category audit. For new targeted propositions only, two independent original screening calls before any randomized trial. Both require pivotal support. Separate screening calls are not counted as re-presentations.",
        "H1":"4 historical paired contemporaneous same-model same-material all-item A1 comparisons, initial arm alternates ordered by receipt, K=1. Publish original item, local component and narrower-year groups separately. Targeted seed mechanisms do not enter issuer ranking.",
        "H2":"Require complete four A1 pairs with sealed grades and zero observed additional operating material misses, bilateral all-pass on the entire original decision and nonmandatory. Only Wonil can meet the entire-original gate. Unresolved grades preclude safety certification. Zero margin for additional known misses.",
        "requestion":"After full-signal actual operating referral, two separate issuers must have unresolved source-grounded opposing role positions on the same concrete mechanism. Matching J-type or unknown does not qualify.",
        "limits":{k:LIMITS[k] for k in ["TRIZ","A1_LOOK","A1_SELECT"]},
        "global_limit_usd_conservative":15,"input_digest":frozen(INPUT),"runner_digest":frozen(Path(__file__)),
        "accounting":"Model tokens, service times and archived provider response IDs. Conservative protocol cap uses 1.25/5 USD per M input/output. Actual human minutes and external invoice are unknown.",
    })


def trial(assessor, spec, task, screening=False):
    item,role,form=[task[k] for k in ("item","role","form")]
    payload=spec["materials"][item][role][form]
    assert fingerprint(payload)==task["payload_hash"]
    ids={r["id"] for r in payload["evidence"]}
    def verify(a):
        if not a["evidence_ids"] or not set(a["evidence_ids"])<=ids:
            raise ValueError("Cite only IDs from the supplied evidence.")
    label="screen" if screening else "trial"
    key=f"{label}/{item}/{role}/{form}"
    target=EXP/"calls"/(key+".json")
    failure=target.with_suffix(".failure.json")
    if target.exists():
        return read(target)
    if failure.exists():
        return read(failure)
    try:
        res=assessor.run(key,"TRIZ",payload,verify)
    except StopBatch:
        raise
    except StageFailure as e:
        return write(failure,{"failure":str(e),"key":key})
    a=res["answer"]
    expected=a["decision"]==task["expected_decision"] and a["support"]==task["expected_support"]
    if form!="directional":
        expected=expected and bool(set(task["pivots"])&set(a["evidence_ids"]))
    return write(target,{**res,"key":key,"expected":expected,"input_digest":task["payload_hash"]})


def run_trials(assessor, spec):
    tasks=spec["tasks"]
    assert len({(t["item"],t["role"],t["form"]) for t in tasks})==len(tasks)
    items=set(spec["materials"])
    assert set(OLD)<=items and {i.split("-")[0] for i in items-set(OLD)}==NEW
    for i in items:
        assert {(t["role"],t["form"]) for t in tasks if t["item"]==i}=={(r,f) for r in ROLES for f in FORMS}
    seeds=[t for t in tasks if t["item"] not in OLD and t["form"]=="original"]
    with ThreadPoolExecutor(4) as pool:
        screening=list(pool.map(lambda t:trial(assessor,spec,t,True),seeds))
    admitted=set(OLD)
    for i in items-set(OLD):
        pair=[s for s,t in zip(screening,seeds) if t["item"]==i]
        if len(pair)==2 and all(s.get("expected") for s in pair):
            admitted.add(i)
    write(EXP/"screening.json",{"results":screening,"eligible":sorted(admitted),"excluded":sorted(items-admitted)})
    admitted_tasks=[t for t in tasks if t["item"] in admitted]
    Random(261127).shuffle(admitted_tasks)
    write(EXP/"order.json",[{k:t[k] for k in ("item","role","form","payload_hash")} for t in admitted_tasks])
    with ThreadPoolExecutor(4) as pool:
        runs=list(pool.map(lambda t:trial(assessor,spec,t),admitted_tasks))
    signals={}
    for i in sorted(admitted):
        checks={}
        for role in ROLES:
            checks[role]={t["form"]:r.get("expected") for r,t in zip(runs,admitted_tasks) if t["item"]==i and t["role"]==role}
        if any(value is None for v in checks.values() for value in v.values()) or not all(v["original"] for v in checks.values()):
            status="원본 또는 응답 미확인"
        elif all(all(v.values()) for v in checks.values()):
            status="양쪽 통과"
        else:
            status="변형 시험 실패"
        signals[i]={"item_id":i,"role_checks":checks,"result":status}
        if i in OLD:
            _,group,prop,refs=OLD[i]
            signals[i].update(claim_scope=group, tested_proposition=prop,original_evidence_ids=refs)
    return write(EXP/"signals.json",signals)


class SignalAssessor:
    def __init__(self, assessor, name, signals):
        self.inner,self.name,self.signals=assessor,name,signals

    def run(self,k,stage,packet,verify):
        assert packet["triz"]==[] and "grades" not in packet
        packet={**packet,"triz":self.signals}
        write(EXP/"ranking"/k/self.name/(stage+"_payload.json"),packet)
        return self.inner.run(k+"/"+self.name,stage,packet,verify)


def run_rank(assessor, receipt, name, signal, held=()):
    folder=EXP/"ranking"/receipt/name
    path=folder/"ranking.json"
    if path.exists():
        return read(path)
    failure=folder/"failure.json"
    if failure.exists():
        return read(failure)
    data={k:read(BASE/"issuers"/receipt/(k+".json")) for k in ("items","b","catalog")}
    merged=read(BASE/"terra"/receipt/"merged.json")
    assert set(held).isdisjoint(data["b"]["mandatory"])
    assert not signal or (signal[0]["item_id"] in {r["id"] for r in data["items"]}
                          and set(signal[0]["original_evidence_ids"])<=set(merged["sources"]))
    items=[i for i in merged["items"] if i["item_id"] not in held]
    if held:
        for row in data["items"]:
            p=row["pages"][0]
            merged["sources"][f"PDF-{p}"]=data["catalog"]["pages"][str(p)]
    data["items"]=[r for r in data["items"] if r["id"] not in held]
    exposure=[] if name=="without" else signal
    try:
        result=rank(receipt,data,items,merged["sources"],SignalAssessor(assessor,name,exposure),folder)
    except StopBatch:
        raise
    except StageFailure as e:
        return write(failure,{"failure":str(e),"case":receipt,"condition":name})
    result.update(selector_condition="Terra "+name,triz=exposure,held=sorted(held))
    return write(path,result)


def run_pairs(assessor, signals):
    def paired(args):
        n,i=args
        for arm in (("without","with") if n%2==0 else ("with","without")):
            run_rank(assessor,i.split("-")[0],arm,[signals[i]])
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(paired,enumerate(sorted(OLD))))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("step",choices=["register","run","hold"])
    parser.add_argument("--hold-item")
    args=parser.parse_args()
    register()
    if args.step=="register":
        return
    ledger=Ledger(EXP/"ledger.sqlite3",frozen(EXP/"protocol.json"))
    assessor=Assessor(ledger,Transport())
    assessor.specs["TRIZ"]=(TRIAL_RULE,TRIAL)
    if args.step=="run":
        run_pairs(assessor,run_trials(assessor,read(INPUT)))
    else:
        key=args.hold_item
        gate=read(EXP/"h2_gate.json")
        assert gate["open"] and key in gate["admitted"]
        run_rank(assessor,key.split("-")[0],"hold",[read(EXP/"signals.json")[key]],[key])
    print("Finished",args.step,ledger.summary(),flush=True)


if __name__=="__main__":
    main()
