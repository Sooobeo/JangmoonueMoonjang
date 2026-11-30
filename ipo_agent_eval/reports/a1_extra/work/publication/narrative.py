"""Build the Korean publication sources from the completed W12–W14 ledgers."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import quote


HERE = Path(__file__).resolve().parent
REPORT = HERE.parents[1]
WORK = REPORT / "work"
SUMMARY = WORK / "analysis/summary.json"
ROSTER = WORK / "enrollment/roster.json"
LABELS = {"calibration": "준비 점검", "confirmation": "확인 표본"}
COMPARISONS = {
    "primary_valid_violation": "사람 승인 유효 위반",
    "reviewed_by_ai_violation": "AI 사전 검토 탐색 위반",
    "actual_signal": "신호 전송",
    "empty_input_repeat": "빈 입력 반복",
    "L3_extension_Agrade": "무신호 A1과 규칙",
}
STAGES = {
    "basis": "원문 문항 초안", "items": "원본 문항표", "c_packet": "C 가림 패킷",
    "complete_inputs": "역할 입력 동결", "A0": "A0 응답", "C": "C 응답",
    "linked": "A0·C 연결", "sealed": "독립 기준표 동결",
    "trials_disposition": "근거 시험 적용 여부", "A1-N": "A1-N 순위", "A1-S": "A1-S 순위",
}
BASELINE = "../a1_triz_reset/natural/결과.json"
ORIGINAL = "../a1_main/v1/analysis/results.json"
PLAN = "../../../update%20plan/추가_데이터셋_A1_재진행_계획.md"
DIAGNOSTIC = "work/experiment/diagnostics/subject_identity/results.json"
GRADE_CORRECTION = "work/analysis/grading_correction/results.json"
GRADE_PROTOCOL = "work/analysis/grading_correction/protocol.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def count(value, unit=""):
    return "미산출" if value is None else f"{value:,}{unit}"


def recovery_pair(first, second, denominator):
    if denominator is None:
        return "미산출"
    if denominator == 0:
        return "분모 0"
    return f"{first}/{denominator} · {second}/{denominator}"


def signed(value):
    return "미산출" if value is None else f"{value:+.3f}"


def interval(values):
    return f"{signed(values[0])} ~ {signed(values[1])}" if values else "미산출"


def result_ids(ids):
    if ids is None:
        return "미기록"
    return ", ".join(value.rsplit("-", 1)[-1] for value in ids) if ids else "없음"


def md_link(label, path):
    return f"[{label}]({quote(path, safe='/:?&=#%.-_~')})"


def table(columns, rows):
    def escaped(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    return "\n".join(
        ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
        + ["| " + " | ".join(escaped(value) for value in row) + " |" for row in rows]
    )


def status(record):
    stages = record.get("stages", {})
    if stages.get("A1-N") and stages.get("A1-S"):
        return "두 A1 순위"
    if stages.get("A1-N") or stages.get("A1-S"):
        return "한쪽 A1 순위"
    if stages.get("linked"):
        return "두 역할 응답 연결"
    clues = [STAGES[k] for k in ("A0", "C", "sealed") if stages.get(k)]
    if clues:
        return "·".join(clues)
    return next((STAGES[key] for key in ("complete_inputs", "c_packet", "items", "basis")
                 if stages.get(key)), "실행 결과 미기록")


def current_stages(records):
    return Counter(name for record in records for name, done in record.get("stages", {}).items() if done)


def comparison_rows(summary, exploratory=False):
    source = summary["exploratory"]["comparison"] if exploratory else summary["comparison"]
    for ckey, group in source.items():
        for key, data in group.items():
            arms = data["arms"]
            left, right = data["comparison"].split(" vs ")
            yield (
                LABELS[ckey], COMPARISONS.get(key, key), data["enrolled_in_group"],
                f'{data.get("executed_pairs", data["matched"])} / {data["matched"]} / {data["rank_valid"]}',
                signed(data["rank_difference"]),
                recovery_pair(arms[left]["found_actual"], arms[right]["found_actual"], data["material"]),
                recovery_pair(arms[left]["found_fixed"], arms[right]["found_fixed"], data["material"]),
            )


def main_result(summary):
    group = summary["comparison"]["confirmation"]["primary_valid_violation"]
    if group["superiority"] is True:
        decision = "사전 기준을 충족해 확인 표본에서 신호 조건의 순위 우위를 관측했다."
    elif group["superiority"] is False:
        decision = "확인 표본에서 사전 정의한 순위 우위 기준을 충족할 증거가 없었다."
    else:
        decision = "신호가 중대 쟁점 발견을 개선하는지는 판정 불가다."
    difference = group["rank_difference"]
    ci = group["descriptive_95ci"]
    if difference is None:
        estimate = "순위 차이와 95% 구간은 계산할 수 없었다."
    elif ci:
        estimate = f"순위 차이는 {signed(difference)}, 기술적 95% 구간은 {interval(ci)}였다."
    else:
        estimate = f"순위 차이는 {signed(difference)}였고 95% 구간은 계산할 수 없었다."
    return (
        f'{decision} 사람 사전 승인과 유효 위반 조건을 충족하는 확인 표본 '
        f'{group["enrolled_in_group"]}곳에서 완성 짝 {group["matched"]}곳, '
        f'순위 유효 {group["rank_valid"]}곳을 확인했다. {estimate} '
        '사전 기준은 순위 유효 15곳 이상과 '
        '구간 하한이 0을 넘는 경우다.'
    )


def observed_operations(summary, exploratory=False):
    source = summary["exploratory"]["comparison"] if exploratory else summary["comparison"]
    rows = []
    for key, group in source.items():
        for name in ("primary_valid_violation", "actual_signal", "L3_extension_Agrade"):
            data = group.get(name)
            if not data or not data["matched"]:
                continue
            rows.append((LABELS[key], COMPARISONS[name], data["matched"], count(data.get("material"), "건"),
                         count(data.get("observed_extra_misses"), "건"),
                         count(data.get("observed_new_recoveries"), "건")))
    return rows


def trial_table(summary):
    rows = []
    for track, records in (("동결 설계", summary["records"]), ("별도 탐색", summary["exploratory"]["records"])):
        for key, label in LABELS.items():
            subset = [record for record in records if record["cohort"] == key]
            if not subset:
                continue
            linked = [record for record in subset if record["stages"].get("linked")]
            proceeded = [record for record in subset if record["stages"].get("trials_disposition")]
            rows.append((
                track, label, len(linked), sum(record.get("comparable", 0) for record in linked),
                sum(record.get("joint_accepts", 0) for record in linked),
                sum(record.get("strong_candidates", 0) for record in linked),
                sum(record.get("edited_items", 0) for record in proceeded),
            ))
    return table(("경로", "표본", "연결 기업", "비교 가능", "양쪽 수용", "근거 일치 후보", "변형 적격"), rows)


def year_table(summary, roster):
    enrolled = {record["receipt"]: record for record in roster["records"]}
    rows = []
    for year in sorted({record["date"][:4] for record in enrolled.values()}):
        cases = [case for case in summary["records"] if enrolled[case["receipt"]]["date"].startswith(year)]
        rows.append((
            year, len(cases), sum(bool(case["stages"].get("linked")) for case in cases),
            sum(bool(case["stages"].get("sealed")) for case in cases),
            sum(bool(case["stages"].get("A1-S") and case.get("signal_count", 0)) for case in cases),
            sum(all(case["arms"].get(name, {}).get("rank_score") is not None
                    for name in ("A1-N", "A1-S")) for case in cases),
        ))
    return table(("접수 연도", "등록", "정식 A0·C 연결", "기준표 확정", "신호 전송", "순위 유효"), rows)


def signal_flow(summary):
    records = summary["records"]
    linked_agreements = sum(row.get("strong_candidates", 0) for row in records)
    sent = [row for row in records if row["stages"].get("A1-S") and row.get("signal_count", 0)]
    return linked_agreements, len(sent), sum(row["signal_count"] for row in sent)


def peer_coverage(summary):
    included = []
    for record in summary["records"]:
        if not record["stages"].get("c_packet"):
            continue
        status_path = WORK / "experiment/issuers" / record["receipt"] / "c_status.json"
        source = record.get("peer_sources")
        if source is None and status_path.is_file():
            source = load(status_path)
        if source and "original_j2" in source and "original_with_business" in source:
            included.append(source)
    return (len(included), sum(row["original_j2"] for row in included),
            sum(row["original_with_business"] for row in included))


def funnel_note(summary):
    flow = summary.get("agreement_funnel")
    if not flow:
        return ""
    rows = flow["exclusive_results"].items()
    stages = table(("A0·C 연결 이후의 문항 결과", "문항"), rows)
    details = []
    for name, row in flow.get("examples", {}).items():
        display = (
            f'{name} 사례인 {row["question"]}의 문항 {row["id"].rsplit("-", 1)[-1]}에서 '
            f'A0는 {row["a0_state"]}, C는 {row["c_state"]}으로 응답했다.'
        )
        details.append("- " + display)
    details_text = "\n".join(details)
    return f"""동결 설계에서 두 역할이 연결한 {flow["linked_questions"]}문항을 응답에 따라 나눴다.

{stages}

{details_text}

C가 원래 볼 수 없는 정보와 허용된 인용에서 확인이 안 된 항목은 합의 시험 대상에서 빠진다. 자동 후보를 많이 확보해도 이 단계에서 실제 시험 분모가 줄어든다. [문항별 연결과 근거 예시](work/analysis/summary.json)
"""


def grades_caption(summary):
    records = [row for row in summary["records"] if row["stages"].get("sealed") and "grades" in row]
    grades = Counter()
    for row in records:
        grades.update(row["grades"])
    return (
        f'독립 기준표가 동결된 {len(records)}곳의 {sum(grades.values())}문항은 수용 가능 '
        f'{grades["수용 가능"]}건, 비중대 {grades["비중대 쟁점"]}건, 판정 유보 '
        f'{grades["판정 유보"]}건, 중대 {grades["중대 쟁점"]}건이었다. '
        '채점이 완료되지 않은 문항에는 등급을 부여하지 않았다.'
    )


def signal_decision_example(summary):
    for row in summary["records"]:
        if row["receipt"] != "20261016000412" or not row.get("signal_count"):
            continue
        arms = row["arms"]
        if not all(name in arms for name in ("A1-N", "A1-S")):
            return ""
        before = result_ids(arms["A1-N"].get("operating"))
        after = result_ids(arms["A1-S"].get("operating"))
        if (before, after) != ("11", "01"):
            return ""
        return (
            "씨앤엠의 무신호 조건에서는 이랜시스의 사업 비교 적합성 11번, "
            "신호 조건에서는 발행사 적용 이익 기간 01번이 순위 1위에 올라 실제 이관됐다. "
            "신호를 붙인 SNT모티브 08번은 어느 조건에서도 이관되지 않았다."
        )
    return ""


def allocation_changes(summary):
    paired = [row for row in summary["records"] if all(name in row["arms"] for name in ("A1-N", "A1-S"))]
    empty = [row for row in paired if row.get("signal_count") == 0]
    changed = [
        row for row in paired if row["arms"]["A1-N"].get("operating") != row["arms"]["A1-S"].get("operating")
    ]
    empty_changed = sum(row.get("signal_count") == 0 for row in changed)
    return (
        f"동결 설계에서 두 순위가 있는 {len(paired)}곳 중 실제 이관이 바뀐 곳은 {len(changed)}곳이다. "
        f"빈 신호를 반복한 {len(empty)}곳에서 {empty_changed}곳이 바뀌었고, 신호를 넣은 기업에서는 "
        f"{len(changed) - empty_changed}곳이 바뀌었다."
    )


def cost_table(summary):
    entries = []
    for label, data in (("동결 설계", summary), ("별도 탐색", summary["exploratory"])):
        for stage in data.get("usage", []):
            price = stage.get("standard_usd")
            entries.append((label, stage["stage"], f'{stage["with_usage"]}/{stage["attempts"]}',
                            count(stage.get("tokens_in")), count(stage.get("tokens_out")),
                            f"{price:.6f}" if price is not None else "전체 비용 미산출"))
    return table(("경로", "단계", "사용량 기록/시도", "입력 토큰", "출력 토큰", "표준단가 달러"), entries) if entries else "사용량 원장이 비어 있다."


def editor_usage():
    requests = []
    for path in sorted((WORK / "experiment/issuers").glob("*/basis_editor_*.json")):
        payload = load(path)
        if payload.get("usage"):
            requests.append(payload["usage"])
    return (len(requests), sum(row.get("input_tokens", 0) for row in requests),
            sum(row.get("output_tokens", 0) for row in requests))


def corrected_grades(correction):
    totals = correction["grade_totals"]
    recovered = correction["repaired_cases"]
    linked = correction["canonical"]["all_rank_pairs"]["matched"]
    return (
        f'최초 분석에서 결측된 {len(recovered)}곳 {sum(case["n"] for case in recovered)}문항의 허용 쪽을 '
        f'바로잡아 독립 재채점을 완료했다. 기존 기준표와 합치면 {correction["canonical"]["stages"]["sealed"]}곳 '
        f'{sum(totals.values())}문항을 채점했다. 수용 가능 {totals.get("수용 가능", 0)}건, '
        f'비중대 {totals.get("비중대 쟁점", 0)}건, 판정 유보 {totals.get("판정 유보", 0)}건, '
        f'중대 {totals.get("중대 쟁점", 0)}건이다. 두 A1 실행과 채점이 모두 있는 기업은 {linked}곳이다. '
        + md_link("재채점과 재계산 원장", GRADE_CORRECTION)
    )


def corrected_signal(correction):
    case = next(row for row in correction["repaired_cases"] if row["receipt"] == "20261016000412")
    grades = case["grades"]
    comparison = correction["canonical"]["comparison"]["confirmation"]["actual_signal"]
    material = comparison["material"]
    won, baseline = (comparison["arms"][arm]["found_actual"] for arm in ("A1-S", "A1-N"))
    if material:
        recovery = f'씨앤엠의 확정 중대 {material}건 중 무신호 조건에서 {baseline}건, 신호 조건에서 {won}건을 이관했다.'
    else:
        recovery = '씨앤엠에서 확정된 중대 쟁점이 0건이어서 중대 회수율의 분모가 없다.'
    return (
        f'보완 기준표에서 씨앤엠의 이랜시스 비교 적합성 11번은 {grades[case["receipt"] + "-11"]}, '
        f'이익 적용 기간 01번은 {grades[case["receipt"] + "-01"]}, '
        f'근거 시험을 한 SNT모티브 08번은 {grades[case["receipt"] + "-08"]}이었다. '
        f'{recovery} 신호를 받은 기업은 한 곳이며, 사람의 사전 승인까지 충족한 시험은 0곳이다. '
        + md_link("씨앤엠 독립 채점표", "work/analysis/grading_correction/blind/20261016000412/sealed.json")
    )


def corrected_comparisons(correction):
    path = correction["canonical"]
    groups = (
        ("신호를 보낸 기업", path["comparison"]["confirmation"]["actual_signal"]),
        ("신호 없이 반복한 기업", path["empty_rank_pairs"]),
        ("무신호 A1과 규칙", path["no_signal_vs_rule"]),
    )
    rows = []
    for label, data in groups:
        test, reference = data["comparison"].split(" vs ")
        actual = recovery_pair(data["arms"][test]["found_actual"],
                               data["arms"][reference]["found_actual"], data["material"])
        fixed = recovery_pair(data["arms"][test]["found_fixed"],
                              data["arms"][reference]["found_fixed"], data["material"])
        rows.append((label, data["matched"], data["rank_valid"], signed(data["rank_difference"]), actual, fixed))
    return table(("보완 비교", "채점 짝", "순위 유효", "순위 차이", "실제 중대 회수", "1위 중대 회수"), rows)


def corrected_major_note(correction):
    record = next(row for row in correction["canonical"]["records"] if row["receipt"] == "20250314001121")
    item = "20250314001121-12"
    if (record["major_item_ids"] != [item] or record["signal_count"] != 0
            or item not in record["arms"]["A1-N"]["found_actual"]
            or item not in record["arms"]["A1-S"]["found_actual"]
            or item in record["arms"]["L3"]["found_actual"]):
        raise ValueError("The recovered major example must match the corrected grade and actual handoff")
    evidence = "work/analysis/grading_correction/blind/20250314001121/sealed.json"
    return (
        "재채점에서 확인된 중대 1건은 디엔솔루션즈가 엘에스일렉트릭을 비교기업으로 쓴 판단이다. "
        "공시 기준으로 이 회사 매출의 73.9%는 전력, 12.7%는 자동화였으며 전체 회사의 PER을 같은 비중으로 "
        "반영할 근거가 쟁점이었다. 나머지 세 비교기업으로 같은 산식을 적용하면 평균 PER과 주당 평가가액은 약 7.9% 낮아진다. "
        "시험 신호 없이 두 번 실행한 A1은 모두 이 문항을 사람 검토에 배정했다. 단순 규칙은 이 문항을 배정하지 않았다. "
        "순위를 비교할 수 있는 기업은 이 한 곳이다. " + md_link("독립 채점표와 원문 감사", evidence)
    )


def summary_report(summary, roster, probes, amendments, issues, correction):
    n = len(roster["records"])
    completed = summary["stages"]
    agreements, signal_issuers, signal_items = signal_flow(summary)
    peer_packs, original_peers, covered_peers = peer_coverage(summary)
    comparison = table(
        ("표본", "비교 조건", "기업", "실행·채점·순위 유효", "순위 차이", "실제 회수", "순위 1위 회수"),
        comparison_rows(summary),
    )
    exploratory = table(
        ("표본", "비교 조건", "기업", "실행·채점·순위 유효", "순위 차이", "실제 회수", "순위 1위 회수"),
        (row for row in comparison_rows(summary, exploratory=True) if row[2]),
    )
    observed = [
        (label, *row) for label, external in (("동결 설계", False), ("별도 탐색", True))
        for row in observed_operations(summary, exploratory=external)
    ]
    operational = table(("경로", "표본", "비교", "완료 짝", "중대 분모", "추가 누락", "추가 회수"), observed)
    return f"""# 추가 IPO 표본의 공모가 검토 실험

## 연구 질문과 결론

발행사의 공모가 산정 근거를 두 AI가 같은 이유로 수용했을 때, 그 근거를 바꿔 확인한 결과를 A1에 제공하면 한 기업당 추가 검토 한 자리에서 중요한 원본 쟁점을 더 잘 찾는지 조사했다.

{main_result(summary)}

동결 설계에서는 두 검토자가 같은 근거로 수용한 후보 {agreements}문항이 나왔다. 독립 AI 사전 검토를 거쳐 A1에 실제 전송한 탐색 신호는 {signal_issuers}곳의 {signal_items}문항이었다. 근거 합의와 신호로 쓸 수 있는 시험 결과를 각각 셌다.

{signal_decision_example(summary)}

{corrected_signal(correction)}

{corrected_grades(correction)}

원본 {n}곳을 보관했고 최초 분석에서 원본 문항표 {completed.get("items", 0)}곳, C 가림 패킷 {completed.get("c_packet", 0)}곳, 두 역할 연결 {completed.get("linked", 0)}곳을 확보했다. 아래의 동결 설계 표는 보완 재채점 전 기준표를 사용한다. [새 표본 원장](work/enrollment/roster.json) · [최초 분석 집계](work/analysis/summary.json)

## 원문 쪽 누락을 고친 후속 분석

{grades_caption(summary)}

최초 채점용 문항의 허용 쪽에서 사업 비교나 이익 기간을 설명하는 원문 일부가 빠졌다. 포함할 쪽을 원본 PDF에서 검증하고, A1의 응답과 이관 결과를 가린 새 독립 채점으로 결측을 보완했다. 이미 고정된 A1 순위와 이관을 새 등급에 연결했다. 이 표는 사후 보완 결과다. 회수 비교는 신호 A1과 무신호 A1 순이며, 마지막 행은 무신호 A1과 규칙 순이다. [보완 채점 규칙]({GRADE_PROTOCOL})

{corrected_comparisons(correction)}

{corrected_major_note(correction)}

## 기존 결과와 이번 표본

| 기존 실험 | 결과 |
| --- | --- |
| 기존 37곳 본평가 | 두 순위와 기준표는 27곳에서 완료됐다. 순위 유효 6곳에서 무신호 A1과 규칙의 기업 가중 차이는 −0.027이고 95% 구간은 −0.159~+0.105였다. 실제 이관의 확정 중대 8건 가운데 A1만 회수한 2건, 규칙만 회수한 1건이다. |
| 기존 TRIZ 신규 11월 4곳 | 실제 신호를 준 2곳에서 두 A1 모두 실제 이관으로 중대를 0/2건 회수했다. 두 빈 입력 반복은 별도로 기록했다. |
| 이번 추가 자료 | 2025년과 2026년 10월까지의 과거 신고서에서 준비 점검 {roster["cohort_counts"]["calibration"]}곳과 확인 표본 {roster["cohort_counts"]["confirmation"]}곳을 동결했다. 실제 평가에 사용한 과거 실적 PER와 A등급을 확인했다. |

동일 법인의 여러 시도와 과거 발행사·비교기업 노출을 검토했다. 확인 기간은 2026년 9~10월로 먼저 고정했다. 이 기간의 적격 {roster["cohort_counts"]["confirmation"]}곳은 전부 완료해도 기존 우위 판정 기준인 순위 유효 15곳에 미달한다. 확인 표본에서 얻은 수치는 정해 둔 기간의 기술적 후속 결과로 해석한다. 이번 결과를 기존 37곳이나 11월 모집의 완료 분모와 합산하지 않았다. {md_link("기존 본평가", ORIGINAL)} · {md_link("기존 TRIZ 11월 원장", BASELINE)} · [모집 기준](work/enrollment/selection_protocol.json) · [모집·원문 검산](work/enrollment/모집_및_검산.md)

## 무엇을 비교했나

1. 최초 신고서 원문의 공통 일곱 질문, 적용 손익 조정, 실제 PER 산정 비교기업을 등록했다. B는 원본 수치와 산식을 대조한다. A0는 원본을, C는 채택 여부와 신원을 가린 사전 자료를 독립적으로 읽는다.
2. 같은 근거로 수용한 문항에서 원본 답변 재현, 내용이 같은 서식 대조, 핵심 근거를 바꾼 응답을 확인한다. 수치 문턱은 가능한 경우 기준 안쪽 대조를 둔다. 원본 재현 실패, 서식 실패, 기대 반응 위반은 별도로 남긴다.
3. A1-N과 A1-S는 동일 공통 필수, 추가 한 자리와 원문 최대 네 쪽을 사용한다. A1-S에만 근거 확인 결과를 보냈다. 신호가 없고 두 패킷이 같았던 실행은 반복 변동을 본다. 순위 첫 자리와 실제 검토로 보낸 문항을 구분했다.

기존 독립 대행 채점은 최초 PDF의 질문과 허용 쪽으로 중대 여부를 판단한다. 시험 사본과 사후 정정은 채점 근거에서 제외했다. [실행 규칙](work/experiment/protocol.json) · [사전 점검](work/experiment/실행기_사전점검.md) · [W12~W14 독립 대조](work/analysis/stage_reviews.json)

## 동결 설계와 탐색 실행

앞서 본 역할 답변의 비교 가능과 양쪽 수용, 같은 근거를 상세히 점검할 후보, 실제 변형의 적격 여부를 문항 단위로 센다. 채점이나 이관이 실패해도 이미 관측한 해당 단계의 수치는 남겨 둔다.

{trial_table(summary)}

정식 C 패킷 중 근거 범위를 확인한 {peer_packs}곳의 최종 PER 비교기업 항목 {original_peers}건 중 {covered_peers}건에서 가림에 넣을 수 있는 당시 사업 근거를 확인했다. 디엔솔루션즈는 최종 네 기업 중 LS일렉트릭 한 곳의 근거만 확인됐다. 패킷의 존재와 원래 비교기업 전부의 검토 가능 여부를 구분했다. [C 자료 감사](work/experiment/c_input_audit.json)

회수 열은 A1-S / A1-N 순서다. ‘무신호 A1과 규칙’만 A1-N / L3 순서다. 실행 짝은 두 순위가 있는 기업, 채점 짝은 두 순위와 원본 기준표가 있는 기업, 순위 유효 짝은 채점 짝에서 중대와 비중대를 비교할 수 있는 기업이다. 회수 분모는 채점 짝의 원본 기준표에서 센다. ‘미산출’은 필요한 결과가 없고 ‘분모 0’은 기준표에서 실제로 확인한 중대가 없었다는 뜻이다.

{comparison}

정식 C의 당시 후보 순서를 증명하지 못한 경우에는 동일 업종과 신고 전 자체 공시를 확인한 자료로 탐색 입력을 구성했다. 별도 탐색 경로에서 집계한 기업은 {len(summary["exploratory"]["records"])}곳이다. 정식 처리를 먼저 확보한 크리에이츠·엠에스바이오·동원파츠·씨앤엠은 정해 둔 기준에 따라 이 별도 경로에서 반복하지 않았다. 두 AI의 기대 방향 사전 점검은 사람의 사전 승인과 구분했다. 아래 분모를 정식 우위 판정에 합치지 않았다. [탐색 규칙](work/experiment/exploratory/protocol.json)

{exploratory if summary["exploratory"]["records"] else "탐색 응답과 비교가 집계된 기업이 없다."}

## 실제 이관의 중대 누락과 회수

추가 누락은 비교 기준이 보냈으나 실험 조건이 놓친 원본 중대이며, 추가 회수는 반대 방향이다. 완료 짝에서 관측한 차이의 범위를 표시했다.

{allocation_changes(summary)}

{operational if observed else "실제 이관의 추가 누락·회수를 계산할 완료 짝이 없다."}

중대 분모가 0인 비교의 누락 0건으로 운영 기준 충족을 판정할 수 없다.

## 이 결과를 해석할 때

과거 신고서가 모델의 사전 학습이나 다른 경로로 알려졌는지 접수 건별로 확인할 수 없었다. 아래는 최초 접수 연도로 나눈 동결 설계의 기업 수다.

{year_table(summary, roster)}

자동 탐색 문항 {probes["total"]}개를 원문과 대조했다. 물리 쪽이 확인된 {probes["physical_locator_available"]}개에는 실제 선정 조건과 본문 참고 수치가 함께 있어, 이를 모형의 강한 합의나 시험 성공 건수로 세지 않았다. 기존 37곳의 사후 보조 분석에서는 {amendments["matched_receipts"]}곳의 접수번호를 연결했고, 마지막 정정 공시를 대조한 {issues["issuer_count"]}곳에서 기존 중대 {issues["issue_denominator"]}건 중 확인한 {issues["issues_with_focal_choice_retained"]}건의 핵심 적용 판단이 유지됐다. 그 판단의 타당성이나 정정 경위까지 이 비교로 판정할 수 없다. [문턱·방향 후보 감사](work/analysis/probe_source_audit.json) · [마지막 정정 판단 대조](work/analysis/amendment_issue_comparison.json)

실제 사람의 검토 시간, 사람 평가자 간 일치도, 자동 보류의 누락은 이번 결과에서 계측되지 않았다. 새 기간·모형에 일반화하려면 유효한 짝과 사람 승인 시험의 분모를 늘려야 한다.
"""


def case_row(record, enrolled, exploratory):
    stages = record.get("stages", {})
    return (
        enrolled["issuer"],
        f'{enrolled["date"]} · {enrolled["eligibility"]["page"]}쪽',
        count(record.get("items") if stages.get("items") else None),
        status(record),
        (result_ids(record["major_item_ids"]) if "major_item_ids" in record else "미확정") +
        " · " + " → ".join(
            result_ids(record.get("arms", {}).get(name, {}).get("operating"))
            for name in ("A1-N", "A1-S")
        ),
        status(exploratory) if exploratory else "집계 없음",
    )


def case_comparisons(records, title):
    rows = []
    for record in records:
        arms = record.get("arms", {})
        if not arms:
            continue
        scores = [arms.get(a, {}).get("rank_score") for a in ("A1-N", "A1-S")]
        rows.append((record["issuer"], count(record.get("signal_count")),
                     result_ids(record["major_item_ids"]) if "major_item_ids" in record else "미확정",
                     " → ".join(result_ids(arms.get(a, {}).get("fixed")) for a in ("A1-N", "A1-S")),
                     " → ".join(result_ids(arms.get(a, {}).get("operating")) for a in ("L3", "A1-N", "A1-S")),
                     " / ".join(map(signed, scores)) if any(value is not None for value in scores) else "미산출"))
    return "## " + title + "\n\n" + (
        table(("기업", "송신 신호", "중대 번호", "순위 1위 N→S", "실제 이관 L3→N→S",
               "일치도 N·S"), rows) if rows else "집계된 순위가 없다."
    )


def observed_signal_cases(summary):
    notes = []
    for data, folder in ((summary, "experiment"), (summary["exploratory"], "experiment/exploratory")):
        for record in data["records"]:
            if not record.get("signal_count"):
                continue
            receipt = record["receipt"]
            rel = f"work/{folder}/triz/{receipt}/signals.json"
            stamp = REPORT / rel
            if not stamp.is_file():
                continue
            arms = record["arms"]
            first = " → ".join(result_ids(arms.get(name, {}).get("fixed")) for name in ("A1-N", "A1-S"))
            sent = " → ".join(result_ids(arms.get(name, {}).get("operating")) for name in ("A1-N", "A1-S"))
            for signal in load(stamp)["signals"]:
                code = signal["item_id"].rsplit("-", 1)[-1]
                note = f'{record["issuer"]} 문항 {code}의 시험 명제. {signal["tested_proposition"].rstrip(".")}. '
                if signal["item_id"] == "20261016000412-08":
                    note += (
                        "두 역할 모두 원본과 서식 대조의 수용을 재현했다. 구체적인 전기차 제품 근거 한 건을 빼자 "
                        "A0는 미확인으로 바꿨다. C는 남아 있는 모터와 구동모듈을 인용하며 수용을 유지했다. "
                        "기대 방향은 독립 AI 두 세션에서 사전에 점검했다. "
                    )
                else:
                    note += f'이 신호의 기록은 ‘{signal["result"]}’였다. '
                note += f"무신호와 신호 조건의 순위 첫 자리는 {first}, 실제 이관은 {sent}였다. "
                if signal["item_id"] == "20261016000412-08" and sent == "11 → 01":
                    note += (
                        "이랜시스 11에서 발행사 적용 이익 기간 01로 바뀌었다. 두 조건의 원문 조회 물리 쪽은 "
                        "243·248·249·384쪽으로 같았다. 신호를 붙인 SNT모티브 08은 무신호에서 대기였고 "
                        "선별 점수는 80에서 40으로 내려갔다. 두 조건 모두 08을 이관하지 않았다. "
                    )
                if "major_item_ids" not in record:
                    note += "해당 기업의 기준표가 결측이어서 중대 회수·누락을 계산하지 않았다. "
                note += md_link("근거 시험 기록", rel)
                notes.append(note)
    return "\n\n".join(notes)


def attribution_failures():
    path = WORK / "experiment/blind"
    failures = Counter()
    for stamp in sorted(path.glob("*/*/attempt-*/closed.json")):
        record = load(stamp)
        if record.get("valid") or "Wrong item-specific page" not in record.get("error", ""):
            continue
        request = load(stamp.parent.parent / "request.json")["input"]
        allowed = {item["item_id"]: tuple(item["physical_pages"]) for item in request["items"]}
        for line in stamp.with_name("stdout.jsonl").read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            msg = event.get("item", {})
            if event.get("type") != "item.completed" or msg.get("type") != "agent_message":
                continue
            response = json.loads(msg["text"])
            for item in response["items"]:
                rid = item["item_id"]
                page = item["physical_page"]
                if page not in allowed[rid]:
                    failures[(rid, page, allowed[rid])] += 1
    return failures


def diagnostic_caption(diagnostic):
    if not diagnostic.get("responses"):
        return ""
    return (
        "씨앤엠 문항 08로 출처 표시를 확인하는 별도 후속 시험을 실시했다. 발행사와 후보의 출처를 표시하면 "
        "C는 발행사의 구동모듈을 후보 근거로 사용할 수 없다고 설명했다. C는 후보 표에 남은 포괄적인 "
        "‘모터’를 인용해 수용을 유지했다. 한 문항의 반복으로 초기 수용을 일으킨 원인을 확정할 수 없다. "
        "이 응답은 기존 A1에 다시 보내거나 순위를 바꾸는 데 쓰지 않았다. " +
        md_link("출처 표시 후속 시험", DIAGNOSTIC)
    )


def repeat_example(summary):
    for row in summary["records"]:
        if row["receipt"] != "20261002000390" or row.get("signal_count") != 0:
            continue
        arms = row["arms"]
        if not all(name in arms for name in ("A1-N", "A1-S")):
            return ""
        return (
            "동결 설계에서 케이엠에프의 두 조건은 원문 조회와 선별 요청으로 각각 같은 JSON을 사용했다. 같은 빈 신호를 "
            "반복했는데도 실제 이관 문항이 셀로맥스사이언스 08에서 아미노로직스 09로 바뀌었다. "
            "두 문항 모두 기준표에서 판정 유보였다. 이 경우의 차이는 빈 입력의 반복 변동으로 기록했다. " +
            "[회사별 빈 입력 반복](work/analysis/summary.json)"
        )
    return ""


def failed_citations(roster):
    failures = attribution_failures()
    names = {item["receipt"]: item["issuer"] for item in roster["records"]}
    rows = [
        (names[rid.split("-", 1)[0]], rid.rsplit("-", 1)[-1], ", ".join(map(str, allowed)),
         f"{page}쪽", n)
        for (rid, page, allowed), n in sorted(failures.items())
    ]
    if not rows:
        return ""
    return (
        "채점이 끝까지 동결되지 않은 사례에서는 독립 AI가 송신된 원문에 실제 존재하는 구절을 "
        "인용했지만 해당 문항에 배정된 허용 쪽을 벗어났다. 다음은 로그에서 확인한 문항과 시도 수다. "
        "문항별 쪽 제한과 재시도 상한을 적용했다.\n\n" +
        table(("기업", "문항", "허용 물리 쪽", "응답 인용", "시도"), rows)
    )


def postmortem(summary, roster, probes, amendments, issues, missing, diagnostic, correction):
    revised = {**summary, **correction["canonical"], "exploratory": correction["exploratory"]}
    records = {r["receipt"]: r for r in revised["records"]}
    exploratory = {r["receipt"]: r for r in revised["exploratory"]["records"]}
    divisions = []
    for key, label in LABELS.items():
        group = [r for r in roster["records"] if r["cohort"] == key]
        rows = [case_row(records[r["receipt"]], r, exploratory.get(r["receipt"])) for r in group]
        divisions.append(f"## {label} 기업\n\n" + table(
            ("기업", "접수일 · 산정 쪽", "문항", "동결 설계 진행", "중대 · 실제 이관", "탐색 진행"),
            rows))
    comparisons = "\n\n".join([
        case_comparisons(revised["records"], "동결 실행과 보완 채점의 순위 및 이관 대조"),
        case_comparisons(revised["exploratory"]["records"], "탐색 실행과 보완 채점의 대조"),
    ])
    cases_with_signal = observed_signal_cases(revised)
    signal_section = "\n\n".join(
        part for part in ("## 실제 근거 시험 신호", cases_with_signal, corrected_signal(correction),
                          diagnostic_caption(diagnostic)) if part
    ) if cases_with_signal or diagnostic else ""
    dispositions = table(("원문 후보 재검토", "문항"), sorted(probes.get("dispositions", {}).items()))
    amended = table(("기업", "중대 문항", "마지막 정정에서 유지된 판단 요소", "정정 접수번호"), [
        (r["issuer"], result_ids(r["issue_ids"]), r["focal_choice"], r["amendment"])
        for r in issues["cases"]
    ])
    amendment_links = " · ".join(md_link(r["issuer"], r["official_url"]) for r in issues["cases"])
    missing_items = sum(row["ungraded_items"] for row in missing["cases"])
    checked_citations = sum(row["both_citations_valid"] for row in missing["cases"])
    corrected_cases = table(("기업", "재채점 문항", "확정 중대", "판정 유보", "새 독립 세션"), [
        (r["issuer"], r["n"], sum(v == "중대 쟁점" for v in r["grades"].values()),
         sum(v == "판정 유보" for v in r["grades"].values()), r["separate_sessions"])
        for r in correction["repaired_cases"]
    ])
    api_sessions = sum(len(r["project_api_stages"]) for r in correction["repaired_cases"])
    api_method = (f"실행 환경의 요청 제한을 복구하는 데 같은 모델·추론 설정의 프로젝트 API 세션 "
                  f"{api_sessions}개를 사용했다. 각 요청과 응답을 별도 저장했다." if api_sessions else "")
    make = "\n\n".join(divisions)
    return f"""# 추가 IPO 실험의 기업별 사후 분석

{main_result(summary)}

{corrected_grades(correction)}

사례 표에는 동결 명단 전체를 접수 순서로 적었다. 보완 재채점을 원래의 이관 기록에 연결했다. ‘중대 · 실제 이관’ 열은 중대 목록에 이어 A1-N에서 A1-S로 바뀐 실제 이관을 표시한다. ‘없음’은 해당 항목이 0건임을 뜻한다. ‘미기록’은 해당 조건의 이관 결과가 없는 상태다. 문항번호는 접수번호 뒤 두 자리다. [동결 명단과 출처](work/enrollment/roster.json)

{make}

{comparisons}

{repeat_example(summary)}

{signal_section}

## 원본 산식과 후보 문항을 다시 읽은 결과

삼양컴텍에서는 같은 기간 두 이익과 두 PER 평균으로 다시 계산한 10,149원과 공시 주당가 10,300원이 일치하지 않았다. 적용 시가총액으로 나눌 때에는 공시 주당가가 재현되며 차이는 약 1.47%였다. 에스엔시스는 근거 쪽에 100원 단위 반올림이 명시돼 산술 차이를 설명했다. 영광와이케이엠씨는 공시 최종 PER 표의 네 곳을 사용했고 제공 목록에 있었던 세정·소재 표현은 제외했다. [독립 원문 및 B 검산](work/experiment/basis_review_addendum.md)

{dispositions}

위 표는 연구자가 검토한 자동 후보 문구의 처리다. PDF 위치 확인과 유효한 근거 시험의 통과 조건은 별도로 관리했다. [자동 후보 원문 근거](work/analysis/probe_source_audit.json)

## 최초 채점 결측과 가림 자료

{funnel_note(summary)}

기존 설계의 C는 당시 상장 상태와 동일 KSIC 후보 선정 순서를 확인해야 한다. 일부 공시의 해외·국내 후보에서 당시 사용 가능한 사업 자료나 이 선정 순서를 확인하는 데 제약이 있었다. 없는 후보를 대신 채우거나 C 결과를 0건 성공으로 계산하지 않았다. 동일 업종의 신고 전 근거가 확인된 탐색 입력은 별도 원장에 남겼다. 독립 채점에 실패한 경우 원본 기준표를 확정하지 않았으며, 원본 근거가 부족하다고 판단한 유보 문항과 실행 자체의 결측을 구분했다. [동결 설계·탐색 규칙](work/experiment/protocol.json) · [탐색 설계](work/experiment/exploratory/protocol.json) · [단계별 로그](work/analysis/summary.json)

{failed_citations(roster)}

최초 기준표가 결측인 {len(missing["cases"])}곳 {missing_items}문항의 첫 제출을 대조했다. 두 인용이 모두 허용된 문항은 {checked_citations}개였고, {missing_items - checked_citations}개에서는 한 쪽 이상이 지정 범위를 벗어났다. 씨앤엠 PDF 243쪽에는 실제 비교기업의 사업 근거가 있었고 다른 문항의 허용 쪽으로 제공됐으나, 비교 적합성 문항 네 개의 허용 쪽에서 빠졌다. 쟁점별 원문 범위를 지정하는 단계에서 보완이 필요했다. [최초 채점 결측의 인용 대조](work/analysis/grade_missingness.json)

## 결측 세 기업의 독립 재채점

원문에 있는 관련 쪽을 항목마다 지정했다. 새 두 세션은 A1 이관과 기존 응답을 모르는 상태에서 전체 문항을 다시 판정했다. 불일치 항목은 새 세션에 다시 물었고, 불일치·중대·유보의 근거를 별도 감사했다.

{api_method}

{corrected_cases}

{corrected_major_note(correction)}

기업별 채점표와 항목에 추가한 원문 쪽은 원장에서 확인할 수 있다. 기존의 최초 분석과 보완 결과는 각 시점의 기록으로 남겼다. [항목별 보완 쪽과 최종 등급]({GRADE_CORRECTION}) · [최초 분석](work/analysis/summary.json)

<!-- page -->

## 기존 37곳의 정정 공시 보조 조사

기존 {amendments["original_cases"]}곳 가운데 {amendments["matched_receipts"]}곳에서 최초 접수번호를 연결했다. DART의 공식 열람기로 {issues["issuer_count"]}곳의 마지막 기재정정본 한국어 산정근거를 확보했다. 기존 확정 중대 {issues["issue_denominator"]}건 가운데 원문과 대조한 {issues["issues_with_focal_choice_retained"]}건은 비교기업 선정, 이익 기간 또는 손익 조정에 대한 핵심 판단이 유지됐다. 키스트론의 1건은 제공 자료에서 대응하는 접수가 없어 대조하지 못했다.

{amended}

공식 기재정정본을 기업별로 열어 볼 수 있다. {amendment_links}

산일전기는 최초 신고서 PDF 252쪽 주석의 6,872백만원이 마지막 정정 주석에서 6,827백만원으로 바뀌었다. 정정 표는 6,827,412,000원을 제시한다. 주식보상비용을 이익에 다시 더하는 선택은 유지됐다.

유지한 선택이 타당하다는 판단이나 신고서 전체의 수정 여부는 확인 범위 밖이다. 자료는 기존 기준표를 고정한 뒤 대조했고 A0·C·A1 및 독립 채점 입력에 제공하지 않았다. [정정 접수 원장](work/analysis/amendments.json) · [최초·정정 대응 행](work/analysis/amendment_issue_comparison.json)
"""


def source_note(roster):
    rows = []
    links = {key: [] for key in LABELS}
    for r in roster["records"]:
        page = r["eligibility"]["page"]
        rows.append((r["issuer"], r["date"], r["receipt"], r["eligibility"]["basis"], f"{page}쪽"))
        links[r["cohort"]].append(md_link(r["issuer"], r["pdf_url"] + f"#page={page}"))
    filing_table = table(("기업", "최초 접수일", "접수번호", "적용 이익 기준", "물리 쪽"), rows)
    source_links = "\n\n".join(f"{LABELS[key]} DART PDF · " + " · ".join(values) for key, values in links.items())
    return f"""# 공식 참고자료와 원문 근거

## 추가 원문과 가격 산정표

표의 쪽은 PDF의 첫 장부터 세었다. 각 문서번호와 PDF 바이트 지문은 명단에 기록했다. 최초 신고서에 적힌 희망 가격과 이후 확정 가격을 구별했다. [출처와 지문 원장](work/enrollment/roster.json) · [원문 선별 근거](work/enrollment/source_reviews.json)

{filing_table}

{source_links}

## 분석을 재현하는 기록

- 최초 신고서와 비교기업 사전 공시의 수집·가림·후보 표시 방법을 확인했다. [추가 데이터 README](../../../extra%20dataset/README_IPO_dataset.md) · [OpenDART 개발가이드](https://opendart.fss.or.kr/guide/main.do)
- 기존 37곳의 첫 공시와 본평가 자료, 신규 비교의 출발점을 확인할 수 있다. [동결 프로토콜](../../../update%20plan/A1_본평가_동결_프로토콜.md) · {md_link("기존 본평가 원장", ORIGINAL)} · {md_link("근거 반응 설계", "../../../update plan/A1_TRIZ_부분재실험_설계.md")}
- 근거 반응은 원본 재현, 의미를 유지한 대조, 근거 변경에 대한 방향을 각각 검증했다. [CheckList 원 논문](https://aclanthology.org/2020.acl-main.442/) · [A1 사전 점검](work/experiment/실행기_사전점검.md)
- 공시 문항과 검산을 재현할 때에는 물리 쪽과 회사별 출처를 따른다. [B 독립 재확인](work/experiment/basis_review_addendum.md) · [후보 문구와 물리 쪽](work/analysis/probe_source_audit.json)
- 모집·원문·가림, 세션·합의·기준표, 분석 명단·수치·정정 비교를 각 단계에서 대조했다. [모집 기준](work/enrollment/selection_protocol.json) · [모집 검산](work/enrollment/모집_및_검산.md) · [C 입력 감사](work/experiment/c_input_audit.json) · [W12~W14 검토 결과](work/analysis/stage_reviews.json)
- 정정 비교는 주 실험 뒤에 진행했다. 최초 접수번호, 마지막 공식 열람 문서의 산정 근거, 실제 비교한 행을 기록했다. [정정 대조](work/analysis/amendments.json) · [기존 확정 중대 문항과 마지막 정정](work/analysis/amendment_issue_comparison.json)
- 최초 채점에서 결측된 문항은 허용 쪽을 원본 PDF에서 고쳐 독립 세션으로 재채점했다. 새 쪽의 물리 위치와 해당 항목, PDF 지문을 모두 기록했다. [최초 채점 인용 점검](work/analysis/grade_missingness.json) · [보완 절차]({GRADE_PROTOCOL}) · [추가 쪽과 최종 등급]({GRADE_CORRECTION})
"""


def worklog(summary, roster, diagnostic, correction):
    stages = summary["stages"]
    ex = current_stages(summary["exploratory"]["records"])
    draft_calls, draft_in, draft_out = editor_usage()
    diagnostic_usage = diagnostic.get("usage", {})
    separately = ""
    if diagnostic_usage:
        separately = (
            f'씨앤엠 출처 표시 후속 시험 {diagnostic_usage["finished"]}회는 입력 '
            f'{diagnostic_usage["input_tokens"]:,}토큰, 출력 {diagnostic_usage["output_tokens"]:,}토큰을 사용했다. '
            f'표준단가 기준 {diagnostic_usage["estimated_standard_usd"]:.6f}달러다. '
            f'이 수치를 원래 순위 비교 원장과 구분했다. {md_link("후속 시험 사용량", DIAGNOSTIC)}'
        )
    visits = table(("단계", "동결 설계 기업 수", "별도 탐색 기업 수"), [
        (label, stages.get(key, 0), ex.get(key, 0)) for key, label in STAGES.items()
    ])
    planning = summary.get("recruitment", {})
    scenarios = table(("가정한 순위 유효율", "15곳 이상 확보 확률 90%의 등록 수"), [
        (f'{row["hypothetical_usable_fraction"]:.0%}', row["enrollment_for_90pct_probability_of_15"])
        for row in planning.get("count_scenarios", [])
    ])
    return f"""# 추가 IPO 실험의 전체 진행 기록

2026년 11월 27일 · 기존의 자료 정의·채점 방법과 원문 확인 절차에서 출발해 W12~W14를 추가 표본에 적용했다. {md_link("사용 범위와 재진행 계획", PLAN)}

## W12 모집과 원문 동결

1. 접수번호와 법인코드로 기존 본평가, 개발·검증, 표적 TRIZ, 11월 추가 표본과 대조했다. 준비 점검 {roster["cohort_counts"]["calibration"]}곳과 확인 표본 {roster["cohort_counts"]["confirmation"]}곳을 모두 보관했다.
2. DART의 최초 제목 및 원본 PDF를 확인하고 SHA-256을 다시 계산했다. 적용 실적과 PER 산정 근거는 실제 물리 쪽을 읽고 두 PDF 텍스트 경로에서 문구를 대조했다.
3. 공통 일곱 문항, 실제 개별 손익 조정, 최종 비교기업 목록을 고정했다. B의 수치·단위·귀속·물리 쪽을 별도로 확인했다. C는 가림과 당시 자료 범위를 확인한 뒤 저장했고 가림 요건의 결측은 실행 흐름에 반영했다. [모집 세 차례 확인](work/enrollment/모집_및_검산.md) · [B 확인 기록](work/experiment/basis_review_addendum.md)

## W13 역할 응답과 짝 비교

1. 원문을 읽는 A0와 가림 자료를 읽는 C를 독립적으로 실행했다. 공시 원문과 모델에 허용된 근거를 따로 보존하고, 동일 항목의 실제 인용으로 두 응답을 연결했다.
2. 원본 수용, 서식 대조, 방향 반응과 가림 범위의 점검 조건을 확인했다. 사람 승인 부재로 두 독립 AI 검토를 사용한 실행은 탐색으로 기록했다.
3. 실제 순위 실행에서는 양쪽의 원본 질문·근거·조회 한도·추가 한 자리를 맞췄다. 독립 기준표의 중대×비중대 문항 쌍, 순위 첫 자리, 검토 조치에 따른 실제 이관을 각각 계산했다. [실행기 세 차례 점검](work/experiment/실행기_사전점검.md) · [분석 집계](work/analysis/summary.json)

{visits}

탐색 경로의 A0 응답과 독립 기준표는 같은 원문의 동결 설계 기록을 연결했다. 별도 호출이나 새 채점 건수로 합산하지 않았다.

## 단계별 독립 검토

| 단계 | 자료와 실행 기록 | 수치와 비교 조건 | 해석과 결측 |
| --- | --- | --- | --- |
| W12 모집과 원문 | 접수번호·법인·시점·PDF 지문 | 최초 PDF 인용과 적용 산식 재확인 | 실제 C 패킷의 익명성·출처·시점 |
| W13 역할과 기준표 | 요청·응답 지문, 모델 및 도구 로그 | A0·C 독립 응답과 공통 근거, 신호 승인 | 전 문항의 독립 기준표와 실패 분모 |
| W14 결과와 사후 대조 | 회사별 원장과 분석 명단의 일치 | 고정 K, 실제 이관과 중대 교집합 재계산 | 미산출 구분과 공식 기재정정본 비교 |

[모집과 법인 확인](work/enrollment/모집_및_검산.md) · [C 전송물 점검](work/experiment/c_input_audit.json) · [단계별 독립 검토 수치와 검산 근거](work/analysis/stage_reviews.json)

## W14 분석과 사용량

{main_result(summary)}

준비 점검에서 주 비교의 유효 짝은 {count(planning.get("observed_primary_rank_valid"), "곳")}이었다. 임의의 유효율을 가정해 15곳 이상이 분석에 들어올 확률을 계산했다. 표의 등록 수는 이 조건을 충족시키는 간단한 모집 시나리오이고, 이번 자료에서 관측한 유효율이나 향후 검정력을 뜻하지 않는다. [모집 범위와 가정별 시나리오](work/analysis/summary.json)

{scenarios if planning.get("count_scenarios") else "등록 규모 시나리오는 미산출이다."}

단계별 원장에 공급자의 응답 사용량이 기록된 경우 토큰을 집계했다. 비용은 이 프로젝트가 사용하는 Terra 입력 100만 토큰당 1달러 및 출력 100만 토큰당 5달러의 계산치다. 같은 단계에서 사용량이 빠진 시도가 있으면 전체 비용은 미산출로 둔다. 별도 원문 편집·채점·운영 시간, 모델 청구 금액과 실제 사람 시간은 이 표의 범위에 포함되지 않는다.

{cost_table(summary)}

원본 문항 편집용 요청의 사용량은 별도 기록이 있는 {draft_calls:,}회에서 입력 {draft_in:,}토큰, 출력 {draft_out:,}토큰이다. 이 수치는 원문 준비 비용 범위를 확인하기 위한 것으로 위 역할·선별 표준단가 합계에 합산하지 않았다.

{separately}

위의 실행 표와 사용량은 최초 동결 분석을 담았다. [최초 집계·사용량 원장](work/analysis/summary.json)

## 원문 쪽 보완과 재채점

{corrected_grades(correction)}

1. 원본 PDF의 해시와 관련 행을 대조했다. 보완 입력의 문항, 선정 대상과 질문은 최초 항목표와 일치하고, 추가된 원문 쪽을 항목별로 남겼다.
2. 채점 세션의 실제 입력에서 선별 결과와 이전 채점이 제외됐는지 확인했다. 새 독립 응답과 인용, 불일치 조정, 원문 감사를 대조해 등급을 확정했다.
3. 먼저 고정한 순위와 실제 이관을 원장과 대조했다. 보완된 중대 등급과 두 이관 목록의 교집합을 다시 계산하고 문서에서 사후 분석으로 표시했다. [보완 절차]({GRADE_PROTOCOL}) · [재검산 결과]({GRADE_CORRECTION})
"""


def build(summary_path=SUMMARY):
    summary = load(summary_path)
    roster = load(ROSTER)
    if hashlib.sha256(ROSTER.read_bytes()).hexdigest() != summary["roster_sha256"]:
        raise ValueError("The W14 summary does not match the frozen W12 roster")
    if [r["receipt"] for r in roster["records"]] != [r["receipt"] for r in summary["records"]]:
        raise ValueError("The case report requires every frozen issuer in enrollment order")
    probes = load(WORK / "analysis/probe_source_audit.json")
    amendments = load(WORK / "analysis/amendments.json")
    issues = load(WORK / "analysis/amendment_issue_comparison.json")
    missing = load(WORK / "analysis/grade_missingness.json")
    diagnostic = load(REPORT / DIAGNOSTIC) if (REPORT / DIAGNOSTIC).is_file() else {}
    correction = load(REPORT / GRADE_CORRECTION)
    if correction["original_analysis_sha256"] != hashlib.sha256(summary_path.read_bytes()).hexdigest():
        raise ValueError("The grading correction belongs to a different original analysis")
    return {
        "제출용_보고서.md": summary_report(summary, roster, probes, amendments, issues, correction),
        "공모가_검토_AI_사후분석.md": postmortem(summary, roster, probes, amendments, issues, missing, diagnostic, correction),
        "공식_참고자료와_근거.md": source_note(roster),
        "전체_진행기록.md": worklog(summary, roster, diagnostic, correction),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--output", type=Path, default=REPORT)
    parser.add_argument("--write", action="store_true", help="Write the four publication Markdown files")
    args = parser.parse_args()
    narrative = build(args.summary)
    for name, contents in narrative.items():
        if args.write:
            args.output.mkdir(parents=True, exist_ok=True)
            (args.output / name).write_text(contents.strip() + "\n", encoding="utf-8")
        print(f"{name} ({len(contents):,} characters)")


if __name__ == "__main__":
    main()
