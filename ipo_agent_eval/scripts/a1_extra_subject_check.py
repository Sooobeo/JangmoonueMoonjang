"""Post hoc C follow-up restoring document origin labels in one observed perturbation."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from random import Random

from ipo_eval.a1_main_ledger import Ledger, StageFailure, StopBatch
from scripts import a1_extra_run as run
from scripts.validation_official import TRIAL, TRIAL_RULE, fingerprint


RECEIPT = "20261016000412"
ITEM = RECEIPT + "-08"
FORMS = ("original", "format", "directional")
MODES = ("unmarked_repeat", "origin_restored")
EXP = run.EXP / "diagnostics" / "subject_identity"


def freeze():
    original = run.EXP / "triz" / RECEIPT / ITEM
    source = run.EXP / "issuers" / RECEIPT / "c.json"
    input_design = run.read(original / "design_frozen.json")
    selected = run.read(original / "design" / "accepted.json")["answer"]["C"]
    original_c = run.read(source)
    claims = {r["evidence_id"]: r["text"] for r in original_c["issuer_evidence"]}
    issuer_refs = set(claims)
    claims.update({r["evidence_id"]: r["text"] for candidate in original_c["candidates"]
                   for r in candidate["business"] + candidate["financials"]})
    rows = [r for key in ("context", "pivotal", "retained") for r in selected[key]]
    subjects = {}
    for evidence, design in zip(input_design["materials"]["C"]["original"]["evidence"], rows, strict=True):
        key = design["source"].removeprefix("C-")
        if (evidence["text"] != design["quote"]
                or run.flattened(evidence["text"]) not in run.flattened(claims[key])):
            raise ValueError("Original C source links disagree with frozen material")
        subjects[evidence["id"]] = {"source_id": key, "subject": "발행사 자료" if key in issuer_refs else "후보 자료"}

    packets = {mode: {} for mode in MODES}
    for form in FORMS:
        packet = input_design["materials"]["C"][form]
        packets[MODES[0]][form] = packet
        tagged = {**packet, "evidence": [{**row, "subject": subjects[row["id"]]["subject"]}
                                        for row in packet["evidence"]]}
        if {**tagged, "evidence": [{**row, "subject": "제공 자료"} for row in tagged["evidence"]]} != packet:
            raise ValueError("Post hoc packet differs outside source labels")
        packets[MODES[1]][form] = tagged
    schedule = [(mode, form) for mode in MODES for form in FORMS]
    Random(2611270412).shuffle(schedule)
    study = {
        "item_id": ITEM, "scope": "post hoc diagnostic, original signal and rank stay preserved",
        "hypothesis": "marking issuer vs peer source may prevent a role from using issuer facts as peer evidence",
        "change": "subject labels only; same excerpts, question, role and model", "model": run.terra.MODEL,
        "source_sha256": run.digest(source), "original_design_sha256": run.digest(original / "design_frozen.json"),
        "original_observed_directional_sha256": run.digest(original / "C_directional.json"),
        "subjects": subjects, "packets": packets,
        "order": [{"mode": mode, "form": form, "sha256": fingerprint(packets[mode][form])} for mode, form in schedule],
    }
    run.lock(EXP / "protocol.json", study)
    return study, schedule


def main():
    study, schedule = freeze()
    ledger = Ledger(EXP / "ledger.sqlite3", run.digest(EXP / "protocol.json"))
    assessor = run.terra.Assessor(ledger, run.terra.Transport())
    assessor.specs["TRIZ"] = (TRIAL_RULE, TRIAL)

    def test(task):
        mode, form = task
        packet = study["packets"][mode][form]
        ids = {r["id"] for r in packet["evidence"]}

        def check(answer):
            if not answer["evidence_ids"] or not set(answer["evidence_ids"]) <= ids:
                raise ValueError("Only supplied source IDs may be cited")

        try:
            result = assessor.run(f"{ITEM}/{mode}/{form}", "TRIZ", packet, check)
        except StopBatch:
            raise
        except StageFailure as exc:
            result = {"failure": str(exc)}
        run.lock(EXP / mode / f"{form}.json", result)
        return mode, form, result.get("answer", result)

    with ThreadPoolExecutor(3) as pool:
        outcomes = list(pool.map(test, schedule))
    with closing(sqlite3.connect(EXP / "ledger.sqlite3")) as conn:
        requests, finished, usage, n_in, n_out = conn.execute("""
            SELECT count(*), count(outcome.status), count(outcome.input_n),
            coalesce(sum(outcome.input_n),0), coalesce(sum(outcome.output_n),0)
            FROM attempt LEFT JOIN outcome USING(id)""").fetchone()
    result = {"analysis": "descriptive repeated diagnostic; only one item and one repeat per condition and form",
              "protocol_sha256": run.digest(EXP / "protocol.json"), "responses": {mode: {
                  form: result for label, form, result in outcomes if mode == label} for mode in MODES},
              "usage": {"requests": requests, "finished": finished, "known_usage": usage,
                        "input_tokens": n_in, "output_tokens": n_out,
                        "estimated_standard_usd": round((n_in + n_out * 5) / 1_000_000, 8)}}
    run.lock(EXP / "results.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
