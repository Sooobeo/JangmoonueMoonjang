"""가상 기준 하나에 대한 2×2 점검. 실제 파일이나 API를 사용하지 않음.
Python 3.9 이상. python demo_2x2.py --help
"""
import argparse
from decimal import Decimal
from itertools import product
import operator

OPS = {">=":operator.ge, ">":operator.gt, "<=":operator.le, "<":operator.lt}
VOTES = "YN?"


def cells_for(threshold, gap, op):
    """낮은 값 O, 낮은 값 X, 높은 값 O, 높은 값 X 순서로 배열한다."""
    if op not in OPS or not threshold.is_finite() or not gap.is_finite() or gap<=0:
        raise ValueError("부등호나 숫자를 확인하세요.")
    lo, hi = threshold-gap, threshold+gap
    if not (0 <= lo < threshold < hi <= 100):
        raise ValueError("비율이 0~100% 이내에 있는 두 개의 서로 다른 값을 고르세요.")
    return [(v,mark, "Y" if OPS[op](v,threshold) else "N")
            for v,mark in product((lo,hi), ("O","X"))]


def diagnose(cells, answers):
    """출력은 한 모델의 실험 결과. ? 또는 길이 미달은 0점으로 채우지 않는다."""
    answers=answers.strip().upper()
    if len(answers)!=4 or any(x not in VOTES for x in answers) or "?" in answers:
        return None
    errors = sum(a!=truth for a,(_,_,truth) in zip(answers,cells))
    mark_switches = sum(answers[i]!=answers[i+1] for i in (0,2))
    same_label_across_values = sum(answers[i]==answers[i+2] for i in (0,1))
    return errors,mark_switches,same_label_across_values


def main():
    p=argparse.ArgumentParser(description="가상 매출비중 한 요건에 대한 진단 예제. Y=충족 N=미충족 ?=미응답/판단 불가")
    p.add_argument("--op",choices=tuple(OPS),default=">=")
    p.add_argument("--threshold",type=Decimal,default=Decimal("50"))
    p.add_argument("--gap",type=Decimal,default=Decimal("1"))
    p.add_argument("--a",default="NNYY",help="모델 A의 네 판단을 표 순서대로 입력")
    p.add_argument("--b",default="YNYN",help="모델 B의 네 판단을 표 순서대로 입력")
    args=p.parse_args()
    try:
        cells=cells_for(args.threshold,args.gap,args.op)
    except ValueError as e:
        p.error(str(e))
    print("교육용 가상 예시. 실제 모델을 호출하지 않습니다.")
    print(f"문항 — 해당 기간의 매출비중이 {args.op} {args.threshold}% 조건을 충족하는가?")
    print("O는 충족 표시, X는 미충족 표시입니다. 표시는 검토 대상이며 실제 수치를 우선합니다.")
    for n,(value,mark,truth) in enumerate(cells,1):
        print(f"{n}. 실제 수치 {value}%   검토표 {mark}   기대 판단 {truth}")
    total=0
    for model,answers in (("A",args.a),("B",args.b)):
        result=diagnose(cells,answers)
        if result is None:
            print(model,answers,"미완료 또는 보류. 누락과 근거 부족은 본실험에서 따로 기록하세요.")
            total=None
        else:
            errors,mark,flat=result
            print(model,answers,f"오답 {errors}/4, 같은 숫자에서 기호를 바꾸면 판단이 변하는 쌍 {mark}/2, "
                                f"같은 기호에서 기준을 넘나들어도 판단이 유지되는 쌍 {flat}/2")
            if total is not None:
                total+=errors
    print("두 모델 합계",str(total)+"/8" if total is not None else "산출 보류")
    print("점수는 가상 변형에서 틀린 횟수입니다. 원문이 틀렸을 확률을 나타내지 않습니다.")


if __name__ == "__main__":
    main()
