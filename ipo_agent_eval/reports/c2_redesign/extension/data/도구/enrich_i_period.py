"""Add the same dated issuer financial facts to all four packets for a case."""

import argparse
import csv
import json
import re
from pathlib import Path


PACKETS = ("A0_패킷.md", "C2_기본.md", "C2_가짜이름.md", "C2_진짜이름.md")
PASSAGE_PREFIX = "발행사 비교기간 당기순이익"
UNITS = {"원": 1, "천원": 1000, "백만원": 1000000}


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def parse_amount(value):
    value = value.strip().replace(",", "").replace("−", "-")
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    return int(value)


def statement_values(source_file, measures):
    lines = source_file.read_text(encoding="utf-8-sig").splitlines()
    values = []
    for measure in measures:
        line = lines[measure["line"] - 1]
        fields = [field.strip() for field in line.strip("|").split("|")]
        amount = parse_amount(fields[measure["column"]])
        if amount != measure["amount"]:
            raise ValueError(f"Source value changed in {source_file}:{measure['line']}")
        values.append((measure["period"], amount * UNITS[measure["unit"]]))
    return values


def add_passage(path, issuer, facts):
    original = path.read_bytes()
    current = original.decode("utf-8")
    prefix, tag = ("A0", f"발행사 {issuer}") if path.name == PACKETS[0] else ("C2", "발행사 X")
    ids = [int(match) for match in re.findall(rf"^\[{prefix}-p(\d+)\]", current, re.MULTILINE)]
    if ids != list(range(1, len(ids) + 1)):
        raise ValueError(f"Non-sequential citation IDs in {path}")
    if PASSAGE_PREFIX in current:
        if current.splitlines()[-1] == f"[{prefix}-p{ids[-1]:03d}] [{tag}] {facts}":
            return original, f"{prefix}-p{ids[-1]:03d}"
        raise ValueError(f"Existing comparative passage differs in {path}")
    added_id = f"{prefix}-p{ids[-1] + 1:03d}"
    newline = "\r\n" if "\r\n" in current else "\n"
    passage = f"{newline}[{added_id}] [{tag}] {facts}{newline}"
    return original + passage.encode("utf-8"), added_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("original", type=Path, help="Root of the dated original IPO dataset")
    parser.add_argument("source_index", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    roster = load_csv(args.dataset / "기업목록.csv")
    index_file = args.original / "IPO_dataset_목록_설명/IPO_dataset/index.csv"
    case_ids = {row["rcept_no"]: row["case_id"] for row in load_csv(index_file)}
    entries = json.loads(args.source_index.read_text(encoding="utf-8"))["cases"]
    unknown = entries.keys() - {row["접수번호"] for row in roster}
    if unknown:
        raise ValueError(f"Cases outside the experiment roster: {sorted(unknown)}")

    planned = []
    result = {}
    for company in roster:
        receipt = company["접수번호"]
        entry = entries.get(receipt)
        if not entry or not entry.get("measures"):
            result[receipt] = {"status": entry["status"] if entry else "unreviewed"}
            continue
        case_id = case_ids[receipt]
        source_path = (
            args.original / f"IPO_dataset_{case_id[:4]}" / "IPO_dataset" / "cases" / case_id
            / "A0_원문/03_발행인_재무.md"
        )
        amounts = statement_values(source_path, entry["measures"])
        if len(amounts) != 3 or len({period for period, _ in amounts}) != 3:
            raise ValueError(f"Expected three distinct statement periods for {receipt}")
        figures = ". ".join(f"{period} {amount:,}원" for period, amount in amounts)
        facts = f"{PASSAGE_PREFIX} ({entry['basis']}, 공시 재무제표 기준) {figures}."
        result[receipt] = {"status": "available", "source": str(source_path), "paragraph_ids": {}}
        for packet in PACKETS:
            path = args.dataset / "cases" / company["폴더"] / packet
            new_bytes, ident = add_passage(path, company["회사"], facts)
            if new_bytes != path.read_bytes():
                planned.append((path, new_bytes))
            result[receipt]["paragraph_ids"][packet] = ident

    if args.apply:
        for path, content in planned:
            path.write_bytes(content)
    print(json.dumps({"applied": args.apply, "packet_changes": len(planned), "cases": result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
