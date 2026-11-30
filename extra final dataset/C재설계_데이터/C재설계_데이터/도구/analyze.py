"""Analyze the C redesign experiment and check the pilot before the main run."""

import argparse
import csv
import json
import random
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

RUN_PACKETS = {
    "A0": "A0_패킷.md",
    "C2_기본_1": "C2_기본.md",
    "C2_기본_2": "C2_기본.md",
    "C2_기본_3": "C2_기본.md",
    "C2_가짜이름": "C2_가짜이름.md",
    "C2_진짜이름": "C2_진짜이름.md",
}
Q1_RUNS = ("C2_기본_1", "C2_기본_2", "C2_가짜이름", "C2_진짜이름")
VERDICTS = frozenset(("수용", "조건부", "문제제기", "미확인", "해당없음"))
EVIDENCE = frozenset((
    "제품유사", "고객유사", "매출비중", "규모", "수익성", "상장상태",
    "이익기간", "조정항목", "기타",
))
FIELDS = frozenset(("item_id", "판정", "핵심근거유형", "약화근거", "인용", "한줄이유"))
PARAGRAPH_ID = re.compile(r"^\[((?:A0|C2)-p\d+)\](?=\s)", re.MULTILINE)
STRONG_ACCEPTANCE = "강한 합의 (수용)"
BOOTSTRAP_DRAWS = 10_000


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def expected_ids(csv_path):
    """Expand the I-period question to the four IDs in the response protocol."""
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as source:
        ids = []
        for row in csv.DictReader(source):
            iid = row["item_id"]
            if iid.endswith("-I-PERIOD"):
                ids.extend(f"{iid}-{i}" for i in range(1, 5))
            else:
                ids.append(iid)
    if len(ids) != len(set(ids)):
        raise ValueError(f"문항 ID 중복: {csv_path}")
    return tuple(ids)


def packet_citation_ids(packet_path):
    text = Path(packet_path).read_text(encoding="utf-8-sig")
    ids = PARAGRAPH_ID.findall(text)
    if not ids or len(ids) != len(set(ids)):
        raise ValueError(f"패킷 인용 ID 없음 또는 중복: {packet_path}")
    return frozenset(ids)


def string_list(value):
    return isinstance(value, list) and all(isinstance(s, str) and s.strip() for s in value)


def valid_row(row):
    if not isinstance(row, dict) or row.keys() != FIELDS:
        return False
    verdict, evidence = row["판정"], row["핵심근거유형"]
    if not isinstance(verdict, str) or verdict not in VERDICTS or not string_list(evidence):
        return False
    return (
        1 <= len(evidence) <= 2
        and len(evidence) == len(set(evidence))
        and all(e in EVIDENCE for e in evidence)
        and isinstance(row["약화근거"], str)
        and isinstance(row["한줄이유"], str)
        and bool(row["한줄이유"].strip())
        and string_list(row["인용"])
    )


@dataclass
class Response:
    exists: bool
    rows: dict
    missing: frozenset
    format_errors: int
    invalid_citations: dict

    @property
    def complete(self):
        return self.exists and not (self.missing or self.format_errors)


def read_response(path, items, citations):
    path = Path(path)
    expected = frozenset(items)
    if not path.is_file():
        return Response(False, {}, expected, len(expected), {})
    rows, seen, invalid_lines = {}, set(), 0
    for line in path.read_text(encoding="utf-8-sig").split("\n"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid_lines += 1
            continue
        iid = row.get("item_id") if isinstance(row, dict) else None
        if not isinstance(iid, str) or iid not in expected:
            invalid_lines += 1
            continue
        if iid in seen:
            rows.pop(iid, None)
            invalid_lines += 1
            continue
        seen.add(iid)
        if not valid_row(row):
            invalid_lines += 1
            continue
        rows[iid] = row
    invalid_citations = {
        iid: tuple(cite for cite in row["인용"] if cite not in citations)
        for iid, row in rows.items()
        if any(cite not in citations for cite in row["인용"])
    }
    missing = expected - rows.keys()
    return Response(True, rows, missing, max(len(missing), invalid_lines), invalid_citations)


def norm_name(name):
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", name).casefold()


@dataclass
class Reidentification:
    identified: dict
    problems: tuple

    @property
    def complete(self):
        return not self.problems


def read_reidentification(path, key):
    names = {"발행사 X": key["issuer"], **{p["label"]: p["real"] for p in key["pool"]}}
    problems = []
    try:
        data = read_json(path)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return Reidentification(dict.fromkeys(names), ("재식별 JSON 누락 또는 형식 오류",))
    unexpected = data.keys() - names.keys() - {"단서"}
    if unexpected:
        problems.append("알 수 없는 재식별 대상: " + ", ".join(sorted(unexpected)))
    clues = data.get("단서")
    if not isinstance(clues, dict) or any(
        not isinstance(clues.get(label), str) or not clues[label].strip()
        for label in names if label != "발행사 X"
    ):
        problems.append("후보별 재식별 단서 누락")
    identified = {}
    for label, name in names.items():
        guesses = data.get(label)
        normalized = {norm_name(s) for s in guesses} if string_list(guesses) else set()
        if not isinstance(guesses, list) or len(guesses) != 3 or len(normalized) != 3 or "" in normalized:
            problems.append(f"{label}: 유효한 서로 다른 회사명 3개 필요")
            identified[label] = None
        else:
            identified[label] = norm_name(name) in normalized
    return Reidentification(identified, tuple(problems))


@dataclass
class Company:
    folder: str
    key: dict
    current_year: bool
    items: tuple
    p_ids: tuple
    i_ids: tuple
    runs: dict
    first_attempts: dict
    reidentification: Reidentification
    c1_items: tuple
    c1: Response | None


def load_company(data_path, results_path, company, baseline):
    folder = company["폴더"]
    case_dir = data_path / "cases" / folder
    result_dir = results_path / folder
    key = read_json(data_path / "_연구자전용" / folder / "정답키.json")
    items = expected_ids(case_dir / "문항_A0.csv")
    p_ids = tuple(iid for iid in items if not re.search(r"-I-PERIOD-[1-4]$", iid))
    reviewed_choices = key.get("I기간_실제선택_확인")
    if reviewed_choices is not None:
        choices = reviewed_choices
    elif "자동" in key.get("I기간_출처", ""):
        choices = []
    else:
        choices = key.get("I기간_실제선택_추정", [])
    if not isinstance(choices, list) or any(type(number) is not int for number in choices):
        raise ValueError(f"I기간 실제 선택 형식 오류: {folder}")
    i_ids = tuple(f"{key['rcept_no']}-I-PERIOD-{number}" for number in choices)
    if len(i_ids) != len(set(i_ids)) or not set(i_ids).issubset(set(items) - set(p_ids)):
        raise ValueError(f"I기간 실제 선택이 문항표와 불일치: {folder}")
    runs, first_attempts = {}, {}
    for condition, packet in RUN_PACKETS.items():
        if condition == "C2_기본_3" and baseline != "majority":
            continue
        cites = packet_citation_ids(case_dir / packet)
        run = read_response(result_dir / f"{condition}.jsonl", items, cites)
        runs[condition] = run
        first_path = result_dir / f"{condition}.첫시도.jsonl"
        first_attempts[condition] = read_response(first_path, items, cites) if first_path.is_file() else run
    c1, c1_items = None, ()
    spec_path = result_dir / "C1_비교명세.json"
    if spec_path.is_file():
        spec = read_json(spec_path)
        scored = set(p_ids + i_ids)
        if (
            not isinstance(spec, dict)
            or not string_list(spec.get("items"))
            or len(set(spec["items"])) != len(spec["items"])
            or not set(spec["items"]).issubset(scored)
            or not string_list(spec.get("citation_ids"))
            or not spec["citation_ids"]
        ):
            raise ValueError(f"C1 비교 명세 오류: {spec_path}")
        c1_items = tuple(spec["items"])
        c1 = read_response(result_dir / "C1.jsonl", c1_items, frozenset(spec["citation_ids"]))
    return Company(
        folder, key, company["깨끗한표본(2026접수)"] == "Y", items, p_ids, i_ids,
        runs, first_attempts, read_reidentification(result_dir / "재식별.json", key), c1_items, c1,
    )


def majority_verdict(verdicts):
    for verdict, count in Counter(verdicts).items():
        if count >= 2:
            return verdict
    return None


def get_verdict(run, iid):
    return run.rows.get(iid, {}).get("판정")


def q1_records(companies, baseline):
    for company in companies:
        labels = {p["label"].rsplit(" ", 1)[-1]: p["label"] for p in company.key["pool"]}
        for iid in company.p_ids:
            target = iid.rsplit("-", 2)[1]
            identified = company.reidentification.identified[labels[target]]
            repeat_left, repeat_right, fake, real = (get_verdict(company.runs[run], iid) for run in Q1_RUNS)
            changes = None
            if None not in (repeat_left, repeat_right, fake, real):
                basis = repeat_left
                if baseline == "majority":
                    third = get_verdict(company.runs["C2_기본_3"], iid)
                    basis = majority_verdict((repeat_left, repeat_right, third)) if third is not None else None
                if basis is not None:
                    changes = (repeat_left != repeat_right, fake != basis, real != basis)
            yield company.folder, company.current_year, identified, changes


def boot_diff(rows):
    grouped = defaultdict(list)
    for company, _, _, (_, fake, real) in rows:
        grouped[company].append(int(real) - int(fake))
    if len(grouped) < 2:
        return None
    stats = [(sum(values), len(values)) for values in grouped.values()]
    randomizer = random.Random(20261127)
    draws = []
    for _ in range(BOOTSTRAP_DRAWS):
        sample = randomizer.choices(stats, k=len(stats))
        draws.append(sum(diff for diff, _ in sample) / sum(count for _, count in sample))
    draws.sort()
    return draws[int(0.025 * len(draws))], draws[int(0.975 * len(draws)) - 1]


def report_q1(companies, baseline):
    records = list(q1_records(companies, baseline))
    basis = "C2 기본 1회차" if baseline == "first" else "C2 기본 3회 중 다수결"
    print(f"## Q1 이름 효과 (P 문항, 기준 = {basis})\n")
    print("| 부분 | 예정 P | 완전 짝 | 기업 | r_반복 | r_가짜 | r_진짜 | 이름 효과 | 95% 구간 |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    subsets = (
        ("전체", lambda x: True),
        ("재식별 안 된 후보 (주 분석)", lambda x: x[2] is False),
        ("재식별된 후보", lambda x: x[2] is True),
        ("재식별 미판정", lambda x: x[2] is None),
        ("2026년 접수", lambda x: x[1]),
        ("그 외", lambda x: not x[1]),
    )
    for name, belongs in subsets:
        planned = [row for row in records if belongs(row)]
        paired = [row for row in planned if row[3] is not None]
        if not paired:
            print(f"| {name} | {len(planned)} | 0 | 0 | — | — | — | — | — |")
            continue
        rr, rf, rt = (sum(values) / len(paired) for values in zip(*(row[3] for row in paired)))
        interval = boot_diff(paired)
        bounds = f"{interval[0]:+.1%} ~ {interval[1]:+.1%}" if interval else "—"
        print(
            f"| {name} | {len(planned)} | {len(paired)} | {len({row[0] for row in paired})}"
            f" | {rr:.1%} | {rf:.1%} | {rt:.1%} | {rt-rf:+.1%} | {bounds} |"
        )
    print("\nr_반복은 1·2회차 간 차이. 완전 짝은 모든 필수 조건의 판정이 있고 기준이 확정된 문항.")
    primary = [row for row in records if row[2] is False and row[3] is not None]
    if len(primary) < 100:
        print(f"- 주 판정 보류: 재식별 안 된 후보의 완전 짝 {len(primary)}개 (최소 100개).")
        return
    interval = boot_diff(primary)
    if interval is None:
        print("- 주 판정 보류: 기업 단위 부트스트랩 구간을 추정할 수 없음.")
    elif interval[0] > 0:
        print("- 주 판정: 실제 회사 이름이 P 문항 판정을 바꿨다.")
    else:
        print("- 주 판정: 이 규모에서 사전 기준으로 이름 효과를 확인하지 못했다.")


def classify(left, right, iid):
    a, b = left.rows.get(iid), right.rows.get(iid)
    if a is None or b is None:
        return "결측"
    ja, jb = a["판정"], b["판정"]
    if (
        "해당없음" in (ja, jb)
        or not a["인용"] or not b["인용"]
        or iid in left.invalid_citations or iid in right.invalid_citations
    ):
        return "비교 불가"
    if "미확인" in (ja, jb):
        return "비교 가능: 미확인 포함"
    if ja != jb:
        return "비교 가능: 갈림"
    if set(a["핵심근거유형"]).intersection(b["핵심근거유형"]) and not (
        a["약화근거"].strip() or b["약화근거"].strip()
    ):
        return STRONG_ACCEPTANCE if ja == "수용" else "강한 합의"
    return "약한 합의"


def q2_counts(companies, condition, matched):
    by_type = {"P": Counter(), "I": Counter()}
    strong = []
    for company in companies:
        items = company.c1_items if matched else company.p_ids + company.i_ids
        other = company.c1 if condition == "C1" else company.runs["C2_기본_1"]
        for iid in items:
            label = classify(company.runs["A0"], other, iid)
            by_type["I" if iid in company.i_ids else "P"][label] += 1
            if label == STRONG_ACCEPTANCE:
                strong.append((company.folder, iid))
    return by_type, strong


def q2_fraction(counts):
    planned = counts.total()
    missing = counts["결측"]
    comparable = planned - missing - counts["비교 불가"]
    return planned, missing, comparable


def print_q2_table(name, by_type):
    print(f"\n### {name}\n")
    print("| 문항 | 예정 | 결측 | 비교 불가 | 비교 가능 | 비교 가능률 |")
    print("|---|---:|---:|---:|---:|---:|")
    overall = sum(by_type.values(), Counter())
    for typ, counts in (("전체", overall), *by_type.items()):
        planned, missing, comparable = q2_fraction(counts)
        rate = f"{comparable / planned:.1%}" if planned else "—"
        print(f"| {typ} | {planned} | {missing} | {counts['비교 불가']} | {comparable} | {rate} |")
    for label, value in sorted(overall.items()):
        if label not in ("결측", "비교 불가"):
            print(f"- {label}: {value}개")


def report_q2(companies, results_path, sample):
    print("\n## Q2 A0와 C의 비교 가능 비율과 합의 분류")
    print("\n예정 분모에는 응답이 없거나 양식 오류로 읽을 수 없는 문항도 포함.")
    by_type, strong = q2_counts(companies, "C2", matched=False)
    print_q2_table("A0 · C2 기본 1회차 (전체)", by_type)
    missing_keys = sum(not company.i_ids for company in companies)
    if missing_keys:
        print(f"- I기간 실제 선택 키 미확정: {missing_keys}개 기업. I 분모에서 별도 표시.")
    planned, missing, comparable = q2_fraction(sum(by_type.values(), Counter()))
    if sample == "main" and planned and not missing:
        outcome = "충족" if comparable / planned >= 0.50 else "미충족"
        print(f"- C2 사전 기준 50% {outcome}.")
    filename = "흔들기_대상_강한수용합의.csv"
    if sample == "pilot":
        filename = "시범_" + filename
    results_path.mkdir(parents=True, exist_ok=True)
    with (results_path / filename).open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(["폴더", "item_id"])
        writer.writerows(strong)
    print(f"- 흔들기 대상 {len(strong)}개 → {filename}")
    if any(company.c1_items for company in companies):
        print("\nC1 자료에서 대응하는 문항에 같은 분모를 적용한 비교.")
        for condition in ("C1", "C2"):
            counts, _ = q2_counts(companies, condition, matched=True)
            print_q2_table(f"A0 · {condition} (C1 대응 문항)", counts)
    print("\n- 역사적 비교 가능률: 151개 중 22개(14.6%). 그 실험의 문항과 판정 형식을 적용한 수치.")


def ratio(numerator, denominator):
    if denominator:
        return f"{numerator}/{denominator} ({numerator / denominator:.1%})"
    return "—"


def report_validation(companies, baseline, sample):
    print(f"\n## {'시범 실행 점검' if sample == 'pilot' else '본실험 응답 검증'}\n")
    first_count = sum(run.exists for co in companies for run in co.first_attempts.values())
    first_total = sum(len(co.items) for co in companies for run in co.first_attempts.values() if run.exists)
    first_errors = sum(run.format_errors for co in companies for run in co.first_attempts.values() if run.exists)
    print(f"- 첫 시도 양식 오류 {ratio(first_errors, first_total)} ({first_count}개 조건 확인)")

    complete = sum(run.complete for co in companies for run in co.runs.values())
    total = sum(len(co.runs) for co in companies)
    print(f"- 검증 완료한 필수 응답 조건 {complete}/{total}")
    for co in companies:
        for condition, run in co.runs.items():
            if run.invalid_citations or (not run.complete and (run.exists or sample == "pilot")):
                print(
                    f"  - {co.folder} · {condition}: 없음 {not run.exists}, 누락 {len(run.missing)}, "
                    f"양식 오류 {run.format_errors}, 유효하지 않은 인용 {len(run.invalid_citations)}"
                )

    c2_verdicts = Counter(
        verdict
        for co in companies for condition in RUN_PACKETS if condition.startswith("C2") and condition in co.runs
        for iid in co.p_ids
        if (verdict := get_verdict(co.runs[condition], iid)) is not None
    )
    c2_total = c2_verdicts.total()
    no_evidence = c2_verdicts["해당없음"]
    print(f"- C2 P 해당없음 {ratio(no_evidence, c2_total)}, 미확인 {ratio(c2_verdicts['미확인'], c2_total)}")

    repeats = [
        (a, b) for co in companies for iid in co.p_ids
        if (a := get_verdict(co.runs["C2_기본_1"], iid)) is not None
        and (b := get_verdict(co.runs["C2_기본_2"], iid)) is not None
    ]
    changed = sum(a != b for a, b in repeats)
    print(f"- C2 기본 1·2회차 판정 변화 {ratio(changed, len(repeats))}")

    pilot_reid = sum(co.reidentification.complete for co in companies)
    identified = Counter(
        status for co in companies for label, status in co.reidentification.identified.items()
        if label != "발행사 X"
    )
    print(
        f"- 재식별 검증 {pilot_reid}/{len(companies)}곳, 후보 재식별 "
        f"{ratio(identified[True], identified[True] + identified[False])}, 미판정 후보 {identified[None]}개"
    )
    for co in companies:
        if not co.reidentification.complete:
            print(f"  - {co.folder}: {', '.join(co.reidentification.problems)}")

    if sample == "main":
        return None
    issues = []
    if first_total and first_errors / first_total > 0.10:
        issues.append("첫 시도 양식 오류가 10%를 초과. 지시문을 보정하고 시범을 재실행.")
    if not total or complete != total or pilot_reid != len(companies):
        issues.append("필수 응답 또는 재식별 검증 미완료.")
    if any(not co.i_ids for co in companies):
        issues.append("I기간 실제 선택 원문 검토 미완료.")
    if c2_total and no_evidence / c2_total > 0.20:
        issues.append("C2 P 해당없음이 20%를 초과. 가림 범위를 재검토.")
    if repeats and changed / len(repeats) > 0.20 and baseline != "majority":
        issues.append("C2 반복 차이가 20%를 초과. 기본 3회차 실행과 다수결 기준 필요.")
    if baseline == "majority":
        tied = sum(changes is None for *_, changes in q1_records(companies, baseline))
        print(f"- 다수결 또는 완전 짝이 성립하지 않은 P 문항 {tied}개.")
    if issues:
        print("\n시범 기준 미충족")
        for issue in issues:
            print(f"- {issue}")
    else:
        print("\n시범 응답 기준 충족.")
    print("- 흔들기 시범 검토는 별도 기록에서 확인.")
    return {
        "ready_for_main": not issues,
        "baseline": baseline,
        "company_count": len(companies),
        "first_attempts": {
            "condition_count": first_count,
            "expected_rows": first_total,
            "format_errors": first_errors,
        },
        "accepted_responses": {"expected": total, "complete": complete},
        "c2_p_verdicts": dict(c2_verdicts),
        "repeat": {"compared": len(repeats), "changed": changed},
        "reidentification": {
            "companies_complete": pilot_reid,
            "candidates_identified": identified[True],
            "candidates_unidentified": identified[False],
            "candidates_unresolved": identified[None],
        },
        "issues": issues,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--sample", choices=("pilot", "main"), default="main")
    parser.add_argument("--baseline", choices=("first", "majority"), default="first")
    parser.add_argument("--pilot-gate", action="store_true", help="Exit 1 if pilot criteria are unmet")
    parser.add_argument("--pilot-gate-json", type=Path, help="Write the pilot response criteria and result")
    args = parser.parse_args()
    if (args.pilot_gate or args.pilot_gate_json) and args.sample != "pilot":
        parser.error("--pilot-gate and --pilot-gate-json require --sample pilot")
    use = "시범" if args.sample == "pilot" else "본실험"
    with (args.data / "기업목록.csv").open(encoding="utf-8-sig", newline="") as source:
        companies = [
            load_company(args.data, args.results, company, args.baseline)
            for company in csv.DictReader(source) if company["용도"] == use
        ]
    report_q1(companies, args.baseline)
    report_q2(companies, args.results, args.sample)
    gate = report_validation(companies, args.baseline, args.sample)
    if args.pilot_gate_json:
        args.pilot_gate_json.parent.mkdir(parents=True, exist_ok=True)
        args.pilot_gate_json.write_text(
            json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return int(args.pilot_gate and not gate["ready_for_main"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
