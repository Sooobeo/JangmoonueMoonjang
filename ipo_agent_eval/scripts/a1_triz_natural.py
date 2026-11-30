"""Run the consecutively screened November supplement with the project's frozen contracts."""
import argparse
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
from jsonschema import validate, ValidationError
from scripts import a1_main_blind as blind
from scripts import a1_main_terra as terra
from scripts.a1_triz_reset_run import TRIAL, TRIAL_RULE
from ipo_eval.a1_main_ledger import Ledger, StageFailure, StopBatch

ROOT = terra.ROOT
OUT = ROOT / "reports/a1_triz_reset"
NAT = OUT / "natural"
PDF = OUT / "reviews/natural/filings_source"
HIST = terra.BASE
read = terra.read
put = terra.lock_json

# The current CLI can emit its own feature warning as a structured item. Hide
# only that startup banner for new isolated sessions. Earlier raw logs remain intact.
original_command = blind.command
def quiet_command(work, schema, extra=()):
    return original_command(work, schema, (*extra, "-c", "suppress_unstable_features_warning=true"))
blind.command = quiet_command

def recover_banner(task, schema, check):
    for attempt in sorted(task.glob("attempt-*/closed.json")):
        rec = read(attempt)
        if rec.get("tool_events") != ["error"] or rec.get("error") != "ValueError: CLI error or forbidden tool event":
            continue
        log = attempt.parent/"stdout.jsonl"
        events = [json.loads(line) for line in log.read_bytes().splitlines()]
        errors = [e["item"] for e in events if e.get("item",{}).get("type")=="error"]
        if len(errors)!=1 or not errors[0].get("message","").startswith("Under-development features enabled: skip_host_skill_discovery."):
            continue
        if (events[-1]["type"]!="turn.completed" or len(rec["sessions"])!=1 or len(rec["usage"])!=1
                or b"tools::router" in (attempt.parent/"stderr.txt").read_bytes()):
            continue
        messages = [e["item"]["text"] for e in events if e.get("item",{}).get("type")=="agent_message"]
        if len(messages)!=1 or any(e.get("item",{}).get("type") not in {None,"error","agent_message","reasoning"} for e in events):
            continue
        answer = json.loads(messages[0])
        start = time.monotonic()
        try:
            validate(answer,schema)
            check(answer)
        except (ValueError, RuntimeError, ValidationError):
            continue
        accepted = {**rec,"answer":answer,"valid":True,"verification_seconds":time.monotonic()-start,
                    "recovery":"isolated CLI startup notification only; schema, citations and tools checked",
                    "raw_log_sha256":digest(log)}
        blind.write_once(task/"accepted.json",blind.wire(accepted))
        return accepted
    return None

original_submit = blind.submit
def compatible_submit(task, instruction, schema, packet, check):
    try:
        return original_submit(task,instruction,schema,packet,check)
    except RuntimeError as exc:
        if not str(exc).startswith("Two starts exhausted:"):
            raise
        record=recover_banner(task,schema,check)
        if record is None:
            raise
        return record
blind.submit = compatible_submit

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def flat(text):
    return "".join(text.split())

def prepare(case):
    folder = NAT / "issuers" / case
    spec = read(folder / "basis.json")
    pdf = PDF / (case + ".pdf")
    docs = read(OUT / "reviews/natural/extension_documents.json")
    assert next(r["pdf_sha256"] for r in docs if r["receipt"]==case) == digest(pdf)
    items, evidence, passages, impacts, required = [], {}, {}, {}, []
    with fitz.open(pdf) as doc:
        for index, r in enumerate(spec["items"], 1):
            ident = f"{case}-{index:02d}"
            pages = list(dict.fromkeys(r["pages"]))
            for p in pages:
                if str(p) not in passages:
                    passages[str(p)] = doc[p-1].get_text(sort=True).strip()
            quote = r["quote"]
            assert flat(quote) and flat(quote) in flat(passages[str(pages[0])]), (ident, pages[0], quote)
            ref = f"D{pages[0]:03}." + hashlib.sha256(quote.encode()).hexdigest()[:10]
            evidence[ref] = {"id":ref, "page":pages[0], "quote":quote}
            items.append({"id":ident, "family":r["family"], "question":r["question"],
                          "target":r["target"], "original_choice":r["choice"],
                          "original_category":r.get("category"), "pages":pages,
                          "evidence":[evidence[ref]]})
            impacts[ident] = r.get("impact")
            if r.get("mandatory"):
                required.append(ident)
    assert len(items) >= 7 and len({i["question"] for i in items}) == len(items)
    neutral = [{"item_id":r["id"],"question":r["question"],"question_type":r["family"],
                "pages":r["pages"]} for r in items]
    assembled = {
        "items":items, "catalog":{"pages":passages,"evidence":evidence},
        "b":{"rules":spec["checks"],"mandatory":required,"price_impact_fraction":impacts},
        "a0":{"items":[dict(r, original_choice=i["original_choice"]) for r,i in zip(neutral,items)],"original_physical_pages":passages},
        "grading":{"items":neutral,"pages":passages},
    }
    for key, val in assembled.items():
        put(folder / (key+".json"), val)
    terra.check_inputs(case, assembled)
    return len(items)

def ensure_model():
    ledger = Ledger(NAT / "ledger.sqlite3", digest(NAT / "실행_등록.md"))
    a = terra.Assessor(ledger, terra.Transport())
    a.specs["TRIZ"] = (TRIAL_RULE,TRIAL)
    return a

def inputs(case):
    p = NAT / "issuers" / case
    obj = {k:read(p/(k+".json")) for k in terra.REQUIRED}
    keys = {r["target"]:r["id"] for r in obj["items"] if r["family"]=="J2"}
    for link in obj["c_private"]["links"].values():
        if link.get("is_original"):
            link["item_id"] = keys[link["peer"]]
    assert set(keys.values()) == {r["item_id"] for r in obj["c_private"]["links"].values() if r.get("item_id")}
    terra.check_inputs(case, obj)
    put(p/"source_manifest.json", {"files":{k:digest(p/(k+".json")) for k in (*terra.REQUIRED,"basis","grading")},
                                  "linked_items":obj["c_private"]["links"]})
    return obj

def role(case, name):
    folder = NAT/"issuers"/case
    if name=="A0":
        data = {k:read(folder/(k+".json")) for k in ("items","a0")}
        terra.check_inputs(case,data)
        p = data["a0"]
        check = lambda a:terra.check_a0(data["items"],p,a)
    else:
        data = inputs(case)
        p = data["c"]
        check = lambda a:terra.check_c(p,a)
    op = NAT/"roles"/case
    try:
        answer = ensure_model().run(case,name,p,check)
        put(op/(name+".json"),answer)
        return "valid"
    except StopBatch:
        raise
    except StageFailure as e:
        put(op/(name+".failure.json"),{"reason":str(e)})
        return "failed"

def audit_and_merge(case):
    data = inputs(case)
    op = NAT/"roles"/case
    roles = {k:read(op/(k+".json")) for k in ("A0","C")}
    assert roles["A0"]["id"] != roles["C"]["id"]
    audit = read(op/"source_review.json")
    required = {i["id"] for i in data["items"][:2]} | {v["item_id"] for v in data["c_private"]["links"].values() if v.get("item_id")}
    assert set(audit)==required and all(row["status"] in {"insufficient","conditional","citation_mismatch","verified"} and row["reason"].strip() for row in audit.values())
    merged, src = terra.merge(data, roles, audit)
    put(op/"merged.json",{"items":merged,"sources":src})
    acts = [r["item_id"] for r in merged if all(r[k]["comparable"] and r[k]["state"]=="수용" for k in ("a0","c"))]
    put(op/"accepted_candidates.json",acts)
    return acts

def grade(case):
    blind.BASE = NAT
    return blind.grade(case)["n"]

def grade_seal(case):
    blind.BASE = NAT
    blind.seal_grades(case)
    return len(read(NAT/"blind"/case/"sealed.json")["grades"])

def select(case):
    assessor = ensure_model()
    data = inputs(case)
    merged = read(NAT/"roles"/case/"merged.json")
    signals = read(NAT/"signals"/(case+".json"))
    known = {r["id"] for r in data["items"]}
    assert all(s["item_id"] in known and set(s["original_evidence_ids"]) <= set(merged["sources"]) for s in signals)
    cohort = sorted(p.name for p in (NAT/"issuers").iterdir() if re.fullmatch(r"\d{14}",p.name))
    for arm in (("with","without") if cohort.index(case)%2==0 else ("without","with")):
        destination = NAT/"ranking"/case/arm
        class Wrapped:
            def run(self, receipt, stage, packet, validator):
                assert packet["triz"]==[]
                packet = {**packet, "triz":signals if arm=="with" else []}
                put(destination/(stage+"_payload.json"),packet)
                return assessor.run(receipt+"/"+arm,stage,packet,validator)
        try:
            result = terra.rank(case,data,merged["items"],merged["sources"],Wrapped(),destination)
            result.update(triz=signals if arm=="with" else [], arm=arm, empty_control=not signals)
            put(destination/"ranking.json",result)
        except StopBatch:
            raise
        except StageFailure as e:
            put(destination/"failure.json",{"case":case,"reason":str(e)})
    return len(signals)

def review(item):
    case = item.split("-")[0]
    # Allocate blinded fresh time in a separate workspace for reused historical material.
    source = NAT if (NAT/"issuers"/case/"grading.json").exists() else HIST
    blind.BASE = OUT/"proxy"
    dst = blind.BASE/"issuers"/case
    for key in ("grading","items"):
        blind.write_once(dst/(key+".json"),(source/"issuers"/case/(key+".json")).read_bytes())
    outcome=blind.timed_review(case,item)
    folder=blind.BASE/"timing"/case/item
    if not outcome["valid_review"]:
        data=read(folder/"request.json")
        pages=data["input"]["original_physical_pages"]
        accepted=compatible_submit(folder,blind.ROLE,blind.REVIEW,data["input"],
                                   lambda a:blind.verify_answer(a,pages))
        attempts=[read(p) for p in folder.glob("attempt-*/closed.json")]
        outcome={**outcome,"valid_review":True,"missing_reason":None,
                 "recovery":accepted["recovery"],"chosen_attempt":accepted["attempt"],
                 "first_valid_review_seconds":accepted["elapsed_seconds"]+accepted["verification_seconds"],
                 "whole_seconds":outcome["packet_prep_seconds"]+sum(r["elapsed_seconds"] for r in attempts)+accepted["verification_seconds"]}
        put(folder/"recovered_timing.json",outcome)
    return outcome["valid_review"]

def main():
    commands = {"prepare":prepare,"a0":lambda c:role(c,"A0"),"c":lambda c:role(c,"C"),
                "merge":audit_and_merge,"grade":grade,"seal":grade_seal,"select":select,"time":review}
    ap = argparse.ArgumentParser()
    ap.add_argument("step",choices=commands)
    ap.add_argument("cases",nargs="+")
    args = ap.parse_args()
    def run(v):
        try:
            return [v,commands[args.step](v)]
        except Exception as exc:
            return [v,type(exc).__name__,str(exc)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses=list(pool.map(run,args.cases))
    print(json.dumps(statuses,ensure_ascii=False),flush=True)
    if any(len(s)>2 for s in statuses):
        raise SystemExit(1)

if __name__=="__main__":
    main()

