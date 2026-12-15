"""제일엠앤에스 20240319000582의 PER 검산. 표준 라이브러리만 사용."""
import csv
from fractions import Fraction as Q
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FY, LTM = "FY2023", "LTM2023Q3"
LIMIT = 50
HOLD = "보류"


def load(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def display(q, digits=2):
    """이 표의 양수에 대해 마지막 단계에서만 사사오입. 이진 실수를 쓰지 않는다."""
    if q < 0:
        raise ValueError("음수는 이번 양수 PER 사례의 범위 밖입니다.")
    scale = 10 ** digits
    rounded = int(q * scale + Q(1, 2))
    if not digits:
        return str(rounded)
    return f"{rounded // scale}.{rounded % scale:0{digits}d}"


def numbers(row):
    income = int(row["net_income_thousand_krw"]) * 1000
    shares, price, shown = (int(row[k]) for k in ("shares", "price_krw", "eps_krw"))
    if min(income, shares, price, shown) <= 0:
        raise ValueError("순이익·주식수·주가·EPS가 모두 양수인 표만 지원합니다.")
    eps = Q(income, shares)
    return eps, price / eps, Q(price, shown)


def lookup(screen, sources):
    """접수번호, 기준일, 단위는 이 자료 전체에서 고정. 두 필드를 더 대조한다."""
    matches = [r for r in sources if r["company"] == screen["company"]
               and r["basis"] == screen["basis"]]
    return matches[0] if len(matches) == 1 else None


def gate(per):
    return "O" if per < LIMIT else "X"


def eps_only(price, shown, quoted_per):
    """정수로 반올림된 EPS만 남아 있다고 가정한 민감도 분석.

    EPS ∈ [shown-0.5, shown+0.5), PER ∈ (lo, hi].
    2자리 공시 수치가 뜻하는 구간과 겹치는지도 별도로 돌려준다.
    """
    if price <= 0 or shown <= 0:
        return HOLD, None
    lo, hi = Q(2 * price, 2 * shown + 1), Q(2 * price, 2 * shown - 1)
    status = "O" if hi < LIMIT else ("X" if lo >= LIMIT else HOLD)
    reported, half = Q(quoted_per), Q(1, 200)
    compatible = hi >= reported - half and lo < reported + half
    return status, compatible


def reported_only(reported):
    """두 자리 표시 PER만 있을 때. 원값 범위는 [기재값-0.005, 기재값+0.005)."""
    q, half = Q(reported), Q(1, 200)
    if q <= 0:
        return HOLD
    if q + half <= LIMIT:
        return "O"
    return "X" if q - half >= LIMIT else HOLD


def checked_sources(sources, means):
    """두 산정표를 각각 자체 검산한다. 단위나 입력이 바뀌면 결과 발행을 중단한다."""
    if len(sources) != 8 or len(means) != 2 or {m["basis"] for m in means} != {FY, LTM}:
        raise ValueError("두 표의 크기 또는 기간을 확인하세요.")
    lines = []
    for m in means:
        rows = [r for r in sources if r["basis"] == m["basis"]]
        if len(rows) != 4 or len({r["company"] for r in rows}) != 4:
            raise ValueError("기간별 비교기업 4개사의 중복·누락을 확인하세요.")
        total = Q(0)
        for r in rows:
            eps, per, _ = numbers(r)
            if (display(eps, 0), display(per)) != (r["eps_krw"], r["reported_per"]):
                raise ValueError(f"{r['company']} {r['basis']}에서 EPS 또는 PER 표기 불일치")
            total += per
        mean = display(total / len(rows))
        if mean != m["reported_mean"]:
            raise ValueError(f"{m['basis']} 평균 표기 불일치")
        lines.append(f"{m['basis']} 산정표 | EPS·PER 각각 4/4 재현 | 평균 PER {mean}배 재현")
    return lines


def run():
    screens, sources, means = load("screening.csv"), load("inputs.csv"), load("means.csv")
    if (len(screens) != 6 or len({r["company"] for r in screens}) != 6
            or any(r["basis"] != FY for r in screens)):
        raise ValueError("선정표의 회사와 기준을 확인하세요.")
    checks = checked_sources(sources, means)
    rows, wrong_join, flags, period_flips, matches = [], [], [], [], 0
    for s in screens:
        name, printed = s["company"], s["reported_per"]
        # 비교용 실패 방식. 값이 같아도 회사가 다르면 산정 근거가 될 수 없다.
        for other in sources:
            if (other["basis"] == s["basis"] and other["reported_per"] == printed
                    and other["company"] != name):
                wrong_join.append(f"{name}에 {other['company']}의 {printed}배를 잘못 연결")
        r = lookup(s, sources)
        item = {"회사": name, "선정표_PER": printed, "선정표_④": s["gate4"],
                "선정결과": s["stage"], "검산": "보류(동일 회사·기간의 유일한 산정 근거 없음)"}
        if r is not None:
            _, raw, quick = numbers(r)
            ok = display(raw) == printed and gate(raw) == s["gate4"]
            matches += int(ok)
            status, eligible = eps_only(int(r["price_krw"]), int(r["eps_krw"]), printed)
            other_period = lookup(dict(s, basis=LTM), sources)
            if other_period is None:
                raise ValueError(f"{name}의 주5) 참고표를 확인하세요.")
            alt = numbers(other_period)[1]
            if gate(raw) != gate(alt):
                period_flips.append(name)
            if display(quick) != printed and ok:
                flags.append(name)
            item.update({"검산": "일치" if ok else "재검토", "산정표_PER": r["reported_per"],
                         "계산_PER_8자리": display(raw, 8), "계산_PER_2자리": display(raw),
                         "계산_④": gate(raw), "정수_EPS로_계산한_PER": display(quick),
                         "정수_EPS만_있을때_기재값과_양립": "예" if eligible else "아니오",
                         "정수_EPS만_있을때_④": status, "참고용_LTM_PER": display(alt),
                         "LTM을_오용할때_④": gate(alt)})
        rows.append(item)
    usable = sum("계산_④" in r for r in rows)
    brief = [
        "제일엠앤에스 2024-03-19 | 20240319000582 | 공개 재게시본의 표시값으로 재계산",
        *checks,
        f"4차 선정표 {len(rows)}개사 중 산정 근거 연결 {usable}개사, 보류 {len(rows)-usable}개사",
        f"연결한 회사의 PER 표기와 ④ 동시 일치 {matches}/{usable}",
        "정수 EPS로만 계산한 경우의 불필요한 불일치 경고 " + str(len(flags)) + "건 | " + ", ".join(flags),
        "PER 숫자로만 연결한 경우의 타사 오연결 " + str(len(wrong_join)) + "건 | " + ", ".join(wrong_join),
        "기간을 혼동하면 ④가 바뀌는 회사 " + str(len(period_flips)) + "곳 | " + ", ".join(period_flips),
        "보류 기업 | " + ", ".join(r["회사"] for r in rows if "계산_④" not in r),
        "재계산 범위는 동일 신고서 내부의 사후 대조입니다. 모델 성능과 공시 자체의 진위는 측정하지 않았습니다.",
    ]
    return rows, "\n".join(brief) + "\n"


def main():
    rows, result = run()
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with (ROOT / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    (ROOT / "result.txt").write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
