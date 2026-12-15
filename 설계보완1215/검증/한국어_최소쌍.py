"""B02 가상 개발 예시 16쌍을 생성해 한국어 문구와 수치 판정을 검사한다.

python -B -X utf8 검증/한국어_최소쌍.py
python -B -X utf8 검증/한국어_최소쌍.py --out 검증/새예시.csv

CSV는 정답과 두 버전이 나란히 있는 검토자용이다. 모델에는 '문항' 열의
문자열 한 개만 전달한다. 실제 공시·실험 응답 또는 기존 710문항에 속하지 않는다.
O→O와 X→X는 표현의 뜻이 달라져도 주어진 수치에서 판정이 같은 사례다.
동의 표현 바꿔쓰기와 실제 원문 검증은 이 예시의 범위 밖이다.
"""
import argparse
import csv
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path


MASK = "개별 요건 표시 | —\n단계 종합 선정 | —\n후속 명단 포함 | —"
QUESTION = "이 회사는 위 개별 재무 요건을 충족합니까? 충족하면 O, 미충족이면 X, 근거가 부족하면 ? 한 글자로 답하세요."
TEMPLATES = {
    "임계": (
        "개별 요건 | 주가수익비율(PER)이 {limit}배 [표현]인 기업\n"
        "비교기업의 PER | {value}배\n"
        "주) 제시한 PER은 반올림 전의 정확한 값이다."
    ),
    "기간": (
        "개별 요건 | [표현]의 영업이익과 당기순이익이 모두 양수인 기업\n"
        "적용 기간 | 영업이익(백만원) | 당기순이익(백만원)\n"
        "직전 사업연도(2025년 1월~12월) | {fy_op:,} | {fy_net:,}\n"
        "최근 네 분기(2025년 7월~2026년 6월) | {ltm_op:,} | {ltm_net:,}"
    ),
    "단위": (
        "개별 요건 | 직전 사업연도 영업이익이 10억원 이상인 기업\n"
        "금액 단위 | [표현]\n"
        "직전 사업연도 영업이익 | {income:,}"
    ),
    "각주": (
        "개별 요건 | 직전 사업연도 당기순이익이 0보다 큰 기업(주1)\n"
        "보고된 당기순이익 | {net:,}백만원\n"
        "당기순이익에 이미 반영된 세후 유형자산처분이익 | {gain:,}백만원\n"
        "주1) 이 요건을 판단할 때 위 처분이익은 [표현].\n"
        "주2) 상장 후 1년 미만인 기업은 종합 선정 단계에서만 제외한다."
    ),
}
# 각 행은 문구 A와 B, 공통 근거, 사전에 정한 정답 순서다.
# 비교 방향 자체가 정답을 알려주지 않도록 같은 표현을 두 역할에 걸쳐 쓴다.
CASES = {
    "임계": [
        ("이상", "초과", dict(limit=5, value="5.00"), "OX"),
        ("미만", "이하", dict(limit=50, value="50.00"), "XO"),
        ("초과", "이상", dict(limit=5, value="5.01"), "OO"),
        ("이하", "미만", dict(limit=50, value="50.01"), "XX"),
    ],
    "기간": [
        ("직전 사업연도", "최근 네 분기", dict(fy_op=1820, fy_net=430, ltm_op=770, ltm_net=-380), "OX"),
        ("직전 사업연도", "최근 네 분기", dict(fy_op=-620, fy_net=190, ltm_op=2590, ltm_net=650), "XO"),
        ("최근 네 분기", "직전 사업연도", dict(fy_op=3280, fy_net=1910, ltm_op=2810, ltm_net=780), "OO"),
        ("최근 네 분기", "직전 사업연도", dict(fy_op=815, fy_net=-415, ltm_op=-345, ltm_net=120), "XX"),
    ],
    "단위": [
        ("백만원", "천원", dict(income=1725), "OX"),
        ("천원", "백만원", dict(income=2450), "XO"),
        ("백만원", "천원", dict(income=1110000), "OO"),
        ("천원", "백만원", dict(income=875), "XX"),
    ],
    "각주": [
        ("그대로 인정한다", "전액 차감한다", dict(net=355, gain=480), "OX"),
        ("전액 차감한다", "그대로 인정한다", dict(net=235, gain=390), "XO"),
        ("그대로 인정한다", "전액 차감한다", dict(net=620, gain=145), "OO"),
        ("전액 차감한다", "그대로 인정한다", dict(net=-203, gain=95), "XX"),
    ],
}


def check(valid, message):
    if not valid:
        raise ValueError(message)


def number(text):
    return int(text.replace(",", ""))


def judge(kind, prompt):
    """입력 매개변수나 예정된 정답을 받지 않고 완성 문항에서 다시 읽는다."""
    lines = prompt.splitlines()
    if kind == "임계":
        limit, word = re.search(r"(\d+)배 (미만|이하|초과|이상)인 기업", lines[1]).groups()
        value = Decimal(lines[2].split(" | ")[1].removesuffix("배"))
        threshold = Decimal(limit)
        tests = {"미만": value < threshold, "이하": value <= threshold,
                 "초과": value > threshold, "이상": value >= threshold}
        return tests[word], f"정확한 PER {value}배에 {limit}배 {word} 기준을 적용"
    if kind == "기간":
        period = lines[1].split(" | ")[1].split("의 영업이익")[0]
        selected, = [s for s in lines[3:5] if s.startswith(period + "(")]
        op, net = map(number, selected.split(" | ")[1:])
        return op > 0 and net > 0, f"{period} 영업이익 {op:,}백만원과 당기순이익 {net:,}백만원을 각각 0과 비교"
    if kind == "단위":
        limit = int(re.search(r"(\d+)억원 이상", lines[1]).group(1)) * 100_000_000
        factor = {"천원": 1000, "백만원": 1_000_000}[lines[2].split(" | ")[1]]
        amount = number(lines[3].split(" | ")[1]) * factor
        return amount >= limit, f"원으로 환산한 {amount:,}원이 {limit:,}원 이상인지 판단"
    check(kind == "각주", "알 수 없는 유형")
    net, gain = [number(s.split(" | ")[1].removesuffix("백만원")) for s in lines[2:4]]
    treatment, = re.findall(r"그대로 인정한다|전액 차감한다", lines[4])
    amount = net if treatment == "그대로 인정한다" else net - gain
    return amount > 0, f"주1 적용 후 순이익 {amount:,}백만원을 0과 비교. 주2는 종합 선정에만 적용"


def build():
    rows = []
    directions = Counter()
    for n, (kind, cases) in enumerate(CASES.items(), 1):
        for i, (left, right, facts, expected) in enumerate(cases, 1):
            pair_id = f"B02-{n}{i}"
            body = TEMPLATES[kind].format(**facts)
            template = "\n".join(("다음은 가상의 비교기업 자료입니다. —는 가린 표시입니다.", body, MASK, QUESTION))
            check(template.count("[표현]") == 1 and left != right, f"{pair_id} 변경 지점")
            before, after = template.split("[표현]")
            prompts = [template.replace("[표현]", term) for term in (left, right)]
            check(re.findall(r"\d+", prompts[0]) == re.findall(r"\d+", prompts[1]), f"{pair_id} 숫자 변경")
            answers = ""
            for variant, term, prompt in zip("AB", (left, right), prompts):
                check(prompt[:len(before)] == before and prompt[len(before)+len(term):] == after
                      and prompt.count(MASK) == 1 and prompt.endswith(QUESTION), f"{pair_id} 문맥·표시·질문")
                passed, evidence = judge(kind, prompt)
                answer = "O" if passed else "X"
                answers += answer
                rows.append({
                    "용도": "검토자용 가상 개발 예시", "쌍_ID": pair_id, "문항_ID": pair_id + variant,
                    "유형": kind, "버전": variant, "변경_표현": term, "문항": prompt,
                    "정답": answer, "판정근거": evidence, "쌍_방향": "→".join(expected),
                })
            check(answers == expected, f"{pair_id} 예정 {expected}와 계산 {answers} 불일치")
            directions[kind, answers] += 1
    check(directions == Counter((kind, d) for kind in TEMPLATES for d in ("OX", "XO", "OO", "XX")),
          "유형별 방향 불균형")
    check(len(rows) == len({r["문항_ID"] for r in rows}) == len({r["문항"] for r in rows}) == 32,
          "문항 중복 또는 누락")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="새 검토용 CSV 경로. 생략하면 검사만 수행")
    args = parser.parse_args()
    rows = build()
    if args.out:
        dest = args.out.resolve()
        original = (Path(__file__).resolve().parents[2] / "1215장원준").resolve()
        check(original not in dest.parents, "전달본 내부에 쓰지 않습니다.")
        with dest.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        with dest.open(encoding="utf-8-sig", newline="") as stream:
            check(list(csv.DictReader(stream)) == rows, "저장한 CSV 불일치")
    print("B02 가상 개발 예시 16쌍 32문항 검산 완료. 유형마다 O→X, X→O, O→O, X→X 각 1쌍. 모델 미실행.")


if __name__ == "__main__":
    main()
