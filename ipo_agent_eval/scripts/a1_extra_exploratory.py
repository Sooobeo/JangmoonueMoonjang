"""Run a separately recorded A1 comparison with a verified alternate C supplement."""

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts import a1_extra_run as run
from scripts import a1_extra_trials as trials


CANONICAL = run.EXP
EXP = CANONICAL / "exploratory"


def register():
    run.EXP = trials.EXP = EXP
    run.lock(EXP / "protocol.json", {
        "study": "exploratory alternate C supplement",
        "reason": "historical first eligible same-industry candidate cannot be verified",
        "primary_cohort_eligible": False,
        "canonical_protocol_sha256": run.digest(CANONICAL / "protocol.json"),
        "roster_sha256": run.digest(run.ROSTER),
        "runner_sha256": run.digest(Path(__file__)),
        "reuse": "same verified A0 response, original question registry and independent original grades",
        "comparison": ["A1-N", "A1-S"],
        "candidate_admission": "documented sector match with pre-filing material and choice trace",
    })
    run.lock(EXP / "audit_roster.json", run.read(CANONICAL / "audit_roster.json"))
    run.configure_blind()


def compare(row, roster):
    receipt = row["receipt"]
    original = CANONICAL / "issuers" / receipt
    candidate = EXP / "issuers" / receipt
    status = run.read(candidate / "c_status.json")
    strict_status = run.read(original / "c_status.json")
    if not status["ready"] or strict_status["ready"]:
        raise ValueError("Alternate C evidence not ready")
    for key in ("a0", "items", "b", "catalog", "grading", "basis", "basis_release", "basis_review"):
        name = f"{key}.json"
        run.blind.write_once(candidate / name, (original / name).read_bytes())
        if run.digest(candidate / name) != run.digest(original / name):
            raise ValueError(f"Canonical original input changed: {name}")

    directory = EXP / "terra" / receipt
    a0_file = CANONICAL / "terra" / receipt / "A0.json"
    a0 = run.read(a0_file)
    data = run.inputs(row)
    run.terra.check_a0(data["items"], data["a0"], a0["answer"])
    run.lock(directory / "crosswalk.json", {
        "canonical_a0_sha256": run.digest(a0_file), "canonical_a0_response_id": a0["id"],
        "canonical_registry_sha256": run.digest(original / "items.json"),
        "canonical_grade_path": f"blind/{receipt}/sealed.json",
        "exploratory_c_sha256": run.digest(candidate / "c.json"),
        "c_scope": status.get("scope"), "canonical_c_gate": strict_status,
    })
    run.lock(directory / "A0.json", a0)
    c = run.assessor().run(receipt, "C", data["c"], lambda answer: run.terra.check_c(data["c"], answer))
    run.lock(directory / "C.json", c)
    roles_sha = run.lock(directory / "roles.json", {"A0": a0, "C": c})
    original_ids = [item["id"] for item in data["items"][:2]]
    original_ids.extend(link["item_id"] for link in data["c_private"]["links"].values() if link.get("item_id"))
    run.lock(directory / "audit_template.json", {"roles_sha256": roles_sha, "records": {
        key: {"status": None, "reason": ""} for key in original_ids}})
    audit = run.role_audit(row)
    signal = trials.triz(row)
    paired = run.select(row, roster)
    return {"audit": audit, "triz": signal, "paired": paired}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--receipt", action="append")
    args = parser.parse_args()
    roster = run.read(run.ROSTER)
    if roster["status"] != "frozen":
        parser.error("Requires canonical frozen roster")
    rows = roster["records"]
    ready = []
    for row in rows:
        key = row["receipt"]
        status = EXP / "issuers" / key / "c_status.json"
        if (not args.receipt or key in args.receipt) and status.exists() and run.read(status)["ready"]:
            if (CANONICAL / "terra" / key / "A0.json").exists():
                ready.append(row)
    if not ready:
        print("No compatible alternate C and completed canonical A0 pair to run.")
        return 0
    register()

    def process(row):
        receipt = row["receipt"]
        try:
            if run.HALTED.is_set():
                raise run.StopBatch("previous_receipt_stopped_batch")
            result = compare(row, rows)
        except (OSError, ValueError, RuntimeError) as exc:
            if isinstance(exc, run.StopBatch):
                run.HALTED.set()
            key = hashlib.sha256(str(exc).encode()).hexdigest()[:12]
            run.lock(EXP / "stage_errors" / receipt / f"{type(exc).__name__}-{key}.json", {
                "receipt": receipt, "type": type(exc).__name__, "reason": str(exc)})
            print(receipt, type(exc).__name__, str(exc), flush=True)
            return False
        print(receipt, result, flush=True)
        return True

    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(process, ready))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
