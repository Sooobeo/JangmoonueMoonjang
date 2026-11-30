"""Independently verify the saved W13 requests, evidence, and actual handoffs."""

import argparse
import json
import sqlite3
from contextlib import closing

from scripts import a1_extra_run as run


def checked_ledger(exp):
    path = exp / "ledger.sqlite3"
    if not path.exists():
        return {}, {"requests": 0, "finished": 0}
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT attempt.*, outcome.status, outcome.body, outcome.body_hash,
                             outcome.input_n AS actual_input, outcome.output_n AS actual_output,
                             outcome.elapsed FROM attempt LEFT JOIN outcome USING (id)""").fetchall()
    for row in rows:
        request = json.loads(row["request"])
        if (run.terra.sha(row["request"]) != row["request_hash"] or request["model"] != run.terra.MODEL
                or request.get("tools") or request.get("store") is not False):
            raise ValueError(f"Request hash, fixed model, or tool boundary mismatch: {row['id']}")
        if row["body"] is not None and run.terra.sha(row["body"]) != row["body_hash"]:
            raise ValueError(f"Response hash mismatch: {row['id']}")
    known = [r for r in rows if r["actual_input"] is not None and r["actual_output"] is not None]
    return {row["id"]: row for row in rows}, {
        "requests": len(rows), "finished": sum(r["elapsed"] is not None for r in rows),
        "input_tokens": sum(r["actual_input"] for r in known),
        "output_tokens": sum(r["actual_output"] for r in known),
        "response_usage_records": len(known),
    }


def response(record, ledger, stage):
    row = ledger[record["attempt"]]
    if (row["stage"] != stage or row["body_hash"] != record["response_sha256"]
            or row["request_hash"] != record["wire_sha256"] or json.loads(row["body"])["id"] != record["id"]):
        raise ValueError(f"Response provenance does not match saved ledger: {record['id']}")


def verify_issuer(exp, ledger, row, canonical):
    receipt = row["receipt"]
    original = exp / "issuers" / receipt
    result = {"receipt": receipt, "cohort": row["cohort"], "scope": "canonical" if canonical else "exploratory"}
    terra = exp / "terra" / receipt
    if (terra / "A0.json").exists():
        a0 = run.read(terra / "A0.json")
        items = run.read(original / "items.json")
        run.terra.check_a0(items, run.read(original / "a0.json"), a0["answer"])
        if canonical:
            response(a0, ledger, "A0")
        else:
            old_a0 = run.EXP / "terra" / receipt / "A0.json"
            crosswalk = run.read(terra / "crosswalk.json")
            if a0 != run.read(old_a0) or crosswalk["canonical_a0_sha256"] != run.digest(old_a0):
                raise ValueError(f"Exploratory A0 crosswalk does not match canonical response: {receipt}")
        result["a0_items"] = len(items)
    if (terra / "C.json").exists():
        c = run.read(terra / "C.json")
        run.terra.check_c(run.read(original / "c.json"), c["answer"])
        response(c, ledger, "C")
        if c["id"] == a0["id"]:
            raise ValueError(f"Role response used by both roles: {receipt}")
        result["c_response"] = True
    blind = run.EXP / "blind" / receipt
    if (canonical or "a0_items" in result) and (blind / "sealed.json").exists():
        source = run.EXP / "issuers" / receipt
        grading, items = (run.read(source / name) for name in ("grading.json", "items.json"))
        sealed = run.read(blind / "sealed.json")
        if set(sealed["grades"]) != {item["id"] for item in items}:
            raise ValueError(f"Sealed original grade population differs from frozen items: {receipt}")
        sessions = []
        for stage in ("first", "second", "reconcile"):
            path = blind / stage
            if (path / "accepted.json").exists():
                accepted = run.read(path / "accepted.json")
                request = run.read(path / "request.json")
                ids = {r["item_id"] for r in request["input"]["items"]}
                allowed = run.blind.grade_packet(grading, items, ids if stage == "reconcile" else None)
                if request["input"] != allowed or accepted["tool_events"] and not accepted.get("recovery"):
                    raise ValueError(f"Unblinded or unisolated grade request: {receipt}/{stage}")
                sessions.extend(accepted["sessions"])
        if len(set(sessions)) != len(sessions) or len(sessions) < 2:
            raise ValueError(f"Original grading sessions were not independent: {receipt}")
        result["sealed_grade_items"] = len(sealed["grades"])
    for arm in ("A1-N", "A1-S"):
        folder = exp / "ranking" / receipt / arm
        path = folder / "ranking.json"
        if not path.exists():
            continue
        output = run.read(path)
        if output["arm"] != arm or (arm == "A1-N" and output["triz"]):
            raise ValueError(f"Unexpected ranking condition: {receipt}/{arm}")
        for stage, result_key in (("A1_LOOK", "lookup_run"), ("A1_SELECT", "decision_run")):
            request_record = ledger[output[result_key]]
            sent = json.loads(json.loads(request_record["request"])["input"])
            if request_record["kind"] == "format_repair":
                sent = sent["input"]
            if (request_record["receipt"] != f"{receipt}/{arm}" or request_record["stage"] != stage
                    or sent != run.read(folder / f"{stage}_payload.json") or sent["triz"] != output["triz"]):
                raise ValueError(f"A1 outcome does not match its actual send: {receipt}/{arm}/{stage}")
        for mode in ("ai", "rule"):
            record = output[mode]
            if run.terra.allocate(record["items"], output["mandatory"]) != record:
                raise ValueError(f"Actual or fixed allocation differs from frozen K: {receipt}/{arm}/{mode}")
        result[arm] = True
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Save a dated study checkpoint only after final execution.")
    args = parser.parse_args()
    roster = run.read(run.ROSTER)["records"]
    out = {}
    for label, root in (("canonical", run.EXP), ("exploratory", run.EXP / "exploratory")):
        ledger, usage = checked_ledger(root)
        rows = [verify_issuer(root, ledger, row, label == "canonical") for row in roster]
        out[label] = {"usage": usage, "rows": rows}
    if args.write:
        run.lock(run.EXP / "checks" / "live_verification.json", out)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
