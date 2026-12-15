"""이노테크 2025-09-08 최초 공시. 두 방식의 2차 선정표 재현을 비교한다."""
import csv
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent


def firm_key(name):
    """양쪽 표에서 각각 추출한 원문 회사명에 같은 규칙을 적용한다."""
    name = "".join(unicodedata.normalize("NFKC", name).split()).casefold()
    if not name:
        raise ValueError("빈 회사명을 임의의 ID로 대체할 수 없습니다.")
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


def rows(path, fields, first, count):
    """출처 행 누락과 ID 중복을 검사한다. 임의 매칭이나 누락값 보간은 하지 않는다."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != fields:
            raise ValueError(f"{path.name} 열 이름 오류")
        data = list(reader)
    if len(data) != count or {int(r["line"]) for r in data} != set(range(first, first+count)):
        raise ValueError(f"{path.name} 행 수 또는 출처 행 번호 오류")
    keyed = {}
    for row in data:
        key = row["firm_id"]
        if (None in row or not key or len(key) != 16 or
                set(key) - set("0123456789abcdef") or key in keyed):
            raise ValueError(f"{path.name} ID 중복 또는 형식 오류")
        keyed[key] = row
    return keyed


def recompute(inputs):
    """숫자만 사용한다. 2차 결과 및 3차 명단은 받지 않는다."""
    result = {}
    for key, row in inputs.items():
        month = int(row["month"])
        if not 1 <= month <= 12:
            raise ValueError("결산월 범위 오류")
        result[key] = int(int(row["operating_mkrw"]) > 0 and
                          int(row["net_parent_mkrw"]) > 0 and month == 12)
    return result


def from_roster(candidates, roster):
    """의도적으로 다음 단계 명단을 노출하는 대조군. 재무 숫자를 받지 않는다."""
    if roster - candidates:
        raise ValueError("3차에만 존재하는 회사가 있습니다. 대응 관계를 점검하세요.")
    return {key: int(key in roster) for key in candidates}


def score(predictions, labels):
    if set(predictions) != set(labels) or not labels or not set(labels.values()) <= {0, 1}:
        raise ValueError("정답 키 또는 값 오류")
    if not set(predictions.values()) <= {0, 1}:
        raise ValueError("예측 값 오류")
    cells = Counter((labels[k], predictions[k]) for k in labels)
    errors = sorted(k for k in labels if labels[k] != predictions[k])
    return dict(n=len(labels), matches=len(labels)-len(errors),
                accuracy=(len(labels)-len(errors))/len(labels),
                tp=cells[1, 1], tn=cells[0, 0], fp=cells[0, 1], fn=cells[1, 0],
                mismatch_ids=errors)


def audit(folder=BASE):
    inputs = rows(folder/"stage2_inputs.csv",
                  ["line", "firm_id", "operating_mkrw", "net_parent_mkrw", "month"],
                  2478, 132)
    by_numbers = recompute(inputs)
    roster = set(rows(folder/"stage3_roster.csv", ["line", "firm_id"], 2623, 77))
    by_list = from_roster(set(inputs), roster)

    # 두 결과를 모두 만든 뒤에만 2차 표의 O/X를 연다.
    target = rows(folder/"stage2_labels.csv", ["line", "firm_id", "selected"], 2478, 132)
    if {k: v["line"] for k, v in inputs.items()} != {k: v["line"] for k, v in target.items()}:
        raise ValueError("2차 입력과 정답의 출처가 다릅니다.")
    labels = {key: int(row["selected"]) for key, row in target.items()}
    winners = {k for k in labels if labels[k] == 1}
    sign_pairs = Counter(
        "".join("+" if int(r[c]) > 0 else "-" if int(r[c]) < 0 else "0"
                for c in ("operating_mkrw", "net_parent_mkrw"))
        for r in inputs.values())
    return dict(receipt="20250908000140", stage2_rows=len(labels), stage2_selected=sum(labels.values()),
                stage3_rows=len(roster), sign_pairs=dict(sorted(sign_pairs.items())),
                selected_missing_from_roster=sorted(winners-roster),
                roster_extra=sorted(roster-winners),
                financial_rule=score(by_numbers, labels),
                leaked_roster=score(by_list, labels),
                always_selected=score(dict.fromkeys(inputs, 1), labels),
                methods_disagree=sum(by_numbers[k] != by_list[k] for k in inputs))


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
