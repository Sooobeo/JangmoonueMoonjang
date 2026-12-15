"""엠에스바이오 정정본의 비교기업 단계 검산. 외부 통신 없이 실행한다."""
import csv
import json
from decimal import Decimal
from pathlib import Path

폴더 = Path(__file__).resolve().parent


def 읽기(경로, 수):
    with 경로.open(encoding="utf-8-sig", newline="") as 자료:
        행들 = list(csv.DictReader(자료))
    기업들 = {행["기업키"] for 행 in 행들}
    if len(행들) != 수 or len(기업들) != 수 or not all(기업들):
        raise ValueError(경로.name + " 행 수 또는 기업키 오류")
    if any(not v or k is None for 행 in 행들 for k, v in 행.items()):
        raise ValueError(경로.name + " 빈 값 또는 열 오류")
    return 행들


def 이진(값):
    if 값 not in ("0", "1"):
        raise ValueError("판정 표시는 0 또는 1이어야 합니다.")
    return int(값)


def 이익(영업, 순익):
    return int(int(영업) > 0 and int(순익) > 0)


def 재무(행):
    월 = int(행["결산월"])
    if not 1 <= 월 <= 12:
        raise ValueError("결산월을 확인하세요.")
    return [이진(행["감사적정"]), 이익(행["연간영업"], 행["연간순익"]),
            이익(행["최근영업"], 행["최근순익"]), int(월 == 12)]


def 일반(행):
    # 앞의 두 조건은 공시의 표시를 입력으로만 사용한다.
    억원 = int(행["시총억원"])
    배수 = Decimal(행["주가수익비율"])
    if 억원 < 0 or not 배수.is_finite():
        raise ValueError("시가총액 또는 주가수익비율을 확인하세요.")
    return [이진(행["표시1"]), 이진(행["표시2"]), int(억원 < 10000), int(5 <= 배수 <= 50)]


def 대조(행들, 판정함수, 다음표, 검사항목):
    기록 = [(행, 판정함수(행)) for 행 in 행들]
    세부 = {}
    for 번호 in 검사항목:
        위치 = 번호 - 1
        조건부 = [값[위치] for _, 값 in 기록 if all(값[:위치] + 값[위치+1:])]
        세부[str(번호)] = {
            "충족": sum(값[위치] for _, 값 in 기록),
            "표시불일치": [행["기업키"] for 행, 값 in 기록
                           if 이진(행["표시"+str(번호)]) != 값[위치]],
            "다른요건모두충족": len(조건부),
            "그중통과": sum(조건부),
        }
    명단 = {행["기업키"] for 행 in 다음표}
    선정 = {행["기업키"] for 행, 값 in 기록 if all(값)}
    표시 = {행["기업키"] for 행 in 행들 if 이진(행["종합"])}
    return {"검토행": len(행들), "요건별": 세부, "계산상선정": sorted(선정),
            "종합표시불일치": sorted(선정 ^ 표시), "종합표시와후속명단차이": sorted(표시 ^ 명단)}


def 검산(경로=폴더):
    삼차 = 읽기(경로 / "3차_재무.csv", 16)
    사차 = 읽기(경로 / "4차_일반.csv", 4)
    최종 = 읽기(경로 / "최종_명단.csv", 2)
    구분 = [행["기업키"] for 행 in 삼차 if 재무(행)[1] != 재무(행)[2]]
    return {"접수번호": "20260929000496",
            "3차": 대조(삼차, 재무, 사차, (1, 2, 3, 4)),
            "4차": 대조(사차, 일반, 최종, (3, 4)),
            "두기간판정이다른기업": 구분}


if __name__ == "__main__":
    print(json.dumps(검산(), ensure_ascii=False, indent=2))
