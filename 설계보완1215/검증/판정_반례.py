"""03의 가상 반례를 유리수로 다시 계산한다. 원본과 결과 파일을 쓰지 않는다.

python -B -X utf8 검증/판정_반례.py

가상 입력의 계산 규칙을 점검한다. 실제 모델과 사람의 평가, 표본 규모 결정,
재표집 구간의 포함률 평가는 이 스크립트에서 수행하지 않는다.
"""
from collections import defaultdict
from fractions import Fraction as F
from hashlib import sha256
from itertools import combinations, product
from math import ceil
from pathlib import Path
from random import Random
import runpy


RANK = Path(__file__).resolve().parents[2] / "1215장원준" / "02_lab" / "ranking"
OPTIONS = ("O", "X", "?", "NA", "ERR")
BINARY = ("O", "X")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def mean(seq):
    values = tuple(seq)
    check(values, "빈 평균")
    return sum(values, F(0)) / len(values)


def joint(y, pair):
    """두 모델의 공동 오답 여부에서 가능한 최솟값과 최댓값."""
    check(y in BINARY and len(pair) == 2 and all(x in OPTIONS for x in pair), "응답 키 오류")
    if y in pair:
        return 0, 0
    return int(all(x in BINARY for x in pair)), 1


def bounds(y, w00, w11):
    a, b = joint(y, w00)
    c, d = joint(y, w11)
    return c - b, d - a


def exhaustive():
    """결측 칸을 독립적으로 O/X로 전부 완성한 뒤 행 단위 식과 비교한다."""
    n = 0
    for y, *observed in product(BINARY, OPTIONS, OPTIONS, OPTIONS, OPTIONS):
        possibilities = [(x,) if x in BINARY else BINARY for x in observed]
        actual = [int(c != y and d != y) - int(a != y and b != y)
                  for a, b, c, d in product(*possibilities)]
        check(bounds(y, observed[:2], observed[2:]) == (min(actual), max(actual)),
              f"열거와 상하한 불일치 {y} {observed}")
        n += 1
    check(n == 1250, "응답 조합 누락")
    return n


def interval_mean(intervals):
    intervals = list(intervals)
    return tuple(mean(t[i] for t in intervals) for i in (0, 1))


def summarize(issues):
    """입력은 발행 건별 (정답, W00 두 답, W11 두 답) 목록이다."""
    per_issue, all_rows, complete = {}, [], []
    for key, rows in issues.items():
        effects = [bounds(*row) for row in rows]
        per_issue[key] = interval_mean(effects)
        all_rows.extend(effects)
        good = [delta[0] for (_, pair0, pair1), delta in zip(rows, effects)
                if all(x in BINARY for x in (*pair0, *pair1))]
        if good:
            complete.append(mean(good))
    return {
        "issues": per_issue, "main": interval_mean(per_issue.values()),
        "pooled": interval_mean(all_rows), "complete": mean(complete) if complete else None,
        "no_complete": len(issues) - len(complete),
    }


def cluster_values(by_issue, assignment):
    check(by_issue.keys() == assignment.keys(), "발행 건과 묶음 키 불일치")
    groups = defaultdict(list)
    for key, effect in by_issue.items():
        groups[assignment[key]].append(effect)
    return groups


def draw(groups, sampled):
    # 복제마다 발행 건을 다시 더한다. set이나 발행 건 ID 사전으로 중복을 제거하지 않는다.
    sampled = tuple(sampled)
    check(len(sampled) == len(groups) and all(k in groups for k in sampled), "재표집 묶음 오류")
    copies = [v for k in sampled for v in groups[k]]
    return interval_mean(copies), len(copies)


def outer(groups, runs=5000, seed=20261215):
    check(groups and runs > 0, "빈 재표집")
    if len(groups) == 1:
        return None, None
    ids = tuple(groups)
    rng = Random(seed)
    samples = [draw(groups, rng.choices(ids, k=len(ids)))[0] for _ in range(runs)]
    lo = sorted(t[0] for t in samples)[ceil(F(runs, 40)) - 1]
    hi = sorted(t[1] for t in samples)[ceil(F(39 * runs, 40)) - 1]
    leave_out = {k: interval_mean(v for j in ids if j != k for v in groups[j]) for k in ids}
    return (lo, hi), leave_out


def pp(value):
    return f"{float(value * 100):+.2f}%p"


def c01():
    count = exhaustive()
    up = ("O", ("O", "X"), ("X", "X"))
    down = ("X", ("O", "O"), ("X", "O"))
    same = ("X", ("X", "X"), ("X", "X"))
    gap = ("X", ("O", "?"), ("X", "X"))
    absent = ("X", ("ERR", "NA"), ("?", "NA"))
    skew = summarize({"가": [up] * 9, "나": [down], "다": [down]})
    check(skew["pooled"] == (F(7, 11),) * 2 and skew["main"] == (F(-1, 3),) * 2,
          "발행 건 가중 반전 오류")
    partial = summarize({"가": [up, same, gap, gap]})
    check(partial["complete"] == F(1, 2) and partial["main"] == (F(-1, 4), F(1, 4)),
          "결측 반례 오류")
    missing = summarize({"가": [up], "나": [absent]})
    check(missing["no_complete"] == 1 and missing["complete"] == 1 and missing["main"] == (0, 1),
          "전부 결측인 발행 건이 사라짐")
    one = cluster_values(skew["issues"], dict.fromkeys(skew["issues"], "갑"))
    check(outer(one) == (None, None), "묶음 하나에서 구간 또는 제거치 산출")
    four = summarize({"가": [up], "나": [down], "다": [down], "라": [up]})
    groups = cluster_values(four["issues"], {"가": "갑", "나": "갑", "다": "을", "라": "병"})
    effect, denominator = draw(groups, ("갑", "갑", "을"))
    check(denominator == 5 and effect == (F(-1, 5),) * 2, "중복 묶음의 발행 건 분모 오류")
    # 세 묶음의 모든 복원추출 순서를 독립적인 개수 공식과 대조한다.
    for sample in product(groups, repeat=3):
        total = 3 + sample.count("갑")
        value = F(sample.count("병") - sample.count("을"), total)
        check(draw(groups, sample) == ((value, value), total), "복원추출 순서 오류")
    interval, deleted = outer(groups)
    check(interval == (-1, 1) and deleted == {"갑": (0, 0), "을": (F(1, 3),) * 2,
                                              "병": (F(-1, 3),) * 2}, "바깥 구간 또는 제거치 오류")
    print(f"C01  정답 2개 × 응답 5종의 네 칸 조합 {count:,}개에서 열거와 상하한 일치")
    print(f"  행 합산 {pp(skew['pooled'][0])}, 발행 건 동일 가중 {pp(skew['main'][0])}")
    print(f"  같은 발행 건 네 행의 완전응답 {pp(partial['complete'])}, 전체 "
          f"[{pp(partial['main'][0])}, {pp(partial['main'][1])}]")
    print("  응답이 모두 빠진 발행 건 보존. 묶음 1개면 구간과 제거 분석 보류")
    print(f"  갑·갑·을 복원추출의 발행 건 분모 {denominator}, 효과 {pp(effect[0])}. "
          "27개 추출 순서와 5,000회 재표집 계산 점검")


def c02():
    paths = [RANK / name for name in ("rank_path.py", "toy_path.csv", "toy_gold.csv")]
    missing = [p.name for p in paths if not p.is_file()]
    if missing:
        print("C02  순위 예시 검사 생략. 전달본에서 찾지 못한 파일 " + ", ".join(missing))
        return
    script, inputs, answers = paths
    # __main__과 CLI 저장 명령은 호출하지 않는다.
    rank = runpy.run_path(str(script), run_name="rank_example")
    gold = answers.read_bytes()
    frozen = rank["build_lock"](inputs.read_bytes(), sha256(gold).hexdigest())
    report = list(rank["compare"](frozen, gold))
    result = {}
    for order in ("last", "first"):
        row, = [r for r in report if (r["method"], r["pct"], r["missing"]) == ("P", 10, order)]
        run, = [r for r in frozen["runs"] if (r["pct"], r["missing"]) == (10, order)]
        check((row["n"], row["K"], row["conflict"], row["reference"]) == (20, 2, 3, "R8"),
              "순위 예시 분모 또는 비교 방법 불일치")
        check(all(sum(map(F, weights)) == 2 for weights in run["weights"].values()), "K 불일치")
        net = F(row["hits_method"]) - F(row["hits_R8"])
        check(net == F(row["gained_weight"]) - F(row["displaced_weight"]) == F(row["net_hits"]),
              "순이득 계산 오류")
        delta = net / row["conflict"]
        check(abs(F(row["delta_pp"]) - 100 * delta) <= F(1, 10**8), "재현율 차이 오류")
        result[order] = delta
    check(result == {"last": F(-1, 6), "first": F(1, 6)}, "무점수 처리 역전 미재현")
    print(f"C02  가상 20건 중 2건 검토 시 P−R8 재현율 차이. "
          f"무점수 후순위 {pp(result['last'])}, 선순위 {pp(result['first'])}")


def c03():
    # 같은 목록의 두 경험 블록. 각 블록에서 P에 한 명, R8에 한 명을 배정한다.
    outcomes = (3, 1, 2, 0)
    blocks = ((0, 1), (2, 3))
    allowed = set(product(*blocks))
    unrestricted = set(combinations(range(len(outcomes)), 2))
    check(len(allowed) == 4 and len(unrestricted) == 6 and
          unrestricted - allowed == {(0, 1), (2, 3)}, "배정 블록 오류")

    def effect(p):
        return mean(outcomes[i] for i in p) - mean(v for i, v in enumerate(outcomes) if i not in p)

    observed = abs(effect((0, 2)))

    def two_sided(choices):
        return F(sum(abs(effect(p)) >= observed for p in choices), len(choices))

    exact, wrong = two_sided(allowed), two_sided(unrestricted)
    check((exact, wrong) == (F(1, 2), F(1, 3)), "양측 배정 검정 오류")
    print(f"C03  두 블록에서 가능한 {len(allowed)}개 배정의 양측 p={exact}. "
          f"블록을 무시한 {len(unrestricted)}개 배정은 p={wrong}로 달라져 사용하지 않음")


if __name__ == "__main__":
    print("가상 반례로 계산 규칙을 점검합니다. 실제 모델이나 참여자의 성적은 포함하지 않습니다.")
    c01()
    c02()
    c03()
