"""Review all main-sample candidates before opening verdicts and extend verified numeric tables."""

import argparse
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

from c2_redesign_shake import (
    DATASET,
    PARAGRAPH,
    REPORT,
    information,
    json_bytes,
    read_csv,
    read_json,
    read_text,
    sha256,
)

COMMON_COLUMNS = {
    ("레뷰코퍼레이션", "T1"): (1, 1),
    ("에이직랜드", "T1"): (2, 1, r"디자인 솔루션 서비스\s+(\d+(?:\.\d+)?)%"),
    ("에스와이스틸텍", "T1"): (1, 1, r"데크플레이트\s+(\d+(?:\.\d+)?)%"),
    ("노브랜드", "T1"): (1, 1, r"OEM/ODM 사업\s+([\d.]+)%"),
    ("전진건설로봇", "T1"): (2, 1, r"건설중장비 하부 주행체\(([\d.]+)%\)"),
    ("LG씨엔에스", "T1"): (1, 1),
    ("엘케이켐", "T1"): (1, 1, r"반도체 소재[^%]*?\(([\d.]+)%\)"),
    ("삼양컴텍", "T1"): (2, 1),
    ("제이피아이헬스케어", "T1"): (3, 1),
    ("씨엠티엑스", "T1"): (4, 1, r"반도체 실리콘부품\s+(\d+(?:\.\d+)?)%"),
    ("진코스텍", "T1"): (1, 1, r"^화장품\s+(\d+(?:\.\d+)?)%"),
    ("동원파츠", "T1"): (2, 1, r"정밀가공반도체부문\(([\d.]+)%\)"),
    ("피아이이", "T2"): (4, 1),
    ("엘케이켐", "T2"): (5, 1),
    ("더즌", "T2"): (4, 1),
    ("에이유브랜즈", "T2"): (2, 1),
    ("액스비스", "T2"): (6, 1),
    ("케이엠에프", "T2"): (4, 1),
    ("씨앤엠", "T2"): (4, 1),
    ("사이냅소프트", "T3"): (11, 1_000_000),
    ("LG씨엔에스", "T3"): (6, 1_000_000),
    ("에스엔시스", "T3"): (10, 100),
    ("케이엠에프", "T3"): (5, 100_000_000),
    ("원일티엔아이", "T3"): (4, 1_000_000),
    ("에코아이", "T4"): (3, 1),
    ("달바글로벌", "T4"): (7, 1),
    ("피아이이", "T4"): (4, 1),
    ("진코스텍", "T4"): (10, 1),
    ("씨앤엠", "T4"): (4, 1),
    ("영광와이케이엠씨", "T4"): (3, 1),
}
NUMERIC = re.compile(r"(?<![\d.])-?[\d,]+(?:\.\d+)?(?![\d.])")
NO_PANEL_REASONS = {
    "비아이매트릭스": "브리지텍에 적용되는 동일 매출 정의와 정확한 비중·평가 매출액을 A0 패킷에서 확인하지 못함.",
    "디엔솔루션즈": "수출 80%는 발행사 설명에 등장하는 수치이며, 후보의 공시 기준과 해당 후보의 매출·평가일 시총 행을 붙일 수 없음.",
    "바이오비쥬": "후보의 HA 필러 매출은 확인되지만 공시가 요구하는 전체 피부미용 관련 매출과 범위가 동일한 수치가 없음.",
    "한라캐스트": "신고서 요약은 PER 45배 초과, 상세 기준은 50배 초과로 기재. 둘 중 하나의 근처를 시험하면 다른 기준과 충돌.",
    "세나테크놀로지": "초안의 기산텔레콤은 사업 단계에서 탈락. 그 후보의 동일 기준일·이익기간 PER 수치가 근거 패킷에 없음.",
    "한패스": "더즌의 적용 PER 표에는 23.81배로 나와 초안·정답키 숫자 24.86배와 다름. 선별에 쓰인 동일 정의 수치를 확인하지 못함.",
    "기도산업": "아웃소싱 의류 매출 수치와 후보의 제품 구성 비중을 동일하게 볼 명시적 근거가 없음. 재무 초안에는 이익과 매출 성장률 기준이 섞여 있음.",
    "크리에이츠": "자동 초안의 100% 초과 문구는 골프존의 연결 매출 조정 설명에 등장. 선정의 상·하한 문턱이 아님.",
    "엠에스바이오": "메디톡스의 공시 기준과 대응하는 PER·해당 결산기 순이익의 짝을 A0 패킷 내에서 확인하지 못함.",
}


def company_name(text):
    text = re.sub(r"\(주\)|㈜|주식회사", "", text)
    return information(text)


def cells(line):
    return [value.strip() for value in line.strip("|").split("|")] if line.startswith("|") else []


def row_quantity(value, scale, pattern):
    if pattern:
        matches = re.findall(pattern, value)
    else:
        matches = NUMERIC.findall(value)
    if len(matches) != 1 or not matches[0].strip(","):
        return None
    quantity = Decimal(matches[0].replace(",", "")) / Decimal(scale)
    if not pattern and re.fullmatch(r"\([\d,.]+\)", value):
        return -quantity
    return quantity


def same_table(paragraphs, row_id):
    index = next(i for i, (iid, _, _) in enumerate(paragraphs) if iid == row_id)
    width = len(cells(paragraphs[index][2]))
    if not width:
        return []
    first = last = index
    while first and len(cells(paragraphs[first - 1][2])) == width and paragraphs[first - 1][1] == "주관사 설명":
        first -= 1
    while last + 1 < len(paragraphs) and len(cells(paragraphs[last + 1][2])) == width and paragraphs[last + 1][1] == "주관사 설명":
        last += 1
    return paragraphs[first:last + 1]


def derived_sources(key, paragraphs, drafts, item):
    rule_type = item["rule"].split("_", 1)[0]
    entry = COMMON_COLUMNS.get((key["issuer"], rule_type))
    if entry is None:
        return [], "동일 기준 내 다른 후보의 정량 항목을 안전하게 일반화할 수 없음"
    column, scale, *patterns = entry
    pattern = patterns[0] if patterns else None
    source_row = item["sources"][1]["id"]
    rows = same_table(paragraphs, source_row)
    anchor = next((cells(text) for iid, _, text in rows if iid == source_row), [])
    if not anchor or column >= len(anchor) or row_quantity(anchor[column], scale, pattern) != Decimal(str(item["observed"])):
        return [], "원래 발췌 숫자와 공통 열·단위의 일치를 확인하지 못함"
    suffix = item["item_id"].rsplit("-", 2)[1]
    draft_target = next(p["label"] for p in key["pool"] if p["label"].rsplit(" ", 1)[-1] == suffix)
    original_drafts = [row for row in drafts if row["rule"] == item["rule"] and row["target_label"] == draft_target]
    match_bound = next((row["threshold_bounds"] for row in original_drafts if row["threshold_in_filing"] == item["limit"]), None) or {}
    limit = Decimal(str(item["limit"]))
    lower = Decimal(str(match_bound["lower"])) if match_bound.get("lower") is not None else None
    upper = Decimal(str(match_bound["upper"])) if match_bound.get("upper") is not None else None
    candidates = []
    for candidate in key["pool"]:
        label = candidate["label"]
        if label == draft_target:
            continue
        name = company_name(candidate["real"])
        found = [(iid, text) for iid, _, text in rows if name in map(company_name, cells(text))]
        if len(found) != 1:
            continue
        iid, text = found[0]
        value = row_quantity(cells(text)[column], scale, pattern)
        if value is None or (item["relation"] in {"이하", "미만"} and value >= limit):
            continue
        if item["relation"] in {"초과", "이상"} and value <= limit:
            continue
        if (lower is not None and value < lower) or (upper is not None and value > upper):
            continue
        candidates.append({
            **item,
            "item_id": f"{key['rcept_no']}-{label.rsplit(' ', 1)[-1]}-REQ",
            "observed": float(value),
            "draft_target": draft_target,
            "verified_common_table": {"anchor": source_row, "column_1_based": column + 1, "scale": scale},
            "source_detail": f"동일 공시 표의 같은 수치 열을 사용. 원래 규칙 기준 행 {source_row}. {item['source_detail']}",
            "sources": [item["sources"][0], {"id": iid, "substring": text}],
        })
    return candidates, ""


def prepare(dataset, report):
    checks = report / "checks"
    seed_path = checks / "main_shake_numeric_seed_sources.json"
    seeds = read_json(seed_path)
    catalog = list(seeds)
    audit = []
    for company in read_csv(dataset / "기업목록.csv"):
        if company["용도"] != "본실험":
            continue
        folder = company["폴더"]
        researcher = dataset / "_연구자전용" / folder
        key = read_json(researcher / "정답키.json")
        drafts = read_json(researcher / "흔들기_초안.json")["probes"]
        paragraphs = PARAGRAPH.findall(read_text(dataset / "cases" / folder / "A0_패킷.md"))
        notes = []
        for seed in (item for item in seeds if item["폴더"] == folder):
            additions, reason = derived_sources(key, paragraphs, drafts, seed)
            catalog.extend(additions)
            notes.append({"rule": seed["rule"], "anchor": seed["item_id"], "other_candidates": len(additions), "reason": reason})
        planned = {(entry["item_id"], entry["rule"]) for entry in catalog if entry["폴더"] == folder}
        procedural_rules = [d for d in drafts if d["rule"].startswith("T")]
        if planned:
            status = "원문 문턱과 수치 행이 확인된 모든 후보·규칙 조합을 수록"
        elif not procedural_rules:
            status = "해당 기업의 사전 초안에 문턱 규칙 없음"
        else:
            status = NO_PANEL_REASONS.get(key["issuer"], "같은 정의의 문턱·후보 실제 수치 조합을 확인하지 못함")
        audit.append({
            "폴더": folder,
            "candidate_count": len(key["pool"]),
            "draft_threshold_rules": [{"rule": d["rule"], "candidate": d["target_label"], "criterion": d["matched_text"]}
                                      for d in procedural_rules],
            "prepared_numeric_panels": len(planned),
            "prepared_candidates": sorted({item for item, _ in planned}),
            "generalization": notes,
            "status": status,
        })
    deduplicated = {(entry["폴더"], entry["item_id"], entry["rule"]): entry for entry in catalog}
    if len(deduplicated) != len(catalog):
        raise ValueError("Duplicate numeric source after table expansion")
    destinations = {
        "main_shake_numeric_sources.json": catalog,
        "main_shake_numeric_coverage.json": {
            "verdicts_opened": False,
            "seed_sha256": sha256(seed_path.read_bytes()),
            "company_count": len(audit),
            "company_count_with_panels": sum(bool(row["prepared_numeric_panels"]) for row in audit),
            "condition_counts": dict(Counter(item["rule"] for item in catalog)),
            "unique_candidate_items": len({item["item_id"] for item in catalog}),
            "companies": audit,
        },
    }
    for name, value in destinations.items():
        output = checks / name
        pending = output.with_suffix(".part")
        pending.write_bytes(json_bytes(value))
        pending.replace(output)
    return destinations["main_shake_numeric_coverage.json"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    coverage = prepare(args.dataset, args.report)
    print(coverage["company_count"], coverage["company_count_with_panels"], coverage["condition_counts"])


if __name__ == "__main__":
    raise SystemExit(main())
