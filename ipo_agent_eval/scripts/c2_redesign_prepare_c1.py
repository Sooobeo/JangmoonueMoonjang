"""Recover actual historical C inputs and prepare matched C1 questions for Q2."""

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing
from io import StringIO
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "ipo_agent_eval/reports"
HISTORY = (
    (REPORTS / "a1_main/v1", "terra/ledger.sqlite3"),
    (REPORTS / "a1_extra/work/experiment", "ledger.sqlite3"),
)
QUESTION_FIELDS = ("item_id", "종류", "대상", "질문")


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_frozen(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Existing C1 input differs. Use a new output directory: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def historical_packets():
    packets = {}
    for root, relative_ledger in HISTORY:
        ledger = root / relative_ledger
        with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as database:
            requests = database.execute(
                """
                SELECT a.receipt, a.request, a.request_hash, a.kind
                FROM attempt a JOIN outcome o USING(id)
                WHERE a.stage = 'C' AND o.status = 200
                ORDER BY a.id
                """
            ).fetchall()
        for receipt, request, request_hash, kind in requests:
            answer_path = root / "terra" / receipt / "C.json"
            if not answer_path.is_file():
                continue
            answer = read_json(answer_path)
            if answer["wire_sha256"] != request_hash:
                continue
            if sha256(request) != request_hash:
                raise ValueError(f"Historical C request hash mismatch: {receipt}")
            packet = json.loads(json.loads(request)["input"])
            if kind == "format_repair" or "prior_submission" in packet:
                packet = packet["input"]
            if set(packet) != {"issuer_evidence", "candidates"}:
                raise ValueError(f"Unexpected historical C payload fields: {receipt}")
            private = read_json(root / "issuers" / receipt / "c_private.json")
            if receipt in packets:
                raise ValueError(f"Multiple accepted historical C inputs: {receipt}")
            packets[receipt] = (packet, private, ledger.relative_to(REPO).as_posix(), request_hash)
    return packets


def normalized_name(name):
    name = unicodedata.normalize("NFKC", name).upper()
    name = re.sub(r"\(주\)|주식회사|\bLIMITED\b|\bCO\.?\s*,?\s*LTD\.?\b", "", name)
    return re.sub(r"\W+", "", name)


def source_candidate(dataset_case, name_key):
    basename = name_key["src_dir"]
    path = dataset_case / "peers" / basename / "meta.json"
    if not path.is_file():
        path = dataset_case / (basename + "_meta.json")
    return read_json(path)


def candidate_crosswalk(key, private, packet, source_case):
    names = defaultdict(set)
    corp_codes = defaultdict(set)
    codes_by_ticker = {
        row["ticker"]: row["corp_code"]
        for row in private.get("candidate_documents", {}).values()
        if row.get("ticker") and row.get("corp_code")
    }
    for old_candidate in packet["candidates"]:
        candidate_id = old_candidate["candidate_id"]
        link = private["links"][candidate_id]
        name = link.get("peer") or link["name"]
        names[normalized_name(name)].add(candidate_id)
        code = codes_by_ticker.get(link.get("ticker"))
        if code:
            corp_codes[code].add(candidate_id)
    crosswalk = {}
    for candidate in key["pool"]:
        source = source_candidate(source_case, candidate)
        by_name = names[normalized_name(candidate["real"])]
        by_code = corp_codes[source.get("corp_code")]
        matches = by_name | by_code
        if len(matches) > 1:
            raise ValueError(f"Ambiguous historical C candidate match: {source_case.name}, {candidate['label']}")
        if matches:
            crosswalk[candidate["label"]] = next(iter(matches))
    if len(set(crosswalk.values())) != len(crosswalk):
        raise ValueError(f"Modern candidates share one historical C ID: {source_case.name}")
    return crosswalk


def c1_questions(case, crosswalk):
    questions = []
    for row in read_csv(case / "문항_C2_기본.csv"):
        label = row["대상"]
        if row["종류"] not in {"P적합성", "P요건"} or label not in crosswalk:
            continue
        old_id = crosswalk[label]
        label_prefix = f"[{label}] "
        if not row["질문"].startswith(label_prefix):
            raise ValueError(f"Unrecognized blinded C2 question: {row['item_id']}")
        question = row["질문"].removeprefix(label_prefix).replace("자료 3절에 공시된", "자료에 공시된")
        questions.append({**row, "대상": old_id, "질문": f"[{old_id}] {question}"})
    if len(questions) != 2 * len(crosswalk):
        raise ValueError(f"Unmatched C1 P question pair: {case.name}")
    return questions


def packet_evidence(packet):
    evidence = list(packet["issuer_evidence"])
    for candidate in packet["candidates"]:
        for field in ("business", "financials", "multiples"):
            evidence.extend(candidate[field])
    ids = [row["evidence_id"] for row in evidence]
    if len(ids) != len(set(ids)) or not all(re.fullmatch(r"E[0-9]+", item) for item in ids):
        raise ValueError("Unexpected historical C citation IDs")
    return evidence


def literal_identity_occurrences(evidence, issuer, private):
    names = {"발행사 X": issuer}
    names.update({candidate_id: row.get("peer") or row["name"] for candidate_id, row in private["links"].items()})
    occurrences = {}
    for label, name in names.items():
        name = re.sub(r"\(주\)|㈜|주식회사", "", name).strip()
        if len(name) < 2:
            continue
        pattern = r"[\s]*".join(map(re.escape, name.split()))
        hits = [row["evidence_id"] for row in evidence if re.search(pattern, row["text"], re.IGNORECASE)]
        if hits:
            occurrences[label] = hits
    return occurrences


def prepare(dataset, original_index, output):
    original_cases = {row["rcept_no"]: row for row in read_csv(original_index)}
    packets = historical_packets()
    results = []
    for company in read_csv(dataset / "기업목록.csv"):
        receipt = company["접수번호"]
        folder = company["폴더"]
        entry = {"folder": folder, "receipt": receipt, "role": company["용도"]}
        results.append(entry)
        if company["용도"] == "제외":
            entry["status"] = "excluded"
            continue
        if receipt not in packets:
            entry["status"] = "no_accepted_historical_C"
            continue
        packet, private, ledger, wire_sha = packets[receipt]
        original_path = REPO / "extra dataset" / f"IPO_dataset_{receipt[:4]}" / "IPO_dataset/cases"
        original_path /= original_cases[receipt]["case_id"]
        key = read_json(dataset / "_연구자전용" / folder / "정답키.json")
        crosswalk = candidate_crosswalk(key, private, packet, original_path)
        questions = c1_questions(dataset / "cases" / folder, crosswalk)
        evidence = packet_evidence(packet)
        packet_bytes = json_bytes(packet)
        entry.update({
            "status": "ready" if questions else "no_matched_P_items",
            "source_ledger": ledger,
            "historical_wire_sha256": wire_sha,
            "packet_sha256": sha256(packet_bytes),
            "crosswalk": crosswalk,
            "matched_items": len(questions),
            "possible_inherited_literal_identity_occurrences": literal_identity_occurrences(evidence, key["issuer"], private),
        })
        # A zero-overlap packet stays in the original ledger and is not runnable here.
        if questions:
            stream = StringIO(newline="")
            writer = csv.DictWriter(stream, fieldnames=QUESTION_FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(questions)
            destination = output / folder
            write_frozen(destination / "C1_패킷.json", packet_bytes)
            write_frozen(destination / "문항_C1.csv", stream.getvalue().encode("utf-8"))
            write_frozen(destination / "C1_비교명세.json", json_bytes({
                "items": [row["item_id"] for row in questions],
                "citation_ids": [row["evidence_id"] for row in evidence],
            }))
    write_frozen(output / "manifest.json", json_bytes({
        "purpose": "C1 transfer baseline from successful historical C calls. Researcher-only.",
        "scope": "Only modern P FIT/REQ items whose candidates appear in the historical C packet. No I option comparisons.",
        "historical_masking": "The decoded historical evidence payload is unchanged. Possible already-present literal identifiers are recorded by evidence ID as a historical masking limitation.",
        "companies": results,
    }))
    for role in ("시범", "본실험"):
        cohort = [row for row in results if row["role"] == role]
        ready = [row for row in cohort if row["status"] == "ready"]
        print(f"{role}: C1 {len(ready)}/{len(cohort)}곳, 짝 P 문항 {sum(row['matched_items'] for row in ready)}개")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--original-index", type=Path, default=REPO / "extra dataset/IPO_dataset_목록_설명/IPO_dataset/index.csv")
    parser.add_argument("--output", type=Path, default=REPORTS / "c2_redesign/c1")
    args = parser.parse_args()
    prepare(args.dataset, args.original_index, args.output)


if __name__ == "__main__":
    main()
