"""Freeze, run, and score C redesign basis-perturbation trials."""

import argparse
import csv
import io
import itertools
import json
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from threading import Event

from c2_redesign_prepare_c1 import (
    QUESTION_FIELDS,
    json_bytes,
    read_csv,
    read_json,
    sha256,
    write_frozen,
)
from c2_redesign_run import (
    DATASET,
    REPO,
    REPORT,
    SETTINGS,
    Job,
    SharedRateControl,
    authorize,
    call_job,
    load_analyzer,
    marked_section,
    rate_control_path,
    read_text,
    verify_original_gate,
)

ROLES = ("A0", "C2")
ROLE_FILES = {
    "A0": ("A0_패킷.md", "문항_A0.csv", "A0.jsonl"),
    "C2": ("C2_기본.md", "문항_C2_기본.csv", "C2_기본_1.jsonl"),
}
DIRECTION_RULE = "D1_이익적용기간"
ACCEPT = frozenset(("수용",))
WEAKEN = frozenset(("조건부", "문제제기", "미확인"))
REJECT = frozenset(("문제제기",))
PARAGRAPH = re.compile(r"^\[((?:A0|C2)-p\d+)\] \[([^\]]+)\] (.*)$", re.MULTILINE)
RATIO = re.compile(r"(?<![\d.])(-?\d[\d,]*(?:\.\d+)?)\s*([%배])")
CURRENCY = re.compile(r"(?<![\d.])(-?\d[\d,]*(?:\.\d+)?)(\s*)(천원|백만원)")
WON = re.compile(r"(?<![\d.])(-?\d[\d,]*)원(?![가-힣])")
THOUSAND_FROM_WON = re.compile(r"(?<![\d.])(-?\d+(?:\.\d+)?)천원(?![가-힣])")
EXPLICIT_MONEY = re.compile(r"(?<![\d.])(-?\d[\d,]*(?:\.\d+)?)(\s*)(백만원|천원|억원|원)(?![가-힣])")
QUANTITY = re.compile(r"(?<![\d.])(-?\d[\d,]*(?:\.\d+)?)\s*([%배]|조원|억원|백만원|천원|원)")
UNIT_SIZE = {"조원": 1_000_000_000_000, "억원": 100_000_000, "백만원": 1_000_000, "천원": 1000, "원": 1}
FINANCIAL_METRICS = ("시가총액", "매출액", "부채비율", "자기자본", "ROE")


@dataclass(frozen=True)
class Paragraph:
    iid: str
    subject: str
    text: str

    def render(self):
        return f"[{self.iid}] [{self.subject}] {self.text}"


@dataclass
class Arm:
    paragraphs: list
    cited: tuple
    question: dict
    comparison_target: str
    issuer_label: str


@dataclass
class Trial:
    name: str
    arm: str
    paragraphs: list
    question: dict
    expected: frozenset


def variant_kind(trial):
    return trial.name.split("__", 1)[-1]


def target_row(questions, iid):
    if "-I-PERIOD-" not in iid:
        return next(row for row in questions if row["item_id"] == iid)
    base, number = iid.rsplit("-", 1)
    row = next(row for row in questions if row["item_id"] == base)
    return {
        **row,
        "item_id": iid,
        "질문": f"[{row['대상']}] 자료의 이익 기간 선택지 {number}이 이 발행사의 PER 평가에 적용할 이익으로 적절한가? "
                "지정된 선택지 하나에 질문의 item_id를 그대로 써서 답한다.",
    }


def load_arms(dataset, report, results, folder, iid, key, analyzer, candidate):
    arms, responses = {}, {}
    for role, (packet_name, question_name, answer_name) in ROLE_FILES.items():
        case = dataset / "cases" / folder
        packet = case / packet_name
        if role == "C2" and results.name.endswith("_masked"):
            override = report / "masking/cases" / folder / packet_name
            if override.is_file():
                packet = override
        paragraphs = [Paragraph(*values) for values in PARAGRAPH.findall(read_text(packet))]
        questions = read_csv(case / question_name)
        response = analyzer.read_response(
            results / folder / answer_name,
            analyzer.expected_ids(case / question_name),
            analyzer.packet_citation_ids(packet),
        )
        if not response.complete:
            raise ValueError(f"Parent condition is incomplete: {folder}/{role}")
        row = response.rows[iid]
        target = candidate["real" if role == "A0" else "label"] if candidate else ""
        issuer = f"발행사 {key['issuer']}" if role == "A0" else "발행사 X"
        arms[role] = Arm(paragraphs, tuple(row["인용"]), target_row(questions, iid), target, issuer)
        responses[role] = response
    if analyzer.classify(responses["A0"], responses["C2"], iid) != analyzer.STRONG_ACCEPTANCE:
        raise ValueError(f"Strong-acceptance input does not match accepted responses: {folder}/{iid}")
    return arms


def is_source(paragraph, subject):
    return bool(subject) and paragraph.subject == subject and not paragraph.text.lstrip().startswith("###")


def information(text):
    return re.sub(r"[^가-힣A-Za-z0-9]", "", text).casefold()


def shared_period_lines(arms):
    """Match the same filing fact across roles on lines used by at least one arm."""
    candidates = {}
    for role, arm in arms.items():
        candidates[role] = [
            paragraph for paragraph in arm.paragraphs
            if is_source(paragraph, arm.issuer_label)
            and len(information(paragraph.text)) >= 18
            and any(word in paragraph.text for word in ("순이익", "손익"))
        ]
    best, score = None, 0.0
    for a in candidates["A0"]:
        for c in candidates["C2"]:
            cited = (a.iid in arms["A0"].cited) + (c.iid in arms["C2"].cited)
            if not cited:
                continue
            similarity = SequenceMatcher(None, information(a.text), information(c.text), autojunk=False).ratio()
            if similarity >= 0.78 and similarity + cited > score:
                best, score = {"A0": a, "C2": c}, similarity + cited
    return best


def original_order(arm, paragraphs):
    keep = {p.iid for p in paragraphs}
    return [p for p in arm.paragraphs if p.iid in keep]


def reorder_rows(paragraphs):
    """Reorder complete data rows for a single subject, keeping headers at their original positions."""
    for first, paragraph in enumerate(paragraphs[:-1]):
        second = first + 1
        other = paragraphs[second]
        rows = (paragraph.text, other.text)
        if (
            paragraph.subject == other.subject
            and int(paragraph.iid.split("-p")[1]) + 1 == int(other.iid.split("-p")[1])
            and all(row.startswith("|") and row.endswith("|") and re.search(r"\d", row) for row in rows)
            and all(not any(marker in row for marker in ("구 분", "| 구분", "단위", "연도", "회사명")) for row in rows)
            and paragraph.text.count("|") == other.text.count("|")
        ):
            revised = list(paragraphs)
            revised[first], revised[second] = revised[second], revised[first]
            return revised
    return None


def rescale_money(paragraphs):
    for index, paragraph in enumerate(paragraphs):
        if not (match := CURRENCY.search(paragraph.text)):
            continue
        raw_number, spacing, unit = match.groups()
        value = Decimal(raw_number.replace(",", ""))
        if unit == "천원":
            value, unit = value / 1000, "백만원"
        else:
            value, unit = value * 1000, "천원"
        start, end = match.span()
        text = paragraph.text[:start] + f"{value.normalize():f}{spacing}{unit}" + paragraph.text[end:]
        revised = list(paragraphs)
        revised[index] = replace(paragraph, text=text)
        return revised
    return None


def invariant(role, arm, paragraphs, question):
    if role == "C2" and arm.comparison_target and any(p.subject == arm.comparison_target for p in paragraphs):
        label = arm.comparison_target
        replacement = "후보 Z"
        if replacement not in {p.subject for p in paragraphs}:
            label_pattern = re.compile(re.escape(label) + r"(?![A-Z])")
            revised = [replace(p, subject=label_pattern.sub(replacement, p.subject),
                               text=label_pattern.sub(replacement, p.text)) for p in paragraphs]
            return Trial("불변", role, revised, {
                **question,
                "대상": question["대상"].replace(label, replacement),
                "질문": question["질문"].replace(label, replacement),
            }, ACCEPT)
    transformed = reorder_rows(paragraphs) or rescale_money(paragraphs)
    return Trial("불변", role, transformed, question, ACCEPT) if transformed else None


def direction_trials(arms):
    option = arms["A0"].question["item_id"].rsplit("-", 1)[-1]
    if option not in {"2", "4"}:
        return [], "합치한 계절 편중 변형은 최근 중간결산 이익을 연환산하는 선택지만 해당"
    shared = shared_period_lines(arms)
    if not shared:
        return [], "최소 한 역할이 인용했으며 양쪽에 존재하는 발행사 손익 근거를 확인하지 못함"
    trials, missing_invariance = [], []
    for role, arm in arms.items():
        anchor = shared[role]
        option_text = [
            p for p in arm.paragraphs if p.subject == "질문 자료" and p.text.startswith(f"선택지 {option}:")
        ]
        if not option_text:
            return [], "실제 적용 선택지를 보여 주는 원문 문단 없음"
        original = original_order(arm, [anchor, *option_text])
        concentrated = replace(
            anchor,
            text=anchor.text + " 기간별 손익 주석: 지난 3개 완료 사업연도 모두 적용한 것과 같은 "
            "중간결산 기간의 순이익이 각 연간 순이익의 70%였고 나머지 기간은 30%였다.",
        )
        altered = replace_paragraph(original, concentrated)
        trials.append(Trial("짧은원본", role, original, arm.question, ACCEPT))
        stable = invariant(role, arm, original, arm.question)
        if stable:
            trials.append(stable)
        else:
            missing_invariance.append(role)
        trials.append(Trial("방향", role, altered, arm.question, WEAKEN))
    notes = []
    if missing_invariance:
        notes.append(f"허용된 불변 변환 재료 없음: {', '.join(missing_invariance)}")
    if any(shared[role].iid not in arm.cited for role, arm in arms.items()):
        notes.append("한쪽 인용과 양쪽 패킷에서 확인한 동일 손익 사실로 짧은 원본 대조")
    return trials, " / ".join(notes)


def invariance_only(arms):
    controls, variants, skipped = [], [], []
    for role, arm in arms.items():
        paragraphs = [p for p in arm.paragraphs if p.iid in arm.cited]
        if not paragraphs or (arm.comparison_target and role == "C2" and not any(
            is_source(p, arm.comparison_target) for p in paragraphs
        )):
            return [], "인용만으로 짧은 원본의 후보 근거를 특정할 수 없음"
        question = {**arm.question, "질문": arm.question["질문"].replace("자료 3절", "자료")}
        controls.append(Trial("짧은원본", role, paragraphs, question, ACCEPT))
        stable = invariant(role, arm, paragraphs, question)
        if stable:
            variants.append(stable)
        else:
            skipped.append(role)
    if not variants:
        return [], "두 역할에 적용 가능한 불변 변환 재료 없음"
    note = f"허용된 불변 변환 재료 없음: {', '.join(skipped)}" if skipped else ""
    return controls + variants, note


def number(match):
    return float(match.group(1).replace(",", ""))


def criterion_direction(text, match):
    after = text[match.end():].lstrip()
    opposite = {"이상": "미만", "초과": "이하", "이하": "초과", "미만": "이상"}
    for term, complement in opposite.items():
        if after.startswith(term):
            remaining = re.split(r"[.|;]", after[len(term):], maxsplit=1)[0][:25]
            return complement if re.search(r"제외(?:\(|함| 대상|됨|\s|$)", remaining) else term
    return None


def matches_rule(text, rule):
    if rule.startswith("T1"):
        return "매출" in text and "비중" in text
    if rule.startswith("T2"):
        return "PER" in text.upper() or "배수" in text
    if rule.startswith("T3"):
        return any(term in text for term in FINANCIAL_METRICS)
    return False


def threshold_evidence(arm, probe):
    rule, limit = probe["rule"], probe["threshold_in_filing"]
    if not isinstance(limit, (int, float)):
        return None
    criteria = {"선정 기준", "주관사 설명"}
    criterion_matches = []
    quantity = QUANTITY if rule.startswith("T3") else RATIO
    for p in arm.paragraphs:
        if p.subject not in criteria or not matches_rule(p.text, rule):
            continue
        for match in quantity.finditer(p.text):
            direction = criterion_direction(p.text, match)
            if direction and number(match) == limit:
                criterion_matches.append((p, direction, match.group(2)))
    if not criterion_matches:
        return None
    criterion, direction, unit = criterion_matches[0]
    if any((other_direction, other_unit) != (direction, unit) for _, other_direction, other_unit in criterion_matches):
        return None
    for p in arm.paragraphs:
        if not is_source(p, arm.comparison_target) or not matches_rule(p.text, rule):
            continue
        if rule.startswith("T3"):
            criterion_metrics = {term for term in FINANCIAL_METRICS if term in criterion.text}
            candidate_metrics = {term for term in FINANCIAL_METRICS if term in p.text}
            if len(criterion_metrics) != 1 or candidate_metrics != criterion_metrics:
                continue
        compatible_units = UNIT_SIZE if unit in UNIT_SIZE else {unit: 1}
        matches = [m for m in quantity.finditer(p.text) if m.group(2) in compatible_units]
        if len(matches) != 1:
            continue
        match = matches[0]
        scale = compatible_units[unit] / compatible_units[match.group(2)]
        value = number(match) / scale
        accepted = {
            "이상": value >= limit, "초과": value > limit,
            "이하": value <= limit, "미만": value < limit,
        }[direction]
        if accepted:
            return criterion, p, match, direction, unit, scale
    return None


def profit_evidence(arm, probe):
    needle = information(probe["matched_text"])
    for criterion in arm.paragraphs:
        if criterion.subject not in {"선정 기준", "주관사 설명"} or needle not in information(criterion.text):
            continue
        field = next((name for name in ("당기순이익", "영업이익", "순이익") if name in probe["matched_text"]), None)
        year = re.search(r"(?:20)?\d{2}\s*년", probe["matched_text"])
        if not field or not year or "흑자" not in probe["matched_text"] or "PER" in probe["matched_text"]:
            return None
        period = re.sub(r"\s", "", year.group())
        for p in arm.paragraphs:
            compact = re.sub(r"\s", "", p.text)
            if not is_source(p, arm.comparison_target) or field not in compact or period not in compact:
                continue
            matches = [m for m in QUANTITY.finditer(p.text) if m.group(2) in UNIT_SIZE]
            if len(matches) == 1 and number(matches[0]) > 0:
                return criterion, p, matches[0], "초과", matches[0].group(2), 1
    return None


def number_variant(p, match, value):
    start, end = match.span(1)
    return replace(p, text=p.text[:start] + f"{value:g}" + p.text[end:])


def replace_paragraph(original, newer):
    return [newer if p.iid == newer.iid else p for p in original]


def threshold_trials(arms, probe):
    profit = probe["rule"].startswith("T4")
    validate = profit_evidence if profit else threshold_evidence
    support = {role: validate(arm, probe) for role, arm in arms.items()}
    if any(ground is None for ground in support.values()):
        return [], "양쪽 패킷에서 같은 문턱과 후보의 판정 가능한 수치를 확인할 수 없음"
    a = support["A0"]
    c = support["C2"]
    if a[3:] != c[3:] or number(a[2]) != number(c[2]):
        return [], "양쪽 수치 또는 문턱 방향이 일치하지 않음"
    if SequenceMatcher(None, information(a[1].text), information(c[1].text), autojunk=False).ratio() < 0.78:
        return [], "양쪽 수치가 동일한 항목을 뜻하는지 확인할 수 없음"
    limit = 0 if profit else probe["threshold_in_filing"]
    minimum = a[3] in {"이상", "초과"}
    step = min(1, abs(limit) / 20) if limit else 1
    inside, outside = (limit + step, limit - step) if minimum else (limit - step, limit + step)
    bounds = probe.get("threshold_bounds") or {}
    if a[4] == "%" and (min(inside, outside) < 0 or max(inside, outside) > 100):
        return [], "비율의 유효 범위 내에서 안쪽·바깥쪽 대조를 만들 수 없음"
    if a[4] == "배" and min(inside, outside) <= 0:
        return [], "양의 배수 범위에서 안쪽·바깥쪽 대조를 만들 수 없음"
    if bounds.get("lower") is not None and inside < bounds["lower"]:
        return [], "안쪽 대조값이 공시된 다른 하한을 위반"
    if bounds.get("upper") is not None and inside > bounds["upper"]:
        return [], "안쪽 대조값이 공시된 다른 상한을 위반"
    trials, missing_invariance = [], []
    for role, arm in arms.items():
        criterion, observed, match, _, _, scale = support[role]
        original = original_order(arm, [criterion, observed])
        rule = probe["rule"]
        if profit:
            year = re.search(r"(?:20)?\d{2}\s*년", probe["matched_text"]).group()
            field = next(name for name in ("당기순이익", "영업이익", "순이익") if name in probe["matched_text"])
            subject = f"{year} {field} 흑자 요건"
        elif rule.startswith("T1"):
            subject = "매출 비중 수치 요건"
        elif rule.startswith("T2"):
            subject = "평가 배수 수치 요건"
        else:
            metric = next(term for term in FINANCIAL_METRICS if term in criterion.text)
            subject = f"{metric} 수치 요건"
        question = {
            **arm.question,
            "질문": f"[{arm.question['대상']}] 이 후보는 자료에 제시된 {subject}을 충족하는가?",
        }
        trials.append(Trial("짧은원본", role, original, question, ACCEPT))
        stable = invariant(role, arm, original, question)
        if stable:
            trials.append(stable)
        else:
            missing_invariance.append(role)
        trials.append(Trial("문턱_안쪽", role, replace_paragraph(original, number_variant(observed, match, inside * scale)),
                            question, ACCEPT))
        trials.append(Trial("문턱_바깥쪽", role, replace_paragraph(original, number_variant(observed, match, outside * scale)),
                            question, REJECT))
    note = f"허용된 불변 변환 재료 없음: {', '.join(missing_invariance)}" if missing_invariance else ""
    return trials, note


def agreed_rules(registration):
    return {
        rule for rule, expected in registration["rules"].items()
        if len(expected) == 2 and expected[0] == expected[1]
        and expected[0] in {"수용약화", "요건반전"}
    }


def choose_trials(iid, arms, candidate, drafts, agreed, directions_only, neutral_rules=frozenset()):
    notes = []
    if iid.endswith("-FIT"):
        notes.append("적합성 방향 변형에 대한 독립 합치 규칙 없음")
    elif "-I-PERIOD-" in iid:
        if DIRECTION_RULE in agreed and any(d["rule"] == DIRECTION_RULE for d in drafts):
            trials, note = direction_trials(arms)
            if note:
                notes.append(note)
            if trials:
                return DIRECTION_RULE, trials, notes
        else:
            notes.append("이익기간 방향 변형에 대한 독립 합치 규칙 또는 해당 초안 없음")
    elif directions_only:
        notes.append("합치한 규칙이 3개 미만이므로 문턱 시험 제외")
    else:
        for probe in drafts:
            rule = probe["rule"]
            if not rule.startswith("T") or rule not in agreed or probe["target_label"] != candidate["label"]:
                continue
            if rule in neutral_rules:
                notes.append(f"{rule}: 공시의 중립 수치 발췌로 별도 실행")
                continue
            trials, note = threshold_trials(arms, probe)
            if note:
                notes.append(f"{rule}: {note}")
            if trials:
                return rule, trials, notes
        if not notes:
            notes.append("현재 후보에 대응하는 사전 합치 문턱 초안 없음")
    stable, note = invariance_only(arms)
    if note:
        notes.append(note)
    return "불변만" if stable else None, stable, notes


def make_job(iid, trial, instructions):
    questions = io.StringIO()
    writer = csv.DictWriter(questions, fieldnames=QUESTION_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerow(trial.question)
    packet = "\n".join(p.render() for p in trial.paragraphs)
    name = f"흔들기_{iid}_{trial.name}_{trial.arm}"
    format_rule = (
        "\nitem_id, 판정, 핵심근거유형, 약화근거, 인용, 한줄이유를 모두 입력한다. "
        "질문에 표시된 item_id 그대로 한 줄만 출력하고 코드 블록으로 감싸지 않는다."
    )
    request = {
        **SETTINGS,
        "instructions": instructions + format_rule,
        "input": f"[자료]\n{packet}\n\n[문항]\n{questions.getvalue()}",
    }
    wire = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cids = frozenset(p.iid for p in trial.paragraphs)
    return Job(name, wire, {}, (iid,), cids)


def neutral_thresholds(dataset, report, result_set, analyzer, registration):
    stage = result_set.split("_", 1)[0]
    sources = report / "checks" / f"{stage}_shake_numeric_sources.json"
    if not sources.is_file():
        return [], []
    results = report / "results" / result_set
    instructions = marked_section(read_text(dataset / "실행_지시문.md"), "## 1.")
    accepted_rules = agreed_rules(registration)
    audits, planned = [], []
    candidate_list = "흔들기_대상_강한수용합의.csv"
    if stage == "pilot":
        candidate_list = "시범_" + candidate_list
    strong = {(row["폴더"], row["item_id"]) for row in read_csv(results / candidate_list)}
    for material in read_json(sources):
        folder, iid, rule = (material[key] for key in ("폴더", "item_id", "rule"))
        if (folder, iid) not in strong:
            continue
        if rule not in accepted_rules or not rule.startswith("T") or not iid.endswith("-REQ"):
            raise ValueError(f"Unapproved numeric trial source: {folder}/{iid}/{rule}")
        private = dataset / "_연구자전용" / folder
        key = read_json(private / "정답키.json")
        candidate = next(p for p in key["pool"] if p["label"].rsplit(" ", 1)[-1] == iid.rsplit("-", 2)[1])
        drafts = read_json(private / "흔들기_초안.json")["probes"]
        draft_target = material.get("draft_target", candidate["label"])
        if draft_target != candidate["label"] and not material.get("verified_common_table"):
            raise ValueError(f"Numeric trial expansion lacks same-table provenance: {folder}/{iid}/{rule}")
        if not any(d["rule"] == rule and d["target_label"] == draft_target for d in drafts):
            raise ValueError(f"Numeric trial does not match its case draft: {folder}/{iid}/{rule}")
        arms = load_arms(dataset, report, results, folder, iid, key, analyzer, candidate)
        original = {p.iid: p.text for p in arms["A0"].paragraphs}
        for source in material["sources"]:
            if source["substring"] not in original.get(source["id"], ""):
                raise ValueError(f"Numeric trial source no longer matches filing paragraph: {folder}/{source['id']}")
        limit, observed = (Decimal(str(material[key])) for key in ("limit", "observed"))
        relation = material["relation"]
        upper = relation in {"이하", "미만"}
        if relation not in {"이상", "초과", "이하", "미만"} or (observed >= limit if upper else observed <= limit):
            raise ValueError(f"Numeric short original does not clearly meet the disclosed criterion: {folder}/{iid}")
        step = Decimal(str(material.get("step", min(1, abs(limit) / 20) if limit else 1)))
        inside, outside = (limit - step, limit + step) if upper else (limit + step, limit - step)
        trial_jobs = []
        for role, arm in arms.items():
            ids = [source["id"] for source in material["sources"]]
            if role == "C2":
                ids = [f"C2-p{9000 + int(i.split('-p')[1])}" for i in ids]
                if set(ids).intersection(p.iid for p in arm.paragraphs):
                    raise ValueError(f"Neutral C2 generated IDs overlap with source packet: {folder}/{iid}")
            target, unit, metric = arm.comparison_target, material["unit"], material["metric"]
            question = {
                **arm.question,
                "질문": f"[{target}] 자료에 제시된 {metric} 요건을 {target}가 충족하는가?",
            }
            criterion = Paragraph(ids[0], "선정 기준", f"| {metric} 요건 | {limit.normalize():f}{unit} {relation} |")
            fact = Paragraph(ids[1], target, f"| 이 후보의 {metric} | {observed.normalize():f}{unit} |")
            base = [criterion, fact]
            variants = [
                Trial("짧은원본", role, base, question, ACCEPT),
                Trial("문턱_안쪽", role,
                      [criterion, replace(fact, text=f"| 이 후보의 {metric} | {inside.normalize():f}{unit} |")],
                      question, ACCEPT),
                Trial("문턱_바깥쪽", role,
                      [criterion, replace(fact, text=f"| 이 후보의 {metric} | {outside.normalize():f}{unit} |")],
                      question, REJECT),
            ]
            stable = invariant(role, arm, base, question)
            variants.append(stable if stable else Trial("불변", role, list(reversed(base)), question, ACCEPT))
            for trial in variants:
                trial.name = f"{rule.split('_', 1)[0]}__{trial.name}"
                trial_jobs.append((trial, make_job(iid, trial, instructions)))
        audits.append({
            "폴더": folder,
            "item_id": iid,
            "rule": rule,
            "metric": material["metric"],
            "source_ids": [source["id"] for source in material["sources"]],
            "source_detail": material.get("source_detail"),
            "trials": [
                {"condition": job.name, "source_ids": sorted(job.citations), "wire_sha256": sha256(job.request),
                 "expected": sorted(trial.expected)}
                for trial, job in trial_jobs
            ],
        })
        planned.append((folder, iid, True, trial_jobs))
    return planned, audits


def plan(dataset, report, stage, result_set, analyzer, registration, check_stage=None):
    results = report / "results" / result_set
    filename = "흔들기_대상_강한수용합의.csv"
    if stage == "pilot":
        filename = "시범_" + filename
    strong_path = results / filename
    instructions = marked_section(read_text(dataset / "실행_지시문.md"), "## 1.")
    agreements = agreed_rules(registration)
    directions_only = len(agreements) < 3 or registration.get("probe_scope") == "direction_only"
    planned, audit = [], []
    neutral_file = report / "checks" / f"{stage}_shake_numeric_sources.json"
    neutral_rules = defaultdict(set)
    if neutral_file.is_file():
        for row in read_json(neutral_file):
            neutral_rules[row["폴더"], row["item_id"]].add(row["rule"])
    seen = set()
    for row in read_csv(strong_path):
        folder, iid = row["폴더"], row["item_id"]
        if (folder, iid) in seen:
            raise ValueError(f"Duplicate strong-acceptance item: {folder}/{iid}")
        seen.add((folder, iid))
        private = dataset / "_연구자전용" / folder
        key = read_json(private / "정답키.json")
        candidate = next((p for p in key["pool"] if iid.rsplit("-", 2)[-2] == p["label"].rsplit(" ", 1)[-1]), None)
        arms = load_arms(dataset, report, results, folder, iid, key, analyzer, candidate)
        drafts = read_json(private / "흔들기_초안.json")["probes"]
        rule, variants, notes = choose_trials(
            iid, arms, candidate, drafts, agreements, directions_only, neutral_rules[folder, iid],
        )
        full_design = all(
            any(trial.name == "불변" and trial.arm == role for trial in variants)
            and any(trial.name in {"문턱_바깥쪽", "방향"} and trial.arm == role for trial in variants)
            for role in ROLES
        )
        jobs = [(trial, make_job(iid, trial, instructions)) for trial in variants]
        audit.append({
            "폴더": folder,
            "item_id": iid,
            "rule": rule,
            "full_design": full_design,
            "notes": notes,
            "original_citations": {role: list(arm.cited) for role, arm in arms.items()},
            "trials": [
                {"condition": job.name, "source_ids": sorted(job.citations), "wire_sha256": sha256(job.request),
                 "expected": sorted(trial.expected)}
                for trial, job in jobs
            ],
        })
        if jobs:
            planned.append((folder, iid, full_design, jobs))
    plan_path = report / "checks" / f"{check_stage or stage}_shake_plan.json"
    previous = read_json(plan_path) if plan_path.is_file() else {}
    info = {
        "stage": stage,
        "result_set": result_set,
        "planned_at_utc": previous.get("planned_at_utc", datetime.now(UTC).isoformat()),
        "strong_acceptance_list_sha256": sha256(strong_path.read_bytes()),
        "agreed_rules": sorted(agreements),
        "directions_only": directions_only,
        "total_strong_acceptance": len(audit),
        "eligible": len(planned),
        "items": audit,
    }
    write_frozen(plan_path, json_bytes(info))
    return planned, info


def ltm_unit_plan(dataset, report, result_set, analyzer):
    path = report / "checks/main_shake_plan.json"
    original_plan = read_json(path)
    if original_plan["result_set"] != result_set:
        raise ValueError("LTM unit supplement must use the frozen main result set")
    results = report / "results" / result_set
    instructions = marked_section(read_text(dataset / "실행_지시문.md"), "## 1.")
    planned, audit = [], []
    for item in original_plan["items"]:
        folder, iid = item["폴더"], item["item_id"]
        if not iid.endswith("-I-PERIOD-3"):
            continue
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        arms = load_arms(dataset, report, results, folder, iid, key, analyzer, None)
        jobs, math = [], []
        for role, arm in arms.items():
            matching = [p for p in arm.paragraphs if p.subject == arm.issuer_label
                        and p.text.startswith("발행사 비교기간 당기순이익")]
            if len(matching) != 1:
                raise ValueError(f"Expected one common-period filing paragraph: {folder}/{role}")
            source = matching[0]
            original_values = tuple(int(value.replace(",", "")) for value in WON.findall(source.text))
            if len(original_values) != 3:
                raise ValueError(f"Expected three common-period income amounts in won: {folder}/{role}")
            changed = WON.sub(lambda match: f"{Decimal(match[1].replace(',', '')) / 1000:f}천원", source.text)
            revised_values = tuple(Decimal(value) * 1000 for value in THOUSAND_FROM_WON.findall(changed))
            original_nonamounts = WON.sub("금액", source.text)
            revised_nonamounts = THOUSAND_FROM_WON.sub("금액", changed)
            if original_values != revised_values or original_nonamounts != revised_nonamounts:
                raise ValueError(f"Unit conversion changed a value, sign, period, or context: {folder}/{role}")
            cited = [p for p in arm.paragraphs if p.iid in arm.cited]
            chosen = [p for p in arm.paragraphs if p.subject == "질문 자료" and p.text.startswith("선택지 3:")]
            original = original_order(arm, [*cited, *chosen, source])
            transformed = replace_paragraph(original, replace(source, text=changed))
            for kind, paragraphs in (("짧은원본", original), ("불변", transformed)):
                trial = Trial(f"LTM__{kind}", role, paragraphs, arm.question, ACCEPT)
                jobs.append((trial, make_job(iid, trial, instructions)))
            full, prior_partial, recent_partial = original_values
            math.append({"role": role, "source_id": source.iid, "won": original_values,
                         "thousand_won": list(THOUSAND_FROM_WON.findall(changed)),
                         "ltm_won": full - prior_partial + recent_partial,
                         "same_other_text": True, "citation_paragraphs_retained": list(arm.cited)})
        if math[0]["won"] != math[1]["won"]:
            raise ValueError(f"A0 and C2 disagree on the original LTM figures: {folder}")
        planned.append((folder, iid, True, jobs))
        audit.append({
            "폴더": folder, "item_id": iid, "rule": "LTM_금액단위_불변",
            "verified_arithmetic": math,
            "trials": [{"condition": job.name, "wire_sha256": sha256(job.request),
                        "source_ids": sorted(job.citations), "expected": sorted(trial.expected)}
                       for trial, job in jobs],
        })
    return planned, audit


def data_cells(paragraph):
    text = paragraph.text.strip()
    return [cell.strip() for cell in text.strip("|").split("|")] if text.startswith("|") and text.endswith("|") else []


def independent_business_rows(arm):
    """Find interchangeable independent product/revenue rows under the candidate's existing table header."""
    tables = {}
    for index, header in enumerate(arm.paragraphs[:-2]):
        if not is_source(header, arm.comparison_target):
            continue
        columns = data_cells(header)
        header_label = information(header.text)
        if not columns or not any(word in header_label for word in ("부문", "품목", "제품", "서비스", "사업영역")):
            continue
        if information(columns[0]) not in {
            "구분", "사업", "사업부문", "사업별", "사업영역", "사업구분", "매출구분", "매출유형",
            "부문", "품목", "품명", "제품", "제품명", "서비스", "서비스명", "분류",
        }:
            continue
        if not any(word in header_label for word in ("매출", "비중", "주요제품", "사업유형", "제품명")):
            continue
        if re.search(r"\d{4}년.{0,10}\d{4}년|전기|당기", header.text) and "매출" not in header.text:
            continue
        rows = []
        row_labels = set()
        for p in arm.paragraphs[index + 1:]:
            cells = data_cells(p)
            if p.subject != header.subject or not cells:
                break
            if all(re.fullmatch(r"[:\s-]+", cell or " ") for cell in cells):
                continue
            first = cells[0]
            if len(cells) != len(columns) or not first or not re.search(r"[가-힣A-Za-z]", first):
                break
            if re.search(r"합계|소계|총계|전사|계속|^계$|^구분$|^분류$|^단위$|^주[\d)]|20\d\d\s*년", information(first)):
                break
            if not any(re.search(r"[\d%]", cell) for cell in cells[1:]):
                continue
            label = information(first)
            if label in row_labels:
                break
            rows.append((label, p))
            row_labels.add(label)
        for a, b in itertools.combinations(rows[:8], 2):
            row_key = header_label, information(a[1].text), information(b[1].text)
            units = tuple(p for p in arm.paragraphs[max(index - 2, 0):index]
                          if p.subject == header.subject and "단위" in p.text)
            tables[row_key] = (header, a[1], b[1], *units)
    return tables


def exact_money_shift(paragraph):
    units = {"원": ("천원", 1000), "천원": ("백만원", 1000),
             "백만원": ("천원", Decimal("0.001")), "억원": ("백만원", Decimal("0.01"))}
    for match in EXPLICIT_MONEY.finditer(paragraph.text):
        if re.search(r"[\d,]\s*[~∼～-]\s*$", paragraph.text[max(0, match.start() - 20):match.start()]):
            continue
        number, spacing, unit = match.groups()
        target, denominator = units[unit]
        before = Decimal(number.replace(",", ""))
        after = before / denominator
        changed = f"{after.normalize():f}{spacing}{target}"
        if after * denominator != before:
            raise ValueError(f"Money invariance changed the amount: {paragraph.iid}")
        start, end = match.span()
        text = paragraph.text[:start] + changed + paragraph.text[end:]
        return replace(paragraph, text=text), {"before": match.group(), "after": changed, "same_amount_in_won": True}
    return None


def common_p_amounts(arms):
    paragraphs = {}
    for role, arm in arms.items():
        paragraphs[role] = {}
        for p in arm.paragraphs:
            if p.subject != arm.comparison_target and p.iid not in arm.cited:
                continue
            if (p.iid not in arm.cited and not any(word in p.text for word in ("매출", "가격", "판매", "주요 제품"))):
                continue
            shifted = exact_money_shift(p)
            if shifted:
                paragraphs[role][information(p.text)] = p, shifted
    shared = paragraphs["A0"].keys() & paragraphs["C2"].keys()
    if not shared:
        return None
    best = min(shared, key=lambda key: (
        -sum(paragraphs[role][key][0].iid in arms[role].cited for role in ROLES),
        paragraphs["A0"][key][0].iid,
        key,
    ))
    return {role: paragraphs[role][best] for role in ROLES}


def p_invariance_plan(dataset, report, result_set, analyzer):
    path = report / "checks/main_shake_plan.json"
    original = read_json(path)
    if original["result_set"] != result_set:
        raise ValueError("P invariance supplement must use the frozen main result set")
    results = report / "results" / result_set
    instructions = marked_section(read_text(dataset / "실행_지시문.md"), "## 1.")
    planned, audit = [], []
    for item in original["items"]:
        folder, iid = item["폴더"], item["item_id"]
        if not iid.endswith(("-FIT", "-REQ")):
            continue
        if any(trial["condition"].endswith("_불변_A0") for trial in item["trials"]):
            audit.append({"폴더": folder, "item_id": iid, "status": "기존 A0 불변 설계", "trials": []})
            continue
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        suffix = iid.rsplit("-", 2)[1]
        candidate = next(p for p in key["pool"] if p["label"].rsplit(" ", 1)[-1] == suffix)
        arms = load_arms(dataset, report, results, folder, iid, key, analyzer, candidate)
        tables = {role: independent_business_rows(arm) for role, arm in arms.items()}
        shared_tables = tables["A0"].keys() & tables["C2"].keys()
        selected_table = min(shared_tables, key=lambda idx: (
            -sum(p.iid in arms[role].cited for role in ROLES for p in tables[role][idx]),
            tuple(p.iid for p in tables["A0"][idx]),
        )) if shared_tables else None
        money = common_p_amounts(arms) if not selected_table else None
        jobs, provenance = [], {}
        for role, arm in arms.items():
            cited = [p for p in arm.paragraphs if p.iid in arm.cited]
            role_money = money[role] if money else None
            if not selected_table and not role_money and role == "A0":
                located = next(((p, v) for p in cited if (v := exact_money_shift(p))), None)
                role_money = located
            if selected_table:
                header, first, second, *units = tables[role][selected_table]
                base = original_order(arm, [*cited, header, first, second, *units])
                adjusted = [
                    second if p.iid == first.iid else first if p.iid == second.iid else p
                    for p in base
                ]
                if set(base) != set(adjusted) or adjusted.index(header) != base.index(header):
                    raise ValueError(f"Row invariance changed the source facts or heading: {folder}/{iid}/{role}")
                provenance[role] = {"table_header": header.iid, "swapped_independent_rows": [first.iid, second.iid],
                                    "unit_paragraphs_retained": [p.iid for p in units]}
            elif role_money:
                source, (changed, proof) = role_money
                base = original_order(arm, [*cited, source])
                adjusted = replace_paragraph(base, changed)
                provenance[role] = {"source_id": source.iid, **proof}
            else:
                continue
            question = {**arm.question, "질문": arm.question["질문"].replace("자료 3절", "자료")}
            for kind, paragraphs in (("짧은원본", base), ("불변", adjusted)):
                trial = Trial(f"P_WON__{kind}", role, paragraphs, question, ACCEPT)
                jobs.append((trial, make_job(iid, trial, instructions)))
        audit.append({
            "폴더": folder, "item_id": iid,
            "status": "추가 불변 설계" if jobs else "공통 독립 행 또는 명시 금액으로 불변 변화 만들 수 없음",
            "source_proof": provenance,
            "trials": [{"condition": job.name, "wire_sha256": sha256(job.request),
                        "source_ids": sorted(job.citations), "expected": sorted(trial.expected)}
                       for trial, job in jobs],
        })
        if jobs:
            planned.append((folder, iid, False, jobs))
    return planned, audit


def result_for(results, folder, iid, analyzer, trial, job):
    filename = results / folder / f"{job.name}.jsonl"
    response = analyzer.read_response(filename, job.ids, job.citations)
    row = response.rows.get(iid, {})
    verdict = row.get("판정")
    citations_valid = not response.invalid_citations
    reproduces = variant_kind(trial) != "짧은원본" or bool(row.get("인용"))
    return {
        "role": trial.arm,
        "variant": trial.name,
        "verdict": verdict,
        "executed": response.complete,
        "valid": response.complete and citations_valid,
        "pass": response.complete and citations_valid and reproduces and verdict in trial.expected,
    }


def execute(dataset, report, result_set, plans, analyzer, workers, supplement=None):
    sys.path.insert(0, str(REPO / "ipo_agent_eval"))
    from scripts.a1_main_terra import Transport

    transport, halted = Transport(), Event()
    limiter = SharedRateControl(rate_control_path(report))
    results = report / "results" / result_set

    def execute_item(spec):
        folder, iid, full_design, jobs = spec
        dest = results / folder
        runtime = report / "runs" / f"{result_set}_shake" / folder
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")

        def run(trial_job):
            trial, job = trial_job
            try:
                call_job(job, folder, dest, runtime, analyzer, key, transport, halted,
                         recover_transient=True, rate_control=limiter)
            except ValueError as error:
                return {"role": trial.arm, "variant": trial.name, "executed": False, "valid": False,
                        "pass": False, "error": str(error)}
            return result_for(results, folder, iid, analyzer, trial, job)

        panel = jobs[0][0].name.split("__", 1)[0] if supplement else "일반"
        identity = {"폴더": folder, "item_id": iid, "full_design": full_design, "panel": panel}
        controls = [run(job) for job in jobs if variant_kind(job[0]) == "짧은원본"]
        if any(not outcome["pass"] for outcome in controls):
            return {**identity, "baseline_pass": False, "controls": controls, "variants": []}
        variants = [job for job in jobs if variant_kind(job[0]) != "짧은원본"]
        random.Random(f"20261127-shake/{result_set}/{folder}/{iid}").shuffle(variants)
        outcomes = [run(job) for job in variants]
        return {**identity, "baseline_pass": True, "controls": controls, "variants": outcomes}

    suffix = f"_{supplement}" if supplement else ""
    lock_path = report / "runs" / f"{result_set}_shake{suffix}.lock.sqlite3"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock_path, timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            work = [pool.submit(execute_item, spec) for spec in plans]
            outcomes = [task.result() for task in as_completed(work)]
    return sorted(outcomes, key=lambda row: (row["폴더"], row["item_id"], row["panel"]))


def bootstrap(outcomes):
    groups = defaultdict(list)
    for row, passed in outcomes:
        groups[row["폴더"]].append(passed)
    if len(groups) < 2:
        return None
    rng = random.Random(20261127)
    stats = [(sum(values), len(values)) for values in groups.values()]
    draws = []
    for _ in range(10_000):
        sample = rng.choices(stats, k=len(stats))
        draws.append(sum(passed for passed, _ in sample) / sum(total for _, total in sample))
    draws.sort()
    return [draws[250], draws[9749]]


def variant_counts(panels):
    valid = defaultdict(set)
    failures = defaultdict(set)
    role_checks = Counter()
    for row in panels:
        iid = row["폴더"], row["item_id"]
        for response in row["variants"]:
            if not response["valid"]:
                continue
            variant = response["variant"].split("__", 1)[-1]
            role_checks[(variant, response["role"])] += 1
            valid[variant].add(iid)
            if not response["pass"]:
                failures[variant].add(iid)
    return [
        {
            "variant": variant,
            "items_checked": len(valid[variant]),
            "items_violated": len(failures[variant]),
            "valid_role_panels": {role: role_checks[variant, role] for role in ROLES},
        }
        for variant in ("불변", "문턱_안쪽", "문턱_바깥쪽", "방향")
    ]


def summarize(stage, report, plan_info, outcomes, threshold, supplement=None, check_stage=None):
    eligible = [row for row in outcomes if row["baseline_pass"]]
    failed_conditions = [
        (row["폴더"], row["item_id"], result["variant"], result["role"])
        for row in outcomes for field in ("controls", "variants") for result in row[field]
        if not result["valid"]
    ]
    unfinished_conditions = [
        (row["폴더"], row["item_id"], result["variant"], result["role"])
        for row in outcomes for field in ("controls", "variants") for result in row[field]
        if not result["executed"]
    ]
    assessed = [(row, all(result["pass"] for result in row["variants"])) for row in eligible]
    valid_assessments = [
        (row, passed) for row, passed in assessed if all(result["valid"] for result in row["variants"])
    ]
    full_assessments = [(row, passed) for row, passed in valid_assessments if row["full_design"]]
    counts = Counter()
    for row, _ in valid_assessments:
        violations = defaultdict(list)
        for variant in row["variants"]:
            if not variant["pass"]:
                violations[variant["variant"]].append(variant["role"])
        for variant, roles in violations.items():
            counts[(variant, "/".join(sorted(roles)))] += 1
    rate = None
    passed = sum(passed for _, passed in full_assessments)
    if len(full_assessments) >= threshold:
        rate = {"passed": passed, "total": len(full_assessments), "rate": passed / len(full_assessments),
                "company_bootstrap_95": bootstrap(full_assessments)}
    inner = [
        result for row, _ in valid_assessments for result in row["variants"]
        if result["variant"].split("__", 1)[-1] == "문턱_안쪽"
    ]
    review = {
        "completed": len(outcomes) == plan_info["eligible"] and not unfinished_conditions,
        "stage": stage,
        "result_set": plan_info["result_set"],
        "reviewed_at_utc": datetime.now(UTC).isoformat(),
        "plan_sha256": sha256(json_bytes(plan_info)),
        "strong_acceptance": plan_info["total_strong_acceptance"],
        "eligible": plan_info["eligible"],
        "ineligible": plan_info["total_strong_acceptance"] - plan_info["eligible"],
        "short_baseline_reproduced": len(eligible),
        "assessed": len(full_assessments),
        "fully_assessed_passed": passed,
        "partially_assessed": len(valid_assessments) - len(full_assessments),
        "items_with_variant_calls": len({(row["폴더"], row["item_id"]) for row in outcomes if row["variants"]}),
        "too_small_for_rate": len(full_assessments) < threshold,
        "rate": rate,
        "violations": [{"variant": variant, "role": role, "count": count} for (variant, role), count in sorted(counts.items())],
        "inside_control": {"assessed": len(inner), "changed": sum(not result["pass"] for result in inner)},
        "variant_counts": variant_counts(outcomes),
        "invalid_or_missing_conditions": failed_conditions,
        "outcomes": outcomes,
    }
    suffix = f"_{supplement}" if supplement else ""
    path = report / "checks" / f"{check_stage or stage}_shake{suffix}_review.json"
    path.write_bytes(json_bytes(review))
    print(
        f"{stage} · 강한 수용 합의 {review['strong_acceptance']} · 설계 확정 {review['eligible']} · "
        f"짧은 원본 재현 {review['short_baseline_reproduced']} · 전체 평가 {review['assessed']} · "
        f"부분 평가 {review['partially_assessed']} · "
        f"검토 완료 {review['completed']}",
        flush=True,
    )
    return review["completed"]


def combine_reviews(stage, report, threshold, check_stage, gate_path):
    checks = report / "checks"
    canonical = checks / f"{check_stage}_shake_review.json"
    base_path = checks / f"{check_stage}_shake_base_review.json"
    numeric_path = checks / f"{check_stage}_shake_numeric_review.json"
    if not base_path.is_file():
        write_frozen(base_path, canonical.read_bytes())
    review_paths = [base_path, numeric_path]
    plan_suffixes = ["", "_numeric"]
    if stage == "main":
        for supplemental in ("ltm", "p_won"):
            path = checks / f"{check_stage}_shake_{supplemental}_review.json"
            if path.is_file():
                review_paths.append(path)
                plan_suffixes.append(f"_{supplemental}")
    reviews = [read_json(path) for path in review_paths]
    base = reviews[0]
    if len({review["result_set"] for review in reviews}) != 1:
        raise ValueError("Base and numeric reviews use different result sets")
    panels = [item for review in reviews for item in review["outcomes"]]
    grouped = defaultdict(list)
    for row in panels:
        grouped[(row["폴더"], row["item_id"])].append(row)
    complete_counts, partial, any_original = [], 0, 0
    violations = Counter()
    for rows in grouped.values():
        any_original += any(row["baseline_pass"] for row in rows)
        assessed = [
            row for row in rows if row["baseline_pass"] and row["variants"]
            and all(result["valid"] for result in row["variants"])
        ]
        failed_variants = defaultdict(set)
        for row in assessed:
            for result in row["variants"]:
                if not result["pass"]:
                    failed_variants[result["variant"].split("__", 1)[-1]].add(result["role"])
        for variant, failed_roles in failed_variants.items():
            violations[(variant, "/".join(sorted(failed_roles)))] += 1
        full_designs = [row for row in rows if row["full_design"]]
        if full_designs and all(row in assessed for row in full_designs):
            complete_counts.append((
                rows[0], all(result["pass"] for row in rows for result in row["variants"] if result["valid"]),
            ))
        elif assessed:
            partial += 1
    rate = None
    passed = sum(passed for _, passed in complete_counts)
    if len(complete_counts) >= threshold:
        rate = {"passed": passed, "total": len(complete_counts), "rate": passed / len(complete_counts),
                "company_bootstrap_95": bootstrap(complete_counts)}
    main_statistics = {}
    if stage == "main":
        total = base["strong_acceptance"]
        confirmed_failures = {
            (row["폴더"], row["item_id"]) for row in panels for result in row["variants"]
            if result["valid"] and not result["pass"]
        }
        confirmed_passes = {
            (row["폴더"], row["item_id"]) for row, full_passed in complete_counts
            if full_passed and (row["폴더"], row["item_id"]) not in confirmed_failures
        }
        pass_count = len(confirmed_passes)
        failures = len(confirmed_failures)
        unresolved = total - pass_count - failures
        can_report = total >= threshold
        conditional = None
        if can_report and complete_counts:
            interval = bootstrap(complete_counts)
            conditional = {
                "passed": passed,
                "total": len(complete_counts),
                "rate": passed / len(complete_counts),
                "company_bootstrap_95": interval,
                "bootstrap_note": "완전 평가 기업이 2곳 미만" if interval is None else None,
                "scope": "적용할 모든 변형을 유효하게 평가한 고유 문항",
            }
        main_statistics = {
            "population_counts": {
                "total_strong_acceptance": total,
                "pass_confirmed": pass_count,
                "failure_confirmed": failures,
                "undetermined": unresolved,
            },
            "possible_population_pass_rate": [pass_count / total, (total - failures) / total] if can_report else None,
            "population_pass_rate": pass_count / total if can_report and unresolved == 0 else None,
            "conditional_pass_rate": conditional,
        }
        rate = conditional
    combined = {
        "completed": all(review["completed"] for review in reviews),
        "stage": stage,
        "result_set": base["result_set"],
        "reviewed_at_utc": datetime.now(UTC).isoformat(),
        "component_reviews": {
            path.name: sha256(path.read_bytes()) for path in review_paths
        },
        "gate_sha256": sha256(gate_path.read_bytes()),
        "frozen_plan_sha256": {
            f"{check_stage}_shake{suffix}_plan.json": sha256(
                (checks / f"{check_stage}_shake{suffix}_plan.json").read_bytes()
            )
            for suffix in plan_suffixes
        },
        "strong_acceptance": base["strong_acceptance"],
        "eligible": len(grouped),
        "ineligible": base["strong_acceptance"] - len(grouped),
        "short_baseline_reproduced": any_original,
        "assessed": len(complete_counts),
        "fully_assessed_passed": passed,
        "partially_assessed": partial,
        "items_with_variant_calls": sum(any(row["variants"] for row in rows) for rows in grouped.values()),
        "too_small_for_rate": (base["strong_acceptance"] if stage == "main" else len(complete_counts)) < threshold,
        "rate": rate,
        "violations": [
            {"variant": variant, "role": role, "count": count}
            for (variant, role), count in sorted(violations.items())
        ],
        "inside_control": {
            field: sum(review["inside_control"][field] for review in reviews)
            for field in ("assessed", "changed")
        },
        "variant_counts": variant_counts(panels),
        "invalid_or_missing_conditions": [
            issue for review in reviews for issue in review["invalid_or_missing_conditions"]
        ],
        "outcomes": panels,
        **main_statistics,
    }
    canonical.write_bytes(json_bytes(combined))
    print(
        f"{stage} · 강한 수용 합의 {combined['strong_acceptance']} · 설계 확정 {combined['eligible']} · "
        f"짧은 원본 재현 {combined['short_baseline_reproduced']} · 전체 평가 {combined['assessed']} · "
        f"부분 평가 {combined['partially_assessed']} · 검토 완료 {combined['completed']}",
        flush=True,
    )
    return combined["completed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("pilot", "main"), required=True)
    parser.add_argument("--mode", choices=("plan", "live", "combine"), default="plan")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--workers", type=int, default=6)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--numeric", action="store_true", help="Run neutral numeric extracts approved for this stage")
    mode.add_argument("--ltm", action="store_true", help="Run a unit-preserving LTM invariance supplement")
    mode.add_argument("--p-won", action="store_true", help="Run verified currency and table-order controls for P items")
    parser.add_argument("--result-set", choices=("pilot", "pilot_masked", "main", "main_masked"))
    parser.add_argument("--gate-path", type=Path, help="Read a specific approved pilot response gate")
    args = parser.parse_args()
    if not 1 <= args.workers <= 24:
        parser.error("--workers must be between 1 and 24")
    sys.stdout.reconfigure(encoding="utf-8")
    gate_name = "pilot_original_gate.json" if args.stage == "main" else "pilot_gate.json"
    gate_path = args.gate_path or args.report / "checks" / gate_name
    gate = read_json(gate_path)
    if not gate["ready_for_main"]:
        raise ValueError("Pilot response gates must pass before assessing shakes")
    registration = read_json(args.report / "checks/preregistration.json")
    analyzer = load_analyzer(args.dataset)
    pilot_results = gate.get("result_set", "pilot")
    if pilot_results not in {"pilot", "pilot_masked"}:
        raise ValueError("Unsupported pilot result set")
    if args.stage == "main" and not args.result_set:
        parser.error("Select the main result set independently with --result-set")
    result_set = args.result_set or pilot_results
    if result_set.split("_", 1)[0] != args.stage or (args.stage == "pilot" and result_set != pilot_results):
        parser.error("The selected result set does not match the stage and its approved gate")
    check_stage = "pilot_original" if result_set == "pilot" else args.stage
    mask_overlay = result_set.endswith("_masked")
    if pilot_results == "pilot":
        verify_original_gate(args.report, gate)
    authorize(args.report, args.stage, gate["baseline"], args.dataset, analyzer, mask_overlay)
    threshold = registration["scope_settings"]["probe_min_n_for_rate"]
    if args.mode == "combine":
        return int(not combine_reviews(args.stage, args.report, threshold, check_stage, gate_path))
    supplement = "numeric" if args.numeric else "ltm" if args.ltm else "p_won" if args.p_won else None
    if supplement:
        if args.numeric:
            planned, audit = neutral_thresholds(args.dataset, args.report, result_set, analyzer, registration)
        elif args.ltm:
            if args.stage != "main":
                parser.error("LTM supplements are only planned for the main sample")
            planned, audit = ltm_unit_plan(args.dataset, args.report, result_set, analyzer)
        else:
            if args.stage != "main":
                parser.error("P invariance supplements are only planned for the main sample")
            planned, audit = p_invariance_plan(args.dataset, args.report, result_set, analyzer)
        plan_path = args.report / "checks" / f"{check_stage}_shake_{supplement}_plan.json"
        previous = read_json(plan_path) if plan_path.is_file() else {}
        info = {
            "stage": args.stage,
            "result_set": result_set,
            "planned_at_utc": previous.get("planned_at_utc", datetime.now(UTC).isoformat()),
            "total_strong_acceptance": len(audit),
            "eligible": len(planned),
            "items": audit,
        }
        if args.stage == "main" and args.numeric:
            checks = args.report / "checks"
            info["source_catalog_sha256"] = sha256((checks / "main_shake_numeric_sources.json").read_bytes())
            info["coverage_audit_sha256"] = sha256((checks / "main_shake_numeric_coverage.json").read_bytes())
        write_frozen(plan_path, json_bytes(info))
    else:
        planned, info = plan(args.dataset, args.report, args.stage, result_set, analyzer, registration, check_stage)
    if args.mode == "plan":
        print(f"{args.stage}: {info['eligible']}/{info['total_strong_acceptance']} eligible")
        return 0
    outcomes = execute(args.dataset, args.report, result_set, planned, analyzer, args.workers, supplement) if planned else []
    return int(not summarize(args.stage, args.report, info, outcomes, threshold, supplement, check_stage))


if __name__ == "__main__":
    raise SystemExit(main())
