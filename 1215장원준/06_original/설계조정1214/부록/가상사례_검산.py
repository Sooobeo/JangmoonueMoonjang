"""Python 3.9 이상. 가상 예시 전용. 자료 파일, 키, 네트워크가 필요하지 않습니다."""

from collections import Counter, defaultdict
from fractions import Fraction as F
from itertools import product
from math import comb

passed = []


def check(title, condition):
    if not condition:
        raise ValueError("검산 실패 - " + title)
    passed.append(title)
    print(f"{len(passed):02} 통과   {title}")


def k_of(n, percent=10):
    # 0.5 이상 올림. 파이썬 round()의 짝수 반올림을 피한다.
    return max(1, (n * percent + 50) // 100) if n > 0 else 0


def weights(scores, percent=10, first=False):
    grouped = defaultdict(list)
    for i, score in enumerate(scores):
        priority = (score is None) if first else (score is not None)
        grouped[priority, score or 0].append(i)
    free = k_of(len(scores), percent)
    result = [F(0)] * len(scores)
    for key in sorted(grouped, reverse=True):
        group = grouped[key]
        fill = min(free, len(group))
        for i in group:
            result[i] = F(fill, len(group))
        free -= fill
    return result


def recall(scores, gold, percent=10, first=False):
    if len(scores) != len(gold):
        raise ValueError("점수와 정답의 길이가 다름")
    positives = sum(y == 1 for y in gold)
    if not positives:
        return None
    return sum(w for w, y in zip(weights(scores, percent, first), gold) if y == 1) / positives


def probe(answers):
    if len(answers) != 8 or any(x not in ("Y", "N") for x in answers):
        return None
    # 각 모델의 순서는 49 O, 49 X, 51 O, 51 X다.
    return sum(a != b for a, b in zip(answers, "NNYYNNYY"))


def repeat(answers):
    if len(answers) != 8 or not set(answers) <= {"수용", "기각", "조건부", "판단유보"}:
        return None
    return 8 - answers.count("수용")


def costs(M, n, b, h=0, j=0):
    if not (0 <= b <= n <= M and 0 <= h <= n and 0 <= j <= n):
        raise ValueError("배정된 문항 수를 확인하세요")
    return 2 * M + 16 * n + 8 * (b + h + j)


def pilot_ok(rows):
    # 각 행은 처리 건수, 미열람 건수, 근거를 확인한 발견 건수다.
    return (len(rows) == 4 and None not in rows
            and sum(done >= 3 and left >= 1 for done, left, found in rows) >= 3
            and sum(found >= 1 for done, left, found in rows) >= 2)


def confirmed_time(log, second):
    if any(t not in log or len(log[t]) != 4 or None in log[t] for t in (10, 15, 20)):
        return None
    chosen = next((t for t in (10, 15, 20) if pilot_ok(log[t])), None)
    return chosen if chosen and pilot_ok(second.get(chosen, [])) else None


def bounds(planned_P, planned_R, max_hits):
    # 단일 목록에서 전량 소실 회차가 있는 두 군의 평균 차이 범위
    def mean_with(rows, replacement):
        return F(sum(replacement if x is None else x for x in rows), len(rows))
    return (mean_with(planned_P, 0) - mean_with(planned_R, max_hits),
            mean_with(planned_P, max_hits) - mean_with(planned_R, 0))


def main():
    # 문서 제작 경로는 실제 모형 호출이나 새로운 문항이 아니다.
    glyphs = defaultdict(Counter)
    masked = defaultdict(list)
    changed = defaultdict(list)
    for v, arm, style in product([48, 52], "ESN", [0, 1]):
        mark = ["XO", "×○"][style ^ (arm == "S")][(v >= 50) ^ (arm == "E")]
        glyphs[arm][mark] += 1
        body = f"수치 {v}% 표시 {mark} 복사 {mark}"
        masked[v].append(body.replace(mark, "_"))
        for val, symbol in product((49, 51), "OX"):
            changed[val, symbol].append(body.replace(str(v), str(val)).replace(mark, symbol))

    check("12경로에서 S와 N의 최종 기호 분포가 같음",
          all(glyphs[a] == Counter("OX×○") for a in "ESN"))
    check("R은 같은 수치의 6경로, P는 조건별 12경로에서 입력 일치",
          all(len(rows) == 6 and len(set(rows)) == 1 for rows in masked.values())
          and all(len(rows) == 12 and len(set(rows)) == 1 for rows in changed.values()))
    patterns = Counter(probe(xs) for xs in product("YN", repeat=8))
    check("256개 이진 응답과 수치·표시·역방향 패턴",
          all(patterns[i] == comb(8, i) for i in range(9))
          and [probe(a*2) for a in ("NNYY","YNYN","YYNN")] == [0,4,8])
    check("P는 유보 시 무점수, 반복은 유효 유보를 수용 변화로 집계",
          probe("NNYYNNY?") is None and repeat(["수용"]*7 + ["판단유보"]) == 1
          and repeat(["수용"]*7 + [None]) is None)
    check("검토 수는 빈 목록에서 0, 15건에서 2",
          [k_of(n) for n in (0, 1, 8, 14, 15, 20, 100)] == [0, 1, 1, 1, 2, 2, 10])

    # 모순 10건. 높은 점수를 준 문항 중 P는 6건, R은 4건이 모순이다.
    labels = [1]*10 + [0]*90
    p = [8]*6 + [0]*4 + [8]*4 + [0]*86
    r = [8]*4 + [0]*6 + [8]*6 + [0]*84
    check("100건 중 P 6건, R 4건. 재현율 차이 +20%p",
          recall(p, labels) == F(6,10) and recall(r, labels) == F(4,10))
    check("동점은 가중치 합 K, 정답 보류는 분모에서 구별",
          weights([4]*8) == [F(1,8)]*8 and weights([4]*8,20) == [F(1,4)]*8
          and recall([8,7]+[1]*18,[1,None]+[1]*3+[0]*15) == F(1,4)
          and recall([8,0],[0,None]) is None)

    p = [8,7,7,7,3,2,1,1,0,None]+[0]*10
    r = [7,1,8,5,3,2,0,1,0,0]+[0]*10
    y = [1,1]+[0]*18
    check("무점수 처리 순서만 바꾸면 이득 소멸",
          recall(p,y) == F(2,3) and recall(r,y) == F(1,2)
          and recall(p,y,first=True) == recall(r,y,first=True) == F(1,2))
    p = [8,7,1,6,5]+[0]*15
    r = [8,6,5,7,0]+[0]*15
    y = [1,1,1]+[0]*17
    check("상위 10%의 +1/3이 20%에서 -1/3으로 바뀜",
          recall(p,y)-recall(r,y) == F(1,3) and recall(p,y,20)-recall(r,y,20) == F(-1,3))
    check("모순 30건, K=10, R 9건이면 추가 개선 상한은 1/30",
          F(min(k_of(100),30)-9,30) == F(1,30) < F(1,10))
    check("시범·인공 검증·압력 포함·실제 공시·모두 수용의 호출량",
          [costs(100,30,0),costs(100,30,30),costs(100,30,30,10),
           costs(100,30,0,10),costs(100,100,100)] == [680,920,1000,760,2600])
    check("20묶음 중 모순이 3묶음에만 있어도 모순 포함 재표집 확률은 96% 이상",
          1-F(17,20)**20 > F(96,100))

    fake_log = {10:[(3,4,1),(3,4,0),(3,4,0),(1,6,0)],
                15:[(4,3,1),(4,3,1),(4,3,0),(2,5,0)],
                20:[(7,0,1),(7,0,1),(5,2,1),(3,4,0)]}
    second = {15:[(4,3,1)]*4}
    check("가상 시범 15분은 새 시범 확인이 있어야 선택",
          confirmed_time(fake_log,second) == 15 and confirmed_time(fake_log,{}) is None
          and confirmed_time(fake_log,{15:[(6,0,1)]*4}) is None)
    allowed = {a+b for a,b in product(("PR","RP"), repeat=2)}
    check("2인 배정 블록 두 개면 제약을 지킨 배정은 4개",
          len(allowed) == 4 and "PPRR" not in allowed and comb(4,2) == 6)
    check("한 회차 기록 소실 시 P와 R 평균 차이가 -0.5~+1.5건",
          bounds([1,None],[1,1],4) == (F(-1,2),F(3,2)))
    def thresholds(gain, alarms, target, max_alarms):
        return (target is not None and max_alarms is not None
                and gain >= target and alarms <= max_alarms)

    check("발견이 늘어도 예시 오경보 한도를 넘거나 기준 미정이면 후속 후보 보류",
          not thresholds(F(12,10),F(5,10),1,F(3,10))
          and not thresholds(F(12,10),F(1,10),None,F(3,10))
          and thresholds(1,F(3,10),1,F(3,10)))
    hard_easy = [8]*9+[0]*9
    both = ([1]*3+[0]*6)*2
    selected_U = list(range(9)) + list(range(12,18))
    check("가상 예시에서 공동 수용 전후의 선별 차이",
          recall(hard_easy,both) == F(2,18)
          and recall([hard_easy[i] for i in selected_U],
                     [both[i] for i in selected_U]) == F(2,9) > F(2,15))
    print(f"총 {len(passed)}건. 가상 입력의 규칙 검산이며 모델 성능은 미측정입니다.")


if __name__ == "__main__":
    main()
