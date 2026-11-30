"""Prepare and run the additional IPO cohort using the frozen A1 contracts."""

import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import fitz

from ipo_eval.a1_main_ledger import Ledger, StageFailure, StopBatch
from reporting.a1_role_source_review import inspect as inspect_role_sources
from scripts import a1_main_blind as blind
from scripts import a1_main_terra as terra
from scripts.a1_triz_natural import compatible_submit  # Reuse isolated CLI validation.
from scripts.a1_triz_reset_run import TRIAL, TRIAL_RULE
from scripts.current_validation import COMMON


ROOT = terra.ROOT
WORK = ROOT / "reports/a1_extra/work"
EXP = WORK / "experiment"
ROSTER = WORK / "enrollment/roster.json"
read, lock = terra.read, terra.lock_json
ROLE_STATUS = ("verified", "conditional", "insufficient", "citation_mismatch")
HALTED = Event()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def flattened(text):
    return "".join(text.split())


def original(row):
    path = (ROOT / row["pdf_path"]).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError("Frozen PDF unavailable")
    if digest(path) != row["pdf_sha256"]:
        raise ValueError("Frozen PDF changed")
    return path


def prepare(row):
    receipt = row["receipt"]
    folder = EXP / "issuers" / receipt
    spec = read(folder / "basis_release.json")
    if spec["receipt"] != receipt or spec["sha256"] != row["pdf_sha256"]:
        raise ValueError("Basis and enrollment source differ")
    if [(item["family"], item["question"]) for item in spec["items"][:7]] != COMMON:
        raise ValueError("Common question order or scope differs from the frozen protocol")
    passages, evidence, items, mandatory, impacts = {}, {}, [], [], {}
    with fitz.open(original(row)) as doc:
        for position, item in enumerate(spec["items"], 1):
            ident = f"{receipt}-{position:02d}"
            pages = list(dict.fromkeys(item["pages"]))
            if not pages or not all(type(page) is int and 1 <= page <= len(doc) for page in pages):
                raise ValueError(f"Invalid physical pages: {ident}")
            for page in pages:
                if str(page) not in passages:
                    passages[str(page)] = doc[page - 1].get_text(sort=True)
            quote = item["quote"]
            if not flattened(quote) or flattened(quote) not in flattened(passages[str(pages[0])]):
                raise ValueError(f"Missing verbatim original quotation: {ident}")
            source_id = f"D{pages[0]:03d}." + hashlib.sha256(quote.encode()).hexdigest()[:10]
            evidence[source_id] = {"id": source_id, "page": pages[0], "quote": quote}
            items.append({"id": ident, "family": item["family"], "question": item["question"],
                          "target": item["target"], "original_choice": item["choice"],
                          "original_category": item.get("category"), "pages": pages,
                          "evidence": [evidence[source_id]]})
            impacts[ident] = item.get("impact")
            if item.get("mandatory"):
                mandatory.append(ident)
    if len({item["question"] for item in items}) != len(items):
        raise ValueError("Question labels must be unique within issuer")

    neutral = [{"item_id": item["id"], "question": item["question"],
                "question_type": item["family"], "pages": item["pages"]} for item in items]
    output = {
        "items": items, "catalog": {"pages": passages, "evidence": evidence},
        "b": {"rules": spec["checks"], "mandatory": mandatory, "price_impact_fraction": impacts},
        "a0": {"items": [{**row, "original_choice": item["original_choice"]}
                         for row, item in zip(neutral, items)], "original_physical_pages": passages},
        "grading": {"items": neutral, "pages": passages},
    }
    terra.check_inputs(receipt, output)
    for key, value in output.items():
        lock(folder / f"{key}.json", value)
    return {"items": len(items), "mandatory": len(mandatory), "physical_pages": len(passages)}


def inputs(row):
    receipt = row["receipt"]
    folder = EXP / "issuers" / receipt
    data = {key: read(folder / f"{key}.json") for key in terra.REQUIRED}
    by_peer = {item["target"]: item["id"] for item in data["items"] if item["family"] == "J2"}
    for link in data["c_private"]["links"].values():
        name = link.get("peer", link.get("name"))
        if not link["supplementary"] and (name not in by_peer or link.get("item_id") != by_peer[name]):
            raise ValueError(f"Original J2 candidate mapping is not sealed: {name}")
    if data["c_status"].get("sha256") not in (None, digest(folder / "c.json")):
        raise ValueError("Blinded payload hash changed")
    terra.check_inputs(receipt, data)
    lock(folder / "manifest.json", {
        "input_sha256": {key: digest(folder / f"{key}.json") for key in (
            *terra.REQUIRED, "grading", "basis", "basis_review", "basis_release")},
        "source_pdf_sha256": row["pdf_sha256"], "private_item_map": data["c_private"]["links"],
    })
    return data


def assessor():
    ledger = Ledger(EXP / "ledger.sqlite3", digest(EXP / "protocol.json"))
    return terra.Assessor(ledger, terra.Transport(), halted=HALTED)


def register(roster):
    lock(EXP / "protocol.json", {
        "model": terra.MODEL, "reasoning": "medium", "arms": ["A1-N", "A1-S"],
        "fixed_k": 1, "lookup_pages_max": 4, "allow_tools": False,
        "roster_sha256": digest(ROSTER), "runner_sha256": digest(Path(__file__)),
        "trial_runner_sha256": digest(Path(__file__).with_name("a1_extra_trials.py")),
        "grader_model": blind.MODEL, "historical_outputs_reused": False,
        "order": "alternates by enrolled order within cohort",
        "materiality": "same frozen rule and independent grading on original sources",
        "trial_rule_sha256": hashlib.sha256(TRIAL_RULE.encode()).hexdigest(),
        "roles": [r["receipt"] for r in roster],
    })
    path = EXP / "audit_roster.json"
    lock(path, {"rows": [{"receipt": r["receipt"], "pdf_sha256": r["pdf_sha256"],
                         "pdf_file": str(ROOT / r["pdf_path"])} for r in roster]})


def roles(row):
    receipt = row["receipt"]
    folder = EXP / "terra" / receipt
    data = inputs(row)
    terra.run_case(receipt, data, assessor(), folder, roles_only=True)
    return {"A0": digest(folder / "A0.json"), "C": digest(folder / "C.json")}


def a0_only(row):
    receipt = row["receipt"]
    directory = EXP / "issuers" / receipt
    data = {key: read(directory / f"{key}.json") for key in ("items", "a0")}
    result = terra.run_roles(receipt, data, assessor(), EXP / "terra" / receipt)
    return {"A0_response_id": result["A0"]["id"], "original_items": len(data["items"])}


def configure_blind():
    blind.BASE = EXP
    blind.CATALOG = EXP / "codex_catalog.json"
    blind.prepare_catalog()


def object_schema(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def role_audit(row):
    receipt = row["receipt"]
    data = inputs(row)
    folder = EXP / "terra" / receipt
    roles = read(folder / "roles.json")
    if roles["A0"]["id"] == roles["C"]["id"]:
        raise ValueError("Roles share a provider response ID")
    view = inspect_role_sources(receipt, base=EXP, roster=EXP / "audit_roster.json")
    needed = set(read(folder / "audit_template.json")["records"])
    claims = {key: {"question": value["question"], "A0": value["A0"], "C": value["C"]}
              for key, value in view["items"].items() if key in needed}
    schema = object_schema({"items": {"type": "array", "items": object_schema({
        "item_id": {"type": "string"}, "status": {"type": "string", "enum": list(ROLE_STATUS)},
        "reason": {"type": "string"}, "common_fact": {"type": ["string", "null"]},
        "unresolved_counterevidence": {"type": "boolean"},
    })}})

    def verify(answer):
        rows = answer["items"]
        if len(rows) != len(needed) or {item["item_id"] for item in rows} != needed:
            raise ValueError("Source audit does not cover the comparable item registry")
        for finding in rows:
            claim = claims[finding["item_id"]]
            source_c = claim["C"]
            valid = all(claim["A0"][key] for key in ("exact", "belongs_to_item", "input_matches_filing"))
            valid &= all(source_c[key] for key in ("registered", "own_evidence", "private_mapping_matches"))
            if not finding["reason"].strip() or (not valid and finding["status"] == "verified"):
                raise ValueError("Missing source audit rationale or unverified citation")

    result = compatible_submit(folder / "source_review", (
        "원문 인용 검수 담당자다. 항목별 C의 실제 인용이 C의 판단을 지지할 때만 verified를 쓴다. "
        "인용 불일치, 조건부, 자료 부족을 구분한다. A0와 C가 같은 판단에 동일한 대상·기간·범위·단위의 "
        "사실을 핵심 근거로 실제 인용했을 때만 common_fact에 그 사실을 적고 그 외에는 null을 적는다. "
        "중요한 반대 근거가 해소되지 않았으면 unresolved_counterevidence를 표시한다. "
        "주어진 두 응답과 인용만 검토하고 중대 등급이나 선별 순위를 만들지 않는다."
    ), schema, {"items": claims}, verify)
    audit = {r["item_id"]: r for r in result["answer"]["items"]}
    merged, source = terra.merge(data, roles, audit)
    joint = [r["item_id"] for r in merged if all(
        r[key]["state"] == "수용" and r[key]["comparable"] for key in ("a0", "c"))]
    strong = [key for key in joint if audit[key]["common_fact"] and not audit[key]["unresolved_counterevidence"]]
    lock(folder / "role_audit.json", {"records": audit, "roles_sha256": digest(folder / "roles.json")})
    lock(folder / "merged.json", {"items": merged, "sources": source,
                                 "joint": joint, "source_review_strong_candidates": strong})
    return {"linked": len(merged), "joint_accepts": joint, "strong_candidates": strong}


def grade(row):
    receipt = row["receipt"]
    proposal = blind.grade(receipt)
    required = {k: v for k, v in proposal["items"].items() if v["requires_source_audit"]}
    folder = EXP / "blind" / receipt
    if required:
        registry_dir = EXP / "issuers" / receipt
        packet = blind.grade_packet(read(registry_dir / "grading.json"), read(registry_dir / "items.json"), required)
        # Disclose the citations to the source auditor only after independent votes are locked.
        packet["proposed"] = required
        schema = object_schema({"items": {"type": "array", "items": object_schema({
            "item_id": {"type": "string"}, "supported": {"type": "boolean"}, "basis": {"type": "string"},
        })}})

        def verify(answer):
            items = answer["items"]
            if len(items) != len(required) or {r["item_id"] for r in items} != set(required) or any(
                not r["basis"].strip() for r in items
            ):
                raise ValueError("Original source audit does not cover requested grades")

        result = compatible_submit(folder / "source_review", (
            "독립 원문 감사자다. 제안 등급을 인용이 실질적으로 뒷받침하는지 원문 범위에서 대조한다. "
            "중대는 가격이나 비교기업 판단을 바꾸는 확인된 근거 문제 또는 해당 근거의 적격 대안으로 "
            "주당 평가가액이 5% 이상 바뀌는 경우다. 단순 우려나 수치 민감도는 중대의 근거가 되지 않는다. "
            "자료 부족이나 원문 인용 불일치가 등급을 뒷받침하지 못하면 supported=false를 쓴다."
        ), schema, packet, verify)
        lock(folder / "source_audit.json", {v["item_id"]: {"supported": v["supported"], "basis": v["basis"]}
                                            for v in result["answer"]["items"]})
    blind.seal_grades(receipt)
    return {"sealed_items": proposal["n"], "source_audit_items": len(required)}


class A1SignalAssessor:
    def __init__(self, inner, arm, target, signals):
        self.inner, self.arm, self.target, self.signals = inner, arm, target, signals

    def run(self, receipt, stage, packet, verify):
        if packet["triz"] or set(packet).intersection(("grading", "grades", "probes", "c_private")):
            raise ValueError("Selector input breaks the frozen information boundary")
        packet = {**packet, "triz": self.signals}
        lock(self.target / f"{stage}_payload.json", packet)
        return self.inner.run(f"{receipt}/{self.arm}", stage, packet, verify)


def select(row, roster):
    receipt = row["receipt"]
    linked = read(EXP / "terra" / receipt / "merged.json")
    gate = read(EXP / "triz" / receipt / "signals.json")
    signals = gate["signals"]
    ids = {r["item_id"] for r in linked["items"]}
    if not all(s["item_id"] in ids and set(s["original_evidence_ids"]) <= set(linked["sources"]) for s in signals):
        raise ValueError("Signal references a non-original issue or unknown citation")
    order = [r["receipt"] for r in roster if r["cohort"] == row["cohort"]]
    arms = ("A1-N", "A1-S") if order.index(receipt) % 2 == 0 else ("A1-S", "A1-N")
    judge, data = assessor(), inputs(row)
    for arm in arms:
        target = EXP / "ranking" / receipt / arm
        if (target / "ranking.json").exists() or (target / "failure.json").exists():
            continue
        current = signals if arm == "A1-S" else []
        try:
            result = terra.rank(receipt, data, linked["items"], linked["sources"],
                                A1SignalAssessor(judge, arm, target, current), target)
            lock(target / "ranking.json", {**result, "arm": arm, "triz": current,
                                            "empty_repeat": not signals})
        except StopBatch:
            raise
        except StageFailure as exc:
            lock(target / "failure.json", {"failure": str(exc), "receipt": receipt, "arm": arm})
    for stage in ("A1_LOOK", "A1_SELECT"):
        files = [EXP / "ranking" / receipt / arm / f"{stage}_payload.json" for arm in ("A1-N", "A1-S")]
        if all(path.is_file() for path in files):
            left, right = [read(path) for path in files]
            if left.pop("triz") or right.pop("triz") != signals:
                raise ValueError("Pair exposes wrong signal by arm")
            if stage == "A1_SELECT":
                # Lookup is an allowed consequence of providing the same signal in A1_LOOK.
                left.pop("additional_read")
                right.pop("additional_read")
            if left != right:
                raise ValueError("Paired inputs differ outside signal and allowed lookup")
    return {"order": arms, "signals": len(signals), "valid_violation": gate["valid_violation"],
            "exploratory_violation": gate["exploratory_violation"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "inputs", "a0", "roles", "audit", "grade", "triz", "select"))
    parser.add_argument("--receipt", action="append")
    parser.add_argument("--cohort", choices=("calibration", "confirmation"))
    parser.add_argument("--workers", type=int, default=1, choices=range(1, 5))
    args = parser.parse_args()
    frozen_roster = read(ROSTER)
    if frozen_roster["status"] != "frozen" and args.step not in ("prepare", "inputs"):
        parser.error("Model execution requires the final frozen cohort")
    roster = frozen_roster["records"]
    records = [r for r in roster if (not args.receipt or r["receipt"] in args.receipt)
               and (not args.cohort or r["cohort"] == args.cohort)]
    if not records:
        parser.error("No matching frozen roster records")
    if frozen_roster["status"] == "frozen":
        register(roster)
    if args.step in ("audit", "grade", "triz"):
        configure_blind()
    from scripts.a1_extra_trials import triz

    def process(row):
        receipt = row["receipt"]
        dispatch = {"prepare": prepare, "inputs": lambda r: sorted(inputs(r)), "a0": a0_only, "roles": roles,
                    "audit": role_audit, "grade": grade, "triz": triz, "select": lambda r: select(r, roster)}
        try:
            if HALTED.is_set():
                raise StopBatch("previous_receipt_stopped_batch")
            result = dispatch[args.step](row)
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            if isinstance(exc, StopBatch):
                HALTED.set()
            lock(EXP / "stage_errors" / receipt / f"{args.step}-{type(exc).__name__}-"
                 f"{hashlib.sha256(str(exc).encode()).hexdigest()[:12]}.json", {"receipt": receipt,
                 "step": args.step, "error_type": type(exc).__name__, "reason": str(exc)})
            print(receipt, args.step, type(exc).__name__, str(exc), flush=True)
            return False
        print(receipt, args.step, result, flush=True)
        return True

    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(process, records))
    return 0 if all(results) else 1


if __name__ == "__main__":
    # A real module imported by sibling modules shares only this cohort's paths.
    from scripts.a1_extra_run import main

    raise SystemExit(main())
