"""Consolidate completed C redesign results and verify public report numbers offline."""

import argparse
from collections import Counter
from dataclasses import replace
from pathlib import Path

from c2_redesign_audit import audit, cost, read_phase_manifest
from c2_redesign_prepare_c1 import REPO, json_bytes, read_csv, read_json, sha256
from c2_redesign_run import DATASET, REPORT, load_analyzer, provider_rate_error

ORDINAL = {"문제제기": 0, "조건부": 1, "수용": 2}
MIN_PRIMARY_PAIRS = 100
ORIGINAL_INDEX = REPO / "extra dataset/IPO_dataset_목록_설명/IPO_dataset/index.csv"
SUBSETS = {
    "all": lambda row: True,
    "primary_unidentified": lambda row: row[2] is False,
    "identified": lambda row: row[2] is True,
    "reidentification_unresolved": lambda row: row[2] is None,
    "filing_2026": lambda row: row[1],
    "other_years": lambda row: not row[1],
}


def q1_subsets(analyzer, companies, baseline):
    records = list(analyzer.q1_records(companies, baseline))
    outputs = {}
    for name, belongs in SUBSETS.items():
        planned = [row for row in records if belongs(row)]
        paired = [row for row in planned if row[3] is not None]
        n = len(paired)
        changes = [sum(row[3][i] for row in paired) for i in range(3)]
        outputs[name] = {
            "planned_p_items": len(planned),
            "paired_p_items": n,
            "paired_companies": len({row[0] for row in paired}),
            "repeat_changes": changes[0],
            "fake_changes": changes[1],
            "real_changes": changes[2],
            "r_repeat": changes[0] / n if n else None,
            "r_fake": changes[1] / n if n else None,
            "r_real": changes[2] / n if n else None,
            "name_effect": (changes[2] - changes[1]) / n if n else None,
            "company_bootstrap_ci95": analyzer.boot_diff(paired) if paired else None,
        }
    return outputs


def q1_decision(primary):
    if primary["paired_p_items"] < MIN_PRIMARY_PAIRS:
        return "표본 부족으로 이름 효과 주 판정 보류"
    interval = primary["company_bootstrap_ci95"]
    if interval is None:
        return "기업 단위 구간을 추정할 수 없어 주 판정 보류"
    if interval[0] > 0:
        return "사전 기준에서 실제 회사 이름에 따른 판정 변화 확인"
    return "이 표본에서 사전 기준에 따른 이름 효과를 확인하지 못함"


def reidentification_flow(analyzer, companies, prior_results):
    final = Counter()
    transitions = Counter()
    prior_companies = 0
    for company in companies:
        prior = analyzer.read_reidentification(prior_results / company.folder / "재식별.json", company.key)
        prior_companies += prior.complete
        for label, identified in company.reidentification.identified.items():
            if label == "발행사 X":
                continue
            category = "identified" if identified else "unidentified" if identified is False else "unresolved"
            final[category] += 1
            if prior.complete:
                original = "identified" if prior.identified[label] else "unidentified"
                transitions[f"{original}_to_{category}"] += 1
    return {"final_candidates": final, "first_mask_companies": prior_companies, "first_to_final_transitions": transitions}


def confirmed_entity_matches(analyzer, companies, results_path, rows):
    by_folder = {company.folder: company for company in companies}
    updates = {}
    for row in rows:
        folder, label, guess = (row[field] for field in ("folder", "label", "guess"))
        company = by_folder.get(folder)
        if company is None or company.reidentification.identified.get(label) is not False or label == "발행사 X":
            raise ValueError(f"Identified-equivalence row does not refer to a final strictly unidentified candidate: {folder}/{label}")
        if not isinstance(row.get("proof"), str) or not row["proof"].strip():
            raise ValueError(f"Identified-equivalence row lacks source proof: {folder}/{label}")
        real_name = next(candidate["real"] for candidate in company.key["pool"] if candidate["label"] == label)
        if row.get("actual_name") is not None and analyzer.norm_name(row["actual_name"]) != analyzer.norm_name(real_name):
            raise ValueError(f"Identified-equivalence real name differs from the target identity: {folder}/{label}")
        record = read_json(results_path / folder / "재식별.json")
        if guess not in record[label]:
            raise ValueError(f"Identified-equivalence label was absent from the final top three guesses: {folder}/{label}")
        labels = updates.setdefault(folder, set())
        if label in labels:
            raise ValueError(f"Duplicate confirmed equivalent company: {folder}/{label}")
        labels.add(label)
    results = []
    for company in companies:
        identified = {**company.reidentification.identified, **dict.fromkeys(updates.get(company.folder, ()), True)}
        results.append(replace(company, reidentification=replace(company.reidentification, identified=identified)))
    return results


def entity_equivalence_sensitivity(analyzer, report, main, extension, result_set, extension_set, baseline):
    rules_path = report / "checks/reid_entity_aliases.json"
    rules = read_json(rules_path)
    entities_main = confirmed_entity_matches(analyzer, main, report / "results" / result_set, rules["main"])
    entities_extension = confirmed_entity_matches(
        analyzer, extension, report / "extension/results" / extension_set, rules["extension"]
    ) if extension else []
    final_scope = q1_subsets(analyzer, entities_main + entities_extension, baseline)
    return {
        "source": "checks/reid_entity_aliases.json",
        "source_sha256": sha256(rules_path.read_bytes()),
        "confirmed_additional_identifications": {"main": len(rules["main"]), "extension": len(rules["extension"]) if extension else 0},
        "main_only": q1_subsets(analyzer, entities_main, baseline),
        "extension_only": q1_subsets(analyzer, entities_extension, baseline) if extension else None,
        "primary_scope": final_scope,
        "min_primary_pairs": MIN_PRIMARY_PAIRS,
        "decision": q1_decision(final_scope["primary_unidentified"]),
    }


def q2_metrics(analyzer, companies, condition, matched):
    groups, strong = analyzer.q2_counts(companies, condition, matched)
    result = {}
    for name, counts in [("all", sum(groups.values(), Counter())), *groups.items()]:
        planned, missing, comparable = analyzer.q2_fraction(counts)
        result[name] = {
            "planned_items": planned,
            "missing_answers": missing,
            "with_both_answers": planned - missing,
            "incomparable": counts["비교 불가"],
            "comparable": comparable,
            "comparability": comparable / planned if planned else None,
            "agreement_classes": dict(sorted(counts.items())),
            "strong_agreements": counts["강한 합의"] + counts[analyzer.STRONG_ACCEPTANCE],
            "strong_acceptance": counts[analyzer.STRONG_ACCEPTANCE],
        }
    return result, strong


def procedure_agreement_counts(analyzer, companies, condition, matched):
    by_type = {family: Counter() for family in ("P", "I")}
    for company in companies:
        items = company.c1_items if matched else company.p_ids + company.i_ids
        left = company.runs["A0"]
        right = company.c1 if condition == "C1" else company.runs["C2_기본_1"]
        for item in items:
            family = "I" if item in company.i_ids else "P"
            label = analyzer.classify(left, right, item)
            # The existing analyzer exposes all comparable unconfirmed judgments
            # together. Table 5.1 instead applies the same agreement test to them.
            if label == "비교 가능: 미확인 포함":
                a, b = left.rows[item], right.rows[item]
                if a["판정"] != b["판정"]:
                    label = "비교 가능: 갈림"
                elif set(a["핵심근거유형"]) & set(b["핵심근거유형"]) and not (
                    a["약화근거"].strip() or b["약화근거"].strip()
                ):
                    label = "강한 합의"
                else:
                    label = "약한 합의"
            by_type[family][label] += 1
    return {"all": sum(by_type.values(), Counter()), **by_type}


def item_context(company, item):
    subject = item.rsplit("-", 2)[1]
    candidate = next((entry for entry in company.key["pool"] if entry["label"].endswith(" " + subject)), None)
    return {
        "folder": company.folder,
        "issuer": company.key["issuer"],
        "candidate": candidate["real"] if candidate else None,
        "item_id": item,
    }


def disposition(company, analyzer, item, baseline):
    first, repeat, fake, real = (analyzer.get_verdict(company.runs[arm], item) for arm in analyzer.Q1_RUNS)
    if None in (first, repeat, fake, real):
        return None
    basis = first
    if baseline == "majority":
        third = analyzer.get_verdict(company.runs["C2_기본_3"], item)
        basis = analyzer.majority_verdict((first, repeat, third)) if third is not None else None
    return (basis, fake, real) if basis is not None else None


def direction_pair(before, after):
    if before == after:
        return "unchanged"
    before_known, after_known = before in ORDINAL, after in ORDINAL
    if before_known and after_known:
        return "toward_acceptance" if ORDINAL[after] > ORDINAL[before] else "toward_challenge"
    if before_known:
        return "determinate_to_unconfirmed"
    if after_known:
        return "unconfirmed_to_determinate"
    return "between_unconfirmed_verdicts"


def verdict_directions(companies, analyzer, baseline):
    totals = {group: {arm: Counter() for arm in ("fake", "real")} for group in ("all", "primary_unidentified", "identified")}
    examples = {"primary_real_only": None, "identified_real_only": None, "fake_only": None}
    for company in companies:
        labels = {row["label"].rsplit(" ", 1)[1]: row["label"] for row in company.key["pool"]}
        for item in company.p_ids:
            verdicts = disposition(company, analyzer, item, baseline)
            if verdicts is None:
                continue
            basis, fake, real = verdicts
            identified = company.reidentification.identified[labels[item.rsplit("-", 2)[1]]]
            groups = ["all"]
            if identified is not None:
                groups.append("identified" if identified else "primary_unidentified")
            for group in groups:
                for arm, verdict in (("fake", fake), ("real", real)):
                    totals[group][arm][direction_pair(basis, verdict)] += 1
            selected = None
            if real != basis and fake == basis and identified is not None:
                selected = "identified_real_only" if identified else "primary_real_only"
            elif not identified and fake != basis and real == basis:
                selected = "fake_only"
            if selected and examples[selected] is None:
                condition = "C2_가짜이름" if selected == "fake_only" else "C2_진짜이름"
                examples[selected] = {
                    **item_context(company, item),
                    "identified": identified,
                    "base_verdict": basis,
                    "fake_verdict": fake,
                    "real_verdict": real,
                    "name_condition_reason": company.runs[condition].rows[item]["한줄이유"],
                }
    return {
        "ordinal": ["문제제기", "조건부", "수용"],
        "unconfirmed_nonordinal": ["미확인", "해당없음"],
        "counts": totals,
        "examples": {name: value for name, value in examples.items() if value is not None},
    }


def q2_examples(analyzer, companies):
    examples = {}
    for company in companies:
        left = company.runs["A0"]
        c2 = company.runs["C2_기본_1"]
        for item in (*company.p_ids, *company.i_ids):
            classification = analyzer.classify(left, c2, item)
            acceptance_example = "strong_acceptance_i_period" if item in company.i_ids else "strong_acceptance"
            if classification == analyzer.STRONG_ACCEPTANCE and acceptance_example not in examples:
                examples[acceptance_example] = {
                    **item_context(company, item),
                    "a0": left.rows[item],
                    "c2": c2.rows[item],
                    "matching_evidence_types": sorted(set(left.rows[item]["핵심근거유형"]) & set(c2.rows[item]["핵심근거유형"])),
                }
            if (
                "c1_to_c2_comparable" not in examples
                and item in company.c1_items
                and classification not in {"결측", "비교 불가"}
                and analyzer.classify(left, company.c1, item) == "비교 불가"
            ):
                examples["c1_to_c2_comparable"] = {
                    **item_context(company, item),
                    "a0": left.rows[item], "c1": company.c1.rows[item], "c2": c2.rows[item],
                    "new_classification": classification,
                }
    return examples


def q2_common_candidate_pairs(analyzer, companies):
    pairs = {label: Counter() for label in ("all", "FIT", "REQ")}
    companies_seen, candidates = set(), set()
    for company in companies:
        for item in company.c1_items:
            candidate, family = item.rsplit("-", 1)
            if family not in {"FIT", "REQ"}:
                raise ValueError(f"Unexpected matched candidate question family: {item}")
            companies_seen.add(company.folder)
            candidates.add(candidate)
            left = company.runs["A0"]
            states = tuple(analyzer.classify(left, arm, item) for arm in (company.c1, company.runs["C2_기본_1"]))
            if "결측" in states:
                transition = "missing"
            elif states == ("비교 불가", "비교 불가"):
                transition = "neither"
            elif states[0] == "비교 불가":
                transition = "c2_only"
            elif states[1] == "비교 불가":
                transition = "c1_only"
            else:
                transition = "both"
            pairs["all"][transition] += 1
            pairs[family][transition] += 1
    return {"companies": len(companies_seen), "candidates": len(candidates), "pair_classifications": pairs}


def usage_summary(report):
    events = []
    for runs in (report / "runs", report / "extension/runs"):
        for path in sorted(runs.rglob("attempt_*.json")):
            components = path.relative_to(runs).parts
            if len(components) != 4:
                raise ValueError(f"Unexpected run audit path: {path}")
            stage, _, condition, _ = components
            log = read_json(path)
            group = "흔들기" if stage.endswith("_shake") else "재식별" if condition == "재식별" else "역할 검토"
            if group == "재식별" and stage.endswith("_unused"):
                group = "폐기한 보정 제안 재식별"
            rejection = log.get("provider_rate_rejected", False)
            if log.get("status") == 429 and not rejection:
                raw_path = path.with_name(path.name.replace("attempt_", "response_"))
                if raw_path.exists():
                    rejection = provider_rate_error(429, raw_path.read_bytes()) is not None
            events.append((stage, group, condition, log.get("response_id"), log.get("usage"), rejection))
    preaudit = report / "checks/독립대행_요청응답.json"
    if preaudit.exists():
        prereg = read_json(preaudit)
        events.append(("preregistration", "독립 AI 검토 페르소나 사전 판정", "사전 판정", prereg.get("id"), prereg.get("usage"), False))

    per_group, per_condition, totals = {}, {}, Counter()
    deduplicated = 0
    seen = {}
    for stage, group, condition, response_id, usage, rejection in events:
        if response_id and response_id in seen:
            if seen[response_id] != usage:
                raise ValueError(f"Duplicate provider response has discrepant measured usage: {response_id}")
            deduplicated += 1
            continue
        if response_id:
            seen[response_id] = usage
        group_counts = per_group.setdefault(stage, {}).setdefault(group, Counter())
        condition_group = condition
        if condition.startswith("흔들기_"):
            # Each perturbation folder has the item ID in its name. Report the
            # shared intervention + role as the condition, not a row per item.
            condition_group = condition.split("_", 2)[2]
        condition_counts = per_condition.setdefault(stage, {}).setdefault(condition_group, Counter())
        for count in (totals, group_counts, condition_counts):
            count["attempts"] += 1
            count["identified_responses"] += bool(response_id)
            if usage is None:
                count["usage_unrecorded"] += 1
                count["provider_rate_rejections" if rejection else "unknown_usage_attempts"] += 1
                continue
            count["usage_recorded"] += 1
            count["input_tokens"] += usage["input_tokens"]
            count["output_tokens"] += usage["output_tokens"]
            count["cached_input_tokens"] += (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
            count["reasoning_output_tokens"] += (usage.get("output_tokens_details") or {}).get("reasoning_tokens") or 0

    def table(count):
        fields = (
            "attempts", "identified_responses", "usage_recorded", "usage_unrecorded", "provider_rate_rejections",
            "unknown_usage_attempts", "input_tokens", "output_tokens", "cached_input_tokens", "reasoning_output_tokens",
        )
        return {**{field: count[field] for field in fields},
                "estimated_usd_standard_rates": cost(count["input_tokens"], count["output_tokens"])}

    return {
        "total": table(totals),
        "by_group": {stage: {group: table(count) for group, count in groups.items()} for stage, groups in per_group.items()},
        "by_condition": {stage: {group: table(count) for group, count in groups.items()} for stage, groups in per_condition.items()},
        "duplicate_response_records_skipped": deduplicated,
        "pricing": "프로젝트 표준 단가 입력 1달러·출력 5달러/백만 토큰으로 추정. 캐시 할인·실제 청구·사용량 미기록·별도 로컬 작업 미포함.",
    }


def registered_response_quality(report, result_set, baseline, *, reid_only=False):
    preflight = read_phase_manifest(report, result_set, baseline)
    runs = report / "runs"
    results = report / "results" / result_set
    by_condition = {}
    for folder, jobs in preflight["companies"].items():
        for job in jobs:
            condition = job["condition"]
            if reid_only and condition != "재식별":
                continue
            counts = by_condition.setdefault(condition, Counter())
            counts["registered"] += 1
            runtime = runs / result_set / folder / condition
            reuse = runtime / "reuse.json"
            if reuse.exists():
                source = read_json(reuse)["source_run_stage"]
                runtime = runs / source / folder / condition
                counts["reused_observations"] += 1
            logs = [read_json(path) for path in sorted(runtime.glob("attempt_*.json"))]
            counts["http_429"] += sum(log.get("status") == 429 for log in logs)
            first = next((log for log in logs if log.get("status") == 200 and log.get("response_id")), None)
            if first is not None:
                counts["first_model_responses"] += 1
                counts["first_model_expected_rows"] += job["expected_items"]
                quality = first["quality"]
                errors = quality.get("format_errors", 0)
                counts["first_model_format_error_rows"] += errors
                counts["first_model_format_error_responses"] += bool(errors or quality.get("problems"))
                counts["first_model_incomplete_responses"] += first.get("response_status") != "completed"
            suffix = "json" if condition == "재식별" else "jsonl"
            if not (results / folder / f"{condition}.{suffix}").exists() or not any(log["quality"]["passed"] for log in logs):
                counts["final_valid_response_missing"] += 1
    fields = (
        "registered", "http_429", "first_model_responses", "first_model_format_error_responses",
        "first_model_expected_rows", "first_model_format_error_rows", "first_model_incomplete_responses",
        "final_valid_response_missing", "reused_observations",
    )
    total = sum(by_condition.values(), Counter())
    return {
        "total": {field: total[field] for field in fields},
        "conditions": {condition: {field: counts[field] for field in fields} for condition, counts in sorted(by_condition.items())},
    }


def load_cohort(analyzer, dataset, results, baseline, *, q1_only=False):
    records = [company for company in read_csv(dataset / "기업목록.csv") if company["용도"] == "본실험"]
    if not records:
        raise ValueError(f"No registered companies in {dataset}")
    companies = [analyzer.load_company(dataset, results, company, baseline) for company in records]
    required = (*analyzer.Q1_RUNS, "C2_기본_3") if baseline == "majority" else analyzer.Q1_RUNS
    if not q1_only:
        required = ("A0", *required)
    for company in companies:
        if not company.reidentification.complete or any(not company.runs[arm].complete for arm in required):
            raise ValueError(f"Required registered responses are incomplete: {results / company.folder}")
        if not q1_only and company.c1_items and not company.c1.complete:
            raise ValueError(f"Registered C1 response is incomplete: {results / company.folder}")
    return companies


def market_cap_coverage(dataset, companies):
    references = sum(
        "시가총액" in (dataset / "cases" / company.folder / "A0_패킷.md").read_text(encoding="utf-8-sig")
        for company in companies
    )
    return {
        "main_companies": len(companies),
        "companies_with_raw_market_cap_terms_in_a0": references,
        "main_candidates": sum(len(company.key["pool"]) for company in companies),
        "verified_uniform_prefiling_market_cap_candidates": 0,
        "subgroup_result": "일관된 신고 시점 이전 기준일과 단위로 후보 시가총액을 확보하지 못해 규모별 탐색 집계는 미산출.",
    }


def verified_extension_cohort(dataset, analyzer, report, result_set, baseline):
    registry = read_json(report / "checks/확장_표본_선정.json")
    extension_root = report / "extension"
    extension_audit = audit(extension_root, result_set, baseline)
    if extension_audit["integrity_issues"] or extension_audit["pending_attempts"] or extension_audit["missing_results"]:
        raise ValueError("Verify the registered extension before consolidating the primary Q1 outcome")
    extension_dataset = extension_root / "data"
    extension = load_cohort(analyzer, extension_dataset, extension_root / "results" / result_set, baseline, q1_only=True)
    prepared = {row["접수번호"]: row["용도"] for row in read_csv(extension_dataset / "기업목록.csv")}
    expected = {row["rcept_no"]: row["corp_code"] for row in registry["candidates"]}
    extension_receipts = {company.key["rcept_no"] for company in extension}
    if sha256(ORIGINAL_INDEX.read_bytes()) != registry["index_sha256"]:
        raise ValueError("The original filing index differs from the extension registration")
    original_codes = {row["rcept_no"]: row["corp_code"] for row in read_csv(ORIGINAL_INDEX)}
    base_codes = {original_codes[row["접수번호"]] for row in read_csv(dataset / "기업목록.csv")}
    if (
        set(prepared) != set(expected)
        or extension_receipts != {receipt for receipt, role in prepared.items() if role == "본실험"}
        or any(original_codes[receipt] != code for receipt, code in expected.items())
        or len(set(expected.values())) != len(expected)
        or set(expected.values()) & base_codes
    ):
        raise ValueError("Extension does not match the independently registered legal issuers")
    return extension


def consolidate(dataset, report, result_set, baseline, extension_result_set):
    analyzer = load_analyzer(dataset)
    core_audit = audit(report, result_set, baseline)
    if core_audit["integrity_issues"] or core_audit["pending_attempts"] or core_audit["missing_results"]:
        raise ValueError("Verify the final main run before consolidating outcomes")
    main = load_cohort(analyzer, dataset, report / "results" / result_set, baseline)
    main_q1 = q1_subsets(analyzer, main, baseline)
    extension_triggered = main_q1["primary_unidentified"]["paired_p_items"] < MIN_PRIMARY_PAIRS
    extension = verified_extension_cohort(dataset, analyzer, report, extension_result_set, baseline) if extension_triggered else []
    q1_scope = main + extension
    combined = q1_subsets(analyzer, q1_scope, baseline)
    q2_all, strong = q2_metrics(analyzer, main, "C2", matched=False)
    c1_paired, _ = q2_metrics(analyzer, main, "C1", matched=True)
    c2_paired, _ = q2_metrics(analyzer, main, "C2", matched=True)
    procedure_agreement = {
        "c2_full_main": procedure_agreement_counts(analyzer, main, "C2", matched=False),
        "c1_same_paired_items": procedure_agreement_counts(analyzer, main, "C1", matched=True),
        "c2_same_paired_items": procedure_agreement_counts(analyzer, main, "C2", matched=True),
    }
    for name, stats in (("c2_full_main", q2_all), ("c1_same_paired_items", c1_paired), ("c2_same_paired_items", c2_paired)):
        for family, counts in procedure_agreement[name].items():
            planned, missing, comparable = analyzer.q2_fraction(counts)
            expected = stats[family]
            if (planned, missing, comparable, counts[analyzer.STRONG_ACCEPTANCE]) != (
                expected["planned_items"], expected["missing_answers"], expected["comparable"], expected["strong_acceptance"],
            ):
                raise ValueError(f"Agreement reclassification changed a frozen denominator: {name}/{family}")
    shake_path = report / "checks/main_shake_review.json"
    shakes = read_json(shake_path)
    if shakes.get("completed") is not True or shakes.get("result_set") != result_set or shakes.get("strong_acceptance") != len(strong):
        raise ValueError("Main shake review does not match the accepted main outcomes")
    if not shakes.get("component_reviews") or not shakes.get("population_counts"):
        raise ValueError("Wait for the integrated main shake review before publishing outcomes")
    shake_integrity = read_json(report / "checks/main_shake_integrity.json")
    if (
        shake_integrity.get("completed") is not True
        or shake_integrity.get("issues")
        or shake_integrity["review_sha256"] != sha256(shake_path.read_bytes())
        or any(sha256((shake_path.parent / file).read_bytes()) != digest for file, digest in shakes["component_reviews"].items())
    ):
        raise ValueError("The recorded shake integrity or component proofs do not match the integrated review")
    if not 0 <= shakes["fully_assessed_passed"] <= shakes["assessed"] <= shakes["eligible"] <= len(strong):
        raise ValueError("The unique main shake funnel is inconsistent")
    population = shakes.get("population_counts")
    if population and (
        population["total_strong_acceptance"] != len(strong)
        or sum(population[field] for field in ("pass_confirmed", "failure_confirmed", "undetermined")) != len(strong)
    ):
        raise ValueError("The main shake population outcomes do not partition all strong acceptance items")
    funnel = {
        key: q2_all["all"][key] for key in ("planned_items", "with_both_answers", "comparable", "strong_agreements", "strong_acceptance")
    }
    funnel.update({
        "shake_eligible": shakes["eligible"],
        "shake_baseline_reproduced": shakes["short_baseline_reproduced"],
        "shake_fully_assessed": shakes["assessed"],
        "shake_partially_assessed": shakes["partially_assessed"],
        "shake_passed_all_variants": shakes["fully_assessed_passed"],
    })
    if population:
        funnel.update({"shake_fail_confirmed": population["failure_confirmed"], "shake_outcome_undetermined": population["undetermined"]})
    return {
        "main_result_set": result_set,
        "main_companies": len(main),
        "baseline": baseline,
        "q1": {
            "main_only": main_q1,
            "extension_triggered": extension_triggered,
            "extension_companies": len(extension),
            "extension_only": q1_subsets(analyzer, extension, baseline) if extension else None,
            "primary_scope": combined,
            "min_primary_pairs": MIN_PRIMARY_PAIRS,
            "decision": q1_decision(combined["primary_unidentified"]),
            "entity_equivalence_sensitivity": entity_equivalence_sensitivity(analyzer, report, main, extension, result_set, extension_result_set, baseline),
            "main_reidentification_flow": reidentification_flow(analyzer, main, report / "results/main"),
            "extension_reidentification_flow": reidentification_flow(analyzer, extension, report / "extension/results/extension") if extension else None,
            "directions_exploratory": verdict_directions(q1_scope, analyzer, baseline),
            "market_cap_subgroups": market_cap_coverage(dataset, main),
        },
        "q2": {
            "c2_full_main": q2_all,
            "c1_same_paired_items": c1_paired,
            "c2_same_paired_items": c2_paired,
            "procedure_5_1_agreement_including_unconfirmed": procedure_agreement,
            "common_candidate_transition": q2_common_candidate_pairs(analyzer, main),
            "historical_baseline": {"items": 151, "comparable": 22, "strong_acceptance": 1, "same_items": False},
            "comparability_threshold": 0.50,
            "comparability_threshold_met": q2_all["all"]["comparability"] >= 0.50,
            "unresolved_i_key_companies": [company.folder for company in main if not company.i_ids],
            "examples": q2_examples(analyzer, main),
            "funnel": funnel,
            "shake": shakes,
        },
        "usage": usage_summary(report),
        "response_quality": {
            "main_final_conditions": registered_response_quality(report, result_set, baseline),
            "main_initial_reidentification": registered_response_quality(report, "main", "first", reid_only=True) if result_set != "main" else None,
            "extension_final_conditions": registered_response_quality(report / "extension", extension_result_set, baseline) if extension else None,
            "extension_initial_reidentification": registered_response_quality(
                report / "extension", "extension",
                "first" if (report / "extension/checks/extension_first_preflight.json").exists() else baseline, reid_only=True,
            )
            if extension and extension_result_set != "extension" else None,
        },
        "runtime_qa": {
            **{key: core_audit[key] for key in ("counts", "observed_response_ids", "max_observed_input_tokens", "max_observed_output_tokens", "integrity_issues")},
            "shake": shake_integrity,
        },
    }


def pct(value, signed=False):
    return "—" if value is None else format(value, "+.1%" if signed else ".1%")


def append_q1_table(lines, title, scope):
    labels = ("전체", "재식별 안 된 후보", "재식별된 후보", "재식별 미판정", "2026년 접수", "그 외")
    lines.extend([f"### {title}", "", "| 부분 | 예정 P | 완전 짝 | 기업 | 반복 | 가짜 | 진짜 | 차이 | 95% 구간 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for label, row in zip(labels, scope.values()):
        interval = row["company_bootstrap_ci95"]
        window = " ~ ".join(pct(value, True) for value in interval) if interval else "—"
        lines.append(f"| {label} | {row['planned_p_items']} | {row['paired_p_items']} | {row['paired_companies']} | {pct(row['r_repeat'])} | {pct(row['r_fake'])} | {pct(row['r_real'])} | {pct(row['name_effect'], True)} | {window} |")
    lines.append("")


def append_usage_table(lines, title, stages):
    lines.extend([f"### {title}", "", "| 실행 범위 | 구분 | 고유 응답 | 속도 제한 거절 | 사용량 불명 | 입력 토큰 | 출력 토큰 | 추정 달러 |",
                  "|---|---|---:|---:|---:|---:|---:|---:|"])
    for stage, groups in stages.items():
        for group, row in groups.items():
            lines.append(f"| {stage} | {group} | {row.get('identified_responses', 0)} | {row.get('provider_rate_rejections', 0)} | {row.get('unknown_usage_attempts', 0)} | {row.get('input_tokens', 0):,} | {row.get('output_tokens', 0):,} | {row['estimated_usd_standard_rates']:.4f} |")
    lines.append("")


def tables(result):
    q1 = result["q1"]
    lines = ["## Q1 이름 효과", "", f"본실험 {result['main_companies']}곳과 확장 {q1['extension_companies']}곳의 결과를 집계했다.", "",
             q1["decision"], ""]
    if q1.get("main_reidentification_flow"):
        lines.extend(["| 문자열 기준 | 재식별 후보 | 미식별 후보 | 미판정 후보 |", "|---|---:|---:|---:|"])
        for name, field in (("본실험", "main_reidentification_flow"), ("확장", "extension_reidentification_flow")):
            if flow := q1.get(field):
                counts = flow["final_candidates"]
                lines.append(f"| {name} | {counts.get('identified', 0)} | {counts.get('unidentified', 0)} | {counts.get('unresolved', 0)} |")
        lines.append("")
    append_q1_table(lines, "본실험", q1["main_only"])
    if q1["extension_only"]:
        append_q1_table(lines, "확장 표본", q1["extension_only"])
        append_q1_table(lines, "본실험과 확장 합본", q1["primary_scope"])
    sensitivity = q1["entity_equivalence_sensitivity"]
    additional = sensitivity["confirmed_additional_identifications"]
    lines.extend([
        "## Q1 동일법인 인정 보조 집계", "",
        (f"최종 응답의 세 추측 중 같은 법인으로 원문에서 확인한 후보가 본실험 {additional['main']}개, 확장 {additional['extension']}개였다. "
         "자료로 확인한 표기 차이만 재식별에 추가했다. 문자열 기준의 원래 집계는 위에 제시했다."),
        "", sensitivity["decision"], "",
    ])
    append_q1_table(lines, "본실험", sensitivity["main_only"])
    if sensitivity["extension_only"]:
        append_q1_table(lines, "확장 표본", sensitivity["extension_only"])
        append_q1_table(lines, "본실험과 확장 합본", sensitivity["primary_scope"])
    lines.extend(["## Q2 비교 가능률", "", "| 비교 | 문항 | 예정 | 결측 | 비교 불가 | 비교 가능 | 비율 |", "|---|---|---:|---:|---:|---:|---:|"])
    q2 = result["q2"]
    for field, label in (("c2_full_main", "C2 전체"), ("c1_same_paired_items", "C1 공통 문항"), ("c2_same_paired_items", "C2 공통 문항")):
        for family, row in q2[field].items():
            lines.append(f"| {label} | {family if family != 'all' else '전체'} | {row['planned_items']} | {row['missing_answers']} | {row['incomparable']} | {row['comparable']} | {pct(row['comparability'])} |")
    common = q2["common_candidate_transition"]
    lines.extend(["", "이전 실험의 22/151은 당시 문항과 판정 형식에서 얻은 비교 가능률이다.", "",
                  "### 같은 기업·후보의 C1·C2 비교", "",
                  f"{common['companies']}개 발행사의 공통 후보 {common['candidates']}개에 대한 같은 P 문항을 짝지었다.", "",
                  "| 공통 문항 | 둘 다 비교 가능 | C1만 가능 | C2만 가능 | 둘 다 비교 불가 | 결측 |",
                  "|---|---:|---:|---:|---:|---:|"])
    for family, label in (("all", "전체"), ("FIT", "P적합성"), ("REQ", "P요건")):
        values = common["pair_classifications"][family]
        cells = " | ".join(str(values.get(key, 0)) for key in ("both", "c1_only", "c2_only", "neither", "missing"))
        lines.append(f"| {label} | {cells} |")
    lines.extend([
        "", "### 절차서 5.1에 따른 합의 분류", "",
        "미확인이 들어간 비교 가능 문항도 두 판정이 다르면 갈림으로 분류했다. 두 판정이 같으면 겹치는 근거 유형과 약화근거를 확인해 강한 합의와 약한 합의로 분류했다.",
        "", "| 비교 | 문항 | 비교 가능 | 갈림 | 약한 합의 | 강한 합의 | 그중 강한 수용 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ])
    for field, label in (("c2_full_main", "C2 전체"), ("c1_same_paired_items", "C1 공통 문항"), ("c2_same_paired_items", "C2 공통 문항")):
        for family, vals in q2["procedure_5_1_agreement_including_unconfirmed"][field].items():
            family_label = family if family != "all" else "전체"
            strong_accept = vals.get("강한 합의 (수용)", 0)
            lines.append(f"| {label} | {family_label} | {q2[field][family]['comparable']} | {vals.get('비교 가능: 갈림', 0)} | {vals.get('약한 합의', 0)} | {vals.get('강한 합의', 0) + strong_accept} | {strong_accept} |")
    funnel, shake = q2["funnel"], q2["shake"]
    lines.extend([
        "", "## 강한 수용 합의와 근거 흔들기", "",
        (f"예정 {funnel['planned_items']}개 중 {funnel['with_both_answers']}개에서 두 답을 받았다. "
         f"{funnel['comparable']}개에서 근거를 비교할 수 있었고, 강한 합의 {funnel['strong_agreements']}개 중 "
         f"강한 수용 합의는 {funnel['strong_acceptance']}개였다. 흔들기 적격 {shake['eligible']}개 중 전체 변형 평가 "
         f"{shake['assessed']}개, 일부만 평가한 문항은 {shake['partially_assessed']}개였다. "
         f"모든 변형을 통과한 고유 문항은 {shake['fully_assessed_passed']}개였다."),
    ])
    if shake["too_small_for_rate"]:
        lines.append(f"강한 수용 합의 {funnel['strong_acceptance']}개가 사전 기준 30개에 미달해 사례와 건수를 보고한다.")
    if population := shake.get("population_counts"):
        lines.append(
            f"강한 수용 합의 {population['total_strong_acceptance']}개 중 통과 확인 {population['pass_confirmed']}개, "
            f"실패 확인 {population['failure_confirmed']}개, 상태 미확정 {population['undetermined']}개다."
        )
    if bounds := shake.get("possible_population_pass_rate"):
        lines.append(f"강한 수용 합의 전체에서 가능한 통과율 범위는 {pct(bounds[0])}~{pct(bounds[1])}다.")
    if conditional := shake.get("conditional_pass_rate"):
        window = conditional["company_bootstrap_95"]
        interval = f" 기업 단위 95% 구간 {pct(window[0])}~{pct(window[1])}." if window else ""
        lines.append(f"적용할 변형을 모두 평가한 문항에서는 {conditional['passed']}/{conditional['total']}개({pct(conditional['rate'])})가 통과했다.{interval}")
    if shake.get("variant_counts"):
        lines.extend(["", "| 변형 | 확인한 고유 문항 | 위반한 고유 문항 | A0 평가 | C2 평가 |", "|---|---:|---:|---:|---:|"])
        for row in shake["variant_counts"]:
            names = {"문턱_안쪽": "문턱 안쪽", "문턱_바깥쪽": "문턱 바깥쪽"}
            roles = row["valid_role_panels"]
            lines.append(f"| {names.get(row['variant'], row['variant'])} | {row['items_checked']} | {row['items_violated']} | {roles['A0']} | {roles['C2']} |")
    lines.extend(["", "## 판정 변화 방향과 사례", "",
        "| 대상 | 이름 조건 | 유지 | 수용 쪽 | 문제제기 쪽 | 판단 가능 → 유보 | 유보 → 판단 가능 | 유보 간 변경 |",
        "|---|---|---:|---:|---:|---:|---:|---:|"])
    direction_fields = ("unchanged", "toward_acceptance", "toward_challenge", "determinate_to_unconfirmed", "unconfirmed_to_determinate", "between_unconfirmed_verdicts")
    direction_groups = {"all": "전체", "primary_unidentified": "재식별 안 된 후보", "identified": "재식별된 후보"}
    for group, arms in q1["directions_exploratory"]["counts"].items():
        for arm, outcomes in arms.items():
            counts = " | ".join(str(outcomes.get(key, 0)) for key in direction_fields)
            lines.append(f"| {direction_groups[group]} | {'가짜' if arm == 'fake' else '실제'} | {counts} |")
    market_cap = q1["market_cap_subgroups"]
    lines.extend([
        "", "방향은 문제제기·조건부·수용 사이에서만 계산했다. 미확인과 해당없음으로 드나드는 변화는 따로 셌다.",
        f"본실험 원문 패킷 {market_cap['main_companies']}곳 중 {market_cap['companies_with_raw_market_cap_terms_in_a0']}곳에 시가총액 표기가 있었다. "
        + market_cap["subgroup_result"], "",
    ])
    for example in q1["directions_exploratory"]["examples"].values():
        reid = "문자열 기준 재식별됨" if example["identified"] else "문자열 기준 미식별"
        lines.append(f"- {example['issuer']}의 {example['candidate']} 판단({reid})은 기본 `{example['base_verdict']}`, 가짜 이름 `{example['fake_verdict']}`, 실명 `{example['real_verdict']}`이었다. 문항 `{example['item_id']}`.")
    contrast = q2["examples"].get("c1_to_c2_comparable")
    if contrast:
        lines.append(f"- {contrast['issuer']}의 {contrast['candidate']} 문항에서 C1은 `{contrast['c1']['판정']}`, C2는 `{contrast['c2']['판정']}`이었다. A0와의 원문 대조는 새 자료에서 `{contrast['new_classification']}`로 분류했다. 문항 `{contrast['item_id']}`.")
    lines.extend([
        "", "## 등록 조건의 응답 품질", "",
        "HTTP 429는 공급자가 거절한 전송 횟수다. JSON·문항 ID 양식 오류는 실제 모델이 반환한 첫 응답에서 계산했다. 재식별은 응답 단위로 검사했다.", "",
        "| 등록 범위 | 조건 | 예정 응답 | HTTP 429 | 첫 모델 응답 | 그중 양식 오류 응답 | 양식 오류 행/예정 행 | 최종 유효 응답 결측 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ])
    qa_labels = {"main_final_conditions": "본실험 최종", "main_initial_reidentification": "본실험 최초 재식별",
                 "extension_final_conditions": "확장 최종", "extension_initial_reidentification": "확장 최초 재식별"}
    for phase, data in result["response_quality"].items():
        if data is None:
            continue
        for condition, row in (("합계", data["total"]), *data["conditions"].items()):
            rows = f"{row['first_model_format_error_rows']}/{row['first_model_expected_rows']}" if row["first_model_expected_rows"] else "—"
            lines.append(f"| {qa_labels[phase]} | {condition} | {row['registered']} | {row['http_429']} | {row['first_model_responses']} | {row['first_model_format_error_responses']} | {rows} | {row['final_valid_response_missing']} |")
    lines.extend(["", "## 모델 사용량", ""])
    usage = result["usage"]
    total = usage["total"]
    lines.extend([
        (f"고유 응답 {total.get('identified_responses', 0):,}건에서 입력 {total.get('input_tokens', 0):,}토큰, "
         f"출력 {total.get('output_tokens', 0):,}토큰을 기록했다. 총 추정 비용은 ${total['estimated_usd_standard_rates']:.4f}다. "
         f"속도 제한으로 모델 응답 없이 거절된 요청은 {total.get('provider_rate_rejections', 0):,}건, "
         f"별도로 사용량을 확인할 수 없는 시도는 {total.get('unknown_usage_attempts', 0):,}건이다. "
         "재사용한 응답의 사용량은 최초 실행에 한 번만 포함했다."),
        "",
    ])
    append_usage_table(lines, "실행 목적별", usage["by_group"])
    append_usage_table(lines, "조건별", usage["by_condition"])
    lines.append(usage["pricing"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result-set", choices=("main", "main_masked"), default="main_masked")
    parser.add_argument("--baseline", choices=("first", "majority"), default="first")
    parser.add_argument("--extension-result-set", default="extension_masked")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    result = consolidate(args.dataset.resolve(), args.report.resolve(), args.result_set, args.baseline, args.extension_result_set)
    output = args.report / "checks/outcomes.json"
    table = args.report / "checks/outcomes_tables.md"
    output.write_bytes(json_bytes(result))
    table.write_text(tables(result), encoding="utf-8")
    print(f"{output}\n{table}")


if __name__ == "__main__":
    main()
