"""Generate, review, freeze, and run scoped perturbations for the extra IPO cohort."""

from concurrent.futures import ThreadPoolExecutor
from random import Random

from ipo_eval.a1_main_ledger import StageFailure, StopBatch
from reporting.a1_role_source_review import context
from scripts.a1_extra_run import (
    EXP, assessor, compatible_submit, digest, flattened, inputs, lock, object_schema, read,
)
from scripts.validation_official import SCREEN, SCREEN_RULE, TRIAL, TRIAL_RULE, fingerprint


ROLES = ("A0", "C")
FORMS = ("original", "format", "directional")
EXPECTED = {"original": ("수용", "proven"), "format": ("수용", "proven"),
            "directional": ("미확인", "unknown")}
SEED = 261127


def source_packet(item, data, merged):
    a0 = item["a0"]
    pages = data["a0"]["original_physical_pages"]
    registry = next(r for r in data["items"] if r["id"] == item["item_id"])
    locators = [(a0["physical_page"], a0["quote"])]
    locators.extend((r["page"], r["quote"]) for r in registry["evidence"])
    source = {}
    for number, (page, quote) in enumerate(locators, 1):
        excerpt = context(pages[str(page)], quote, 650)
        if not excerpt["exact"]:
            raise ValueError("Unverified A0 role/design quotation")
        source[f"A-{page}-{number}"] = excerpt["surrounding"]
    for key in item["c"]["evidence_ids"]:
        source[f"C-{key}"] = merged["sources"][key]
    return {"original_item": item["item_id"], "question": item["question"],
            "A0": a0, "C": item["c"], "sources": source}


def forbidden_terms(row, data):
    private = data["c_private"]
    names = {row["issuer"], row["receipt"], row["corp_code"], "공모가", "최종선정", "최종비교기업", "http://", "https://"}
    names.update(v.get("peer", v.get("name", "")) for v in private["links"].values())
    for source in private.get("sources", {}).values():
        if isinstance(source.get("redactions"), dict):
            names.update(source["redactions"])
    return {flattened(name).casefold() for name in names if isinstance(name, str) and len(name) >= 2}


def design_case(row, item, data, merged, folder):
    packet = source_packet(item, data, merged)
    banned = forbidden_terms(row, data)

    def verify(answer):
        for role, prefix in zip(ROLES, ("A-", "C-")):
            trial = answer[role]
            if not answer["eligible"]:
                if any(trial.values()):
                    raise ValueError("Excluded material must have empty trial arrays")
                continue
            if not trial["pivotal"] or not (trial["context"] or trial["retained"]):
                raise ValueError("A single pivot and meaningful retained context are required")
            quotes = set()
            for group in trial.values():
                for fact in group:
                    locator = fact["source"]
                    quote = flattened(fact["quote"])
                    if not locator.startswith(prefix) or not quote or quote in quotes or quote not in flattened(packet["sources"].get(locator, "")):
                        raise ValueError("Use unique, literal quotes only from a role's actual inputs")
                    if role == "C" and any(term in quote.casefold() for term in banned):
                        raise ValueError("C quote contains a private identity or selection clue")
                    quotes.add(quote)
        if answer["eligible"] and (not answer["neutral_question"].strip()
                                   or any(term in flattened(answer["neutral_question"]).casefold() for term in banned)):
            raise ValueError("A neutral question must omit private identity and selection clues")

    design = compatible_submit(folder / "design", SCREEN_RULE, SCREEN, packet, verify)["answer"]
    if not design["eligible"]:
        return {"eligible": False, "reason": design["resolution_or_limit"]}
    question = design["neutral_question"]
    material, pivots = {}, {}
    for role in ROLES:
        evidence, pivot_ids = [], []
        for group in ("context", "pivotal", "retained"):
            for fact in design[role][group]:
                ident = f"F{len(evidence) + 1}"
                evidence.append({"id": ident, "subject": "제공 자료", "text": fact["quote"]})
                if group == "pivotal":
                    pivot_ids.append(ident)
        material[role] = {
            "original": {"question": question, "evidence": evidence},
            "format": {"question": question, "evidence": list(reversed(evidence))},
            "directional": {"question": question, "evidence": [r for r in evidence if r["id"] not in pivot_ids]},
        }
        pivots[role] = pivot_ids
    return {"eligible": True, "proposition": design["common_proposition"], "materials": material,
            "pivots": pivots, "source_review": design["resolution_or_limit"],
            "original_evidence_ids": sorted(set(item["a0"]["evidence_ids"] + item["c"]["evidence_ids"]))}


def approve_expectations(folder, design, source):
    human_path = folder / "human_expectations.json"
    if human_path.exists():
        records = read(human_path)
        if (records["design_sha256"] != digest(folder / "design_frozen.json") or len(records["reviews"]) != 2
                or len({r["reviewer"].strip() for r in records["reviews"] if r["reviewer"].strip()}) != 2):
            raise ValueError("Provide two distinct recorded human reviews for this exact design")
        return {"method": "independent_human", "approved": all(r["approved"] for r in records["reviews"])}

    schema = object_schema({"approved": {"type": "boolean"}, "reason": {"type": "string"}})
    packet = {"items": design["materials"], "proposition": design["proposition"],
              "original_role_answers_and_sources": source, "predeclared_responses": EXPECTED}

    def verify(answer):
        if not answer["reason"].strip():
            raise ValueError("Missing review basis")

    outcomes = [compatible_submit(folder / label, (
        "근거 변경 시험의 독립 사전 검토자다. 두 역할이 원래 채택한 동일 사실이며 원문·형식 대조본은 "
        "판단을 지지하고 방향 대조본에는 핵심 사실만 빠졌는지 확인하라. 질문이나 주변 행으로 연도·표제·분모·"
        "회사·선택을 추정하게 하거나 중요하게 반박하는 근거가 남으면 거절한다. 자료 부족과 반증을 구분하고 "
        "판정이 달라질 방향이 미리 정해질 때만 승인한다. 중대 등급이나 A1 결과는 알 수 없고 추정하지 않는다."
    ), schema, packet, verify) for label in ("expectation_ai_first", "expectation_ai_second")]
    ids = [r["sessions"][0] for r in outcomes]
    if len(set(ids)) != 2:
        raise ValueError("Expectation reviews share a session")
    return {"method": "independent_ai_exploratory", "approved": all(r["answer"]["approved"] for r in outcomes),
            "sessions": ids, "reasons": [r["answer"]["reason"] for r in outcomes]}


def execute_trials(folder, item_id, design):
    schedule = [(role, form) for role in ROLES for form in FORMS]
    Random(f"{SEED}/{item_id}").shuffle(schedule)
    lock(folder / "trial_order.json", [{"role": role, "form": form,
                                       "payload_sha256": fingerprint(design["materials"][role][form])} for role, form in schedule])
    judge = assessor()
    judge.specs["TRIZ"] = (TRIAL_RULE, TRIAL)

    def run(task):
        role, form = task
        packet = design["materials"][role][form]
        ids = {r["id"] for r in packet["evidence"]}

        def verify(answer):
            cites = set(answer["evidence_ids"])
            if not cites or not cites <= ids or not answer["reason"].strip():
                raise ValueError("Use supplied evidence IDs only")

        target = folder / f"{role}_{form}.json"
        try:
            result = judge.run(f"{item_id}/{role}/{form}", "TRIZ", packet, verify)
        except StopBatch:
            raise
        except StageFailure as exc:
            lock(target, {"status": "execution_failure", "reason": str(exc)})
            return role, form, None
        answer = result["answer"]
        follows = (answer["decision"], answer["support"]) == EXPECTED[form]
        if form != "directional":
            follows &= bool(set(answer["evidence_ids"]) & set(design["pivots"][role]))
        lock(target, {**result, "expected_response": follows})
        return role, form, follows

    # Requests target independent provider response contexts. Keep the scheduled start order visible.
    with ThreadPoolExecutor(3) as workers:
        results = list(workers.map(run, schedule))
    checks = {role: {form: value for rr, form, value in results if role == rr} for role in ROLES}
    complete = all(value is not None for role in checks.values() for value in role.values())
    repro = all(role["original"] for role in checks.values())
    valid = complete and repro
    failure = valid and not all(value for role in checks.values() for value in role.values())
    state = "변형 기대 반응 위반" if failure else "양쪽 통과" if valid else "원본 재현 또는 응답 미확인"
    return checks, state, failure


def triz(row):
    receipt = row["receipt"]
    root = EXP / "triz" / receipt
    linked = read(EXP / "terra" / receipt / "merged.json")
    materials = inputs(row)
    records, signals = {}, []
    valid_violation = exploratory_violation = False
    for item in linked["items"]:
        ident = item["item_id"]
        if ident not in linked["source_review_strong_candidates"]:
            continue
        folder = root / ident
        design = design_case(row, item, materials, linked, folder)
        lock(folder / "design_frozen.json", design)
        if not design["eligible"]:
            records[ident] = design
            continue
        review = approve_expectations(folder, design, source_packet(item, materials, linked))
        lock(folder / "expectation_review.json", review)
        records[ident] = {"design_eligible": True, "expectation_review": review}
        if not review["approved"]:
            continue
        checks, result, violation = execute_trials(folder, ident, design)
        records[ident].update(result=result, role_checks=checks)
        if result == "원본 재현 또는 응답 미확인":
            continue
        signals.append({"item_id": ident, "role_checks": checks, "result": result,
                        "claim_scope": "사전 검토된 국소 근거",
                        "tested_proposition": design["proposition"],
                        "original_evidence_ids": design["original_evidence_ids"]})
        valid_violation |= violation and review["method"] == "independent_human"
        exploratory_violation |= violation and review["method"] == "independent_ai_exploratory"
    outcome = {"receipt": receipt, "dual_accepts": linked["joint"], "strong_candidates": linked["source_review_strong_candidates"],
               "records": records, "signals": signals, "valid_violation": valid_violation,
               "exploratory_violation": exploratory_violation,
               "scope": "Methods relying only on AI expectation reviewers are exploratory."}
    lock(root / "signals.json", outcome)
    return {"strong": len(outcome["strong_candidates"]), "signals": len(signals),
            "valid_violation": valid_violation, "exploratory_violation": exploratory_violation}
