"""Verify corrected blind grades and link them to the original, unchanged ranking runs."""

import json
from collections import Counter

from jsonschema import validate

from scripts import a1_extra_analysis as analysis
from scripts import a1_extra_grade_repair as repair
from scripts import a1_extra_run as run
from scripts import a1_main_blind as blind
from scripts.current_validation import GRADE, verify


REPAIR = repair.REPAIR
ANALYSIS = run.WORK / "analysis"


def verify_transport(path, request, accepted):
    assert len(accepted["sessions"]) == 1
    if accepted.get("transport") != "project_api":
        return False
    folder = path / "project_api"
    request_path = folder / "request.json"
    response_path = folder / f'attempt-{accepted["attempt"]}' / "response.json"
    sent, received = run.read(request_path), run.read(response_path)
    assert accepted["wire_request_sha256"] == run.digest(request_path)
    assert accepted["wire_response_sha256"] == run.digest(response_path)
    assert json.loads(sent["input"]) == request["input"] and sent["instructions"] == request["instructions"]
    assert sent["model"] == request["model"] and sent["text"]["format"]["schema"] == request["schema"]
    assert not ({"previous_response_id", "conversation", "tools"} & set(sent)) and sent["store"] is False
    assert received["id"] == accepted["sessions"][0] and received["status"] == "completed"
    assert all(row["type"] in ("message", "reasoning") for row in received["output"])
    content = [c for row in received["output"] if row["type"] == "message" for c in row["content"]]
    assert len(content) == 1 and content[0]["type"] == "output_text"
    assert json.loads(content[0]["text"]) == accepted["answer"]
    return True


def verify_grading(row):
    receipt = row["receipt"]
    folder = REPAIR / "issuers" / receipt
    local = REPAIR / "blind" / receipt
    trace = run.read(folder / "correction.json")
    original = repair.ORIGINAL / "issuers" / receipt
    assert trace["original_grading_sha256"] == run.digest(original / "grading.json")
    assert trace["original_registry_sha256"] == run.digest(original / "items.json")
    assert trace["corrected_grading_sha256"] == run.digest(folder / "grading.json")
    neutral, registry = (run.read(folder / name) for name in ("grading.json", "items.json"))
    prior_registry = run.read(original / "items.json")
    additions = {(r["item_id"], r["physical_page"]) for r in trace["per_item_sources"]}
    assert len(registry) == len(prior_registry)
    allowed = {}
    for before, after in zip(prior_registry, registry):
        assert {k:v for k,v in before.items() if k != "pages"} == {k:v for k,v in after.items() if k != "pages"}
        assert set(before["pages"]) <= set(after["pages"])
        assert set(after["pages"]) - set(before["pages"]) == {p for i, p in additions if i == after["id"]}
        allowed[after["id"]] = set(after["pages"])
    votes = {}
    sessions = []
    via_api = []
    for name in ("first", "second", "reconcile"):
        path = local / name
        if name == "reconcile" and not (path / "accepted.json").exists():
            continue
        request, record = (run.read(path / f"{file}.json") for file in ("request", "accepted"))
        if name == "reconcile":
            keys = {i for i in allowed if votes["first"][i]["grade"] != votes["second"][i]["grade"]}
        else:
            keys = set(allowed)
        expected = blind.grade_packet(neutral, registry, keys)
        assert request["input"] == expected and request["model"] == blind.MODEL
        assert record["request_sha256"] == run.digest(path / "request.json")
        assert record["valid"] and (not record["tool_events"] or record.get("recovery"))
        if verify_transport(path, request, record):
            via_api.append(name)
        validate(record["answer"], GRADE)
        verify(record["answer"], keys, expected["pages"])
        for item in record["answer"]["items"]:
            assert item["physical_page"] in allowed[item["item_id"]] and item["reason"].strip()
        votes[name] = {item["item_id"]: item for item in record["answer"]["items"]}
        sessions.extend(record["sessions"])
    sealed = run.read(local / "sealed.json")
    proposal = run.read(local / "proposal.json")
    needs_audit = {i:v for i,v in proposal["items"].items() if v["requires_source_audit"]}
    audit_sessions = []
    audits = {}
    if needs_audit:
        request, response = (run.read(local / "source_review" / f"{file}.json")
                             for file in ("request", "accepted"))
        assert request["input"] == {**blind.grade_packet(neutral, registry, needs_audit),
                                    "proposed":needs_audit}
        assert response["valid"] and (not response["tool_events"] or response.get("recovery"))
        assert response["request_sha256"] == run.digest(local / "source_review" / "request.json")
        if verify_transport(local / "source_review", request, response):
            via_api.append("source_review")
        audits = {row["item_id"]: {"supported": row["supported"], "basis": row["basis"]}
                  for row in response["answer"]["items"]}
        assert set(audits) == set(needs_audit)
        audit_sessions = response["sessions"]
    assert len(set(sessions + audit_sessions)) == len(sessions + audit_sessions)
    assert set(sealed["grades"]) == set(allowed)
    for item_id, chosen in sealed["grades"].items():
        row = sealed["reference"]["items"][item_id]
        reports = [values[item_id] for values in votes.values() if item_id in values]
        assert row["votes"] == reports and row.get("source_audit") == audits.get(item_id)
        label, count = Counter(r["grade"] for r in reports).most_common(1)[0]
        adopted = label if count >= 2 and row.get("source_audit", {}).get("supported", True) else "판정 유보"
        assert adopted == chosen
    return {
        "issuer": trace["issuer"], "receipt": receipt, "sealed_sha256": run.digest(local / "sealed.json"),
        "new_item_pages": trace["per_item_sources"], "n": len(allowed), "audited_items": len(needs_audit),
        "separate_sessions": len(sessions + audit_sessions), "session_ids": sessions + audit_sessions,
        "project_api_stages": via_api,
        "grades": sealed["grades"],
    }


def verify_operational_again(records, grades, base, snapshot):
    by_receipt = {row["receipt"]: row for row in snapshot}
    for row in records:
        receipt = row["receipt"]
        for arm, use in (("A1-N","ai"), ("A1-S","ai"), ("L3","rule")):
            if arm not in row["arms"]:
                continue
            rank_dir = base / "ranking" / receipt / ("A1-N" if arm == "L3" else arm)
            value = run.read(rank_dir / "ranking.json")[use]
            revised = row["arms"][arm]
            for original_key, revised_key, found in (("fixed_k","fixed","found_fixed"),
                                                    ("operational","operating","found_actual")):
                reference = set(value[original_key])
                assert reference == set(revised[revised_key]) == set(by_receipt[receipt]["arms"][arm][revised_key])
                if receipt in grades:
                    assert set(revised[found]) == {item for item in reference if grades[receipt][item] == "중대 쟁점"}


def main():
    baseline_path = ANALYSIS / "summary.json"
    previous = run.read(baseline_path)
    frozen = run.read(REPAIR / "protocol.json")
    assert frozen["original_analysis_sha256"] == run.digest(baseline_path)
    roster = run.read(run.ROSTER)["records"]
    repaired = [verify_grading(row) for row in roster if row["receipt"] in repair.PAGE_ADDITIONS]
    prior_sessions = {session for file in (run.EXP / "blind").glob("*/*/attempt-*/closed.json")
                      for session in run.read(file).get("sessions", [])}
    new_sessions = [session for row in repaired for session in row["session_ids"]]
    assert len(set(new_sessions)) == len(new_sessions) and not (prior_sessions & set(new_sessions))
    grades = {row["receipt"]: row["grades"] for row in repaired}
    main, alternate = {}, {}
    cases = {row["receipt"]: row for row in roster}
    # Combine post-hoc grades with the immutable ranks. The original release stays intact.
    for target, reference, base in (
        (main, previous, run.EXP), (alternate, previous["exploratory"], run.EXP / "exploratory")
    ):
        records = [analysis.company(cases[r["receipt"]], base,
                                   grading_base=REPAIR if r["receipt"] in grades else run.EXP)
                   for r in reference["records"]]
        verify_operational_again(records, grades, base, reference["records"])
        target.update({
            "records": records,
            "stages": dict(Counter(key for row in records for key, done in row["stages"].items() if done)),
            "comparison": analysis.compare_groups(records),
            "all_rank_pairs": analysis.summarize(records, "A1-S", "A1-N"),
            "empty_rank_pairs": analysis.summarize(
                [record for record in records if record.get("signal_count") == 0], "A1-S", "A1-N"),
            "no_signal_vs_rule": analysis.summarize(records, "A1-N", "L3"),
        })
    counts = Counter()
    for record in main["records"]:
        counts.update(record["grades"])
    assert sum(counts.values()) == sum(row["items"] for row in main["records"])
    assert main["stages"]["sealed"] == len(roster)
    for row in repaired:
        by_id = {r["id"]: r["question"] for r in
                 run.read(REPAIR / "issuers" / row["receipt"] / "items.json")}
        row["item_questions"] = by_id
    run.lock(REPAIR / "results.json", {
        "status": "completed_posthoc_grading",
        "original_analysis_sha256": run.digest(baseline_path),
        "protocol_sha256": run.digest(REPAIR / "protocol.json"),
        "grade_totals": dict(counts), "repaired_cases": repaired,
        "canonical": main, "exploratory": alternate,
        "three_checks": {
            "W12": "원 PDF 해시 및 인용·문항별 허용 쪽 추가·원래 등록 문항과 일치",
            "W13": "새 독립 세션, 순위 및 역할 응답 격리, 문항별 인용과 다수 판정 검증",
            "W14": "처음 확정한 순위·이관의 일치 및 새 중대와의 교집합을 별도로 계산",
        },
    })
    print("Corrected independent grades:", dict(counts), flush=True)
    print("Corrected rank and handoff pairs:", main["all_rank_pairs"], flush=True)


if __name__ == "__main__":
    main()
