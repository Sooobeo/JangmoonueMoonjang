"""Enroll new IPO filings from the local extra dataset without opening study outcomes."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import fitz
import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader


ROOT = Path(__file__).resolve().parents[1]
EXTRA = ROOT.parent / "extra dataset"
OUT = ROOT / "reports/a1_extra/work/enrollment"
INDEX = EXTRA / "IPO_dataset_목록_설명/IPO_dataset/index.csv"
DART = "https://dart.fss.or.kr"
TITLE = "증권신고서(지분증권)"
PLAN = {
    "version": "a1-extra-enrollment-v1",
    "source_window": ["2025-01-01", "2026-10-31"],
    "calibration_window": ["2026-01-01", "2026-08-31"],
    "calibration_backfill": "If 2026 calibration yields fewer than 8 eligible issuers, add the "
                            "latest verified eligible 2025 cases in reverse receipt order up to 8.",
    "confirmation_window": ["2026-09-01", "2026-10-31"],
    "selection": "Chronological (filing date, receipt), earliest initial filing per issuer. "
                 "Locally available A grade, index PER family, source-confirmed historical-results PER, "
                 "and prior evaluated issuers excluded. Prior peer exposures only recorded.",
    "calibration_target": "8–12 eligible issuers; freeze eligible count without outcome-based replacement.",
    "confirmation_target": "Census of eligible September–October 2026 local source window. "
                           "Treat as a descriptive confirmation cohort until numerical gates are met.",
    "outcome_inputs_allowed": False,
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if path.exists() and path.read_bytes() == blob:
        return
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_bytes(blob)
    pending.replace(path)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def compact(text):
    return re.sub(r"\s+", "", text)


def prior_exposures():
    reports = ROOT / "reports"
    original = read_json(reports / "a1_current/official/enrollment_expansion/roster.json")["rows"]
    later = read_json(reports / "a1_triz_reset/reviews/natural/extension_documents.json")
    targeted = read_json(reports / "a1_postmortem/work/agreement/신규_원문_검증.json")["원문"]
    prior_identity = read_json(
        reports / "a1_triz_reset/reviews/법인과_후보_중복_대조.json"
    )["historical_identity_rows"]
    receipts = {r["receipt"] for r in original + later} | {r["접수번호"] for r in targeted}
    codes = {r["corp_code"] for r in original + later}
    names = {r["issuer"] for r in original + later} | {r["기업명"] for r in targeted}
    peer_names, peer_codes = set(), set()
    for row in prior_identity:
        if "발행사" in row["role"]:
            if row["corp_code"]:
                codes.add(row["corp_code"])
            names.add(row["name"])
        else:
            if row["corp_code"]:
                peer_codes.add(row["corp_code"])
            peer_names.add(row["name"])
    return receipts, codes, names, peer_codes, peer_names


def inventory():
    prior_receipts, prior_codes, prior_names, peer_codes, peer_names = prior_exposures()
    with INDEX.open(encoding="utf-8-sig", newline="") as stream:
        source = [r for r in csv.DictReader(stream) if r["rcept_dt"][:4] in {"2025", "2026"}]
    prior_codes.update(
        row["corp_code"] for row in source
        if row["rcept_no"] in prior_receipts or row["corp_name"] in prior_names
    )
    seen_codes = set()
    records = []
    for row in sorted(source, key=lambda r: (r["rcept_dt"], r["rcept_no"])):
        receipt, code, issuer = (row[k] for k in ("rcept_no", "corp_code", "corp_name"))
        when = date(int(receipt[:4]), int(receipt[4:6]), int(receipt[6:8])).isoformat()
        if when.replace("-", "") != row["rcept_dt"]:
            raise ValueError(f"Date/index mismatch for {receipt}")
        case_folder = EXTRA / f"IPO_dataset_{when[:4]}/IPO_dataset/cases" / row["case_id"]
        cohort = "calibration" if when <= PLAN["calibration_window"][1] else "confirmation"
        case = {
            "case_id": row["case_id"], "issuer": issuer, "corp_code": code,
            "receipt": receipt, "date": when, "date_kst": when, "cohort": cohort,
            "official_source_url": f"{DART}/dsaf001/main.do?rcpNo={receipt}",
            "candidate_features": {k: row[k] for k in (
                "main_method", "probe_grade", "n_peers_final", "n_peers_with_fin",
                "n_final_unmatched", "attempt", "n_attempts",
            )},
            "issuer_seen_as_prior_peer": code in peer_codes or issuer in peer_names,
        }
        if not case_folder.is_dir():
            status = "local_case_missing"
        elif receipt in prior_receipts or code in prior_codes or issuer in prior_names or (
            row["overlap_existing37"] == "True" or row["dev_used"] == "True"
        ):
            status = "previous_issuer_overlap"
        elif code in seen_codes:
            status = "later_attempt_same_issuer"
        elif row["main_method"].split("(")[0] != "PER":
            status = "outside_index_PER_family"
        elif row["probe_grade"] != "A":
            status = "outside_index_grade_A"
        else:
            status = "source_review_pending"
            # The provided summary rows are suitable for triage. An included
            # case must still be checked against the physical DART original.
            pricing = next(case_folder.glob("A0_*/01_*.md")).read_text(encoding="utf-8")
            summary = re.search(r"(?m)^\|\s*적용\s*재무수치\s*\|\s*(.*?)\s*\|", pricing)
            if summary and summary.group(1).startswith("추정치"):
                status = "local_summary_forecast_outside_scope"
                case["local_screen_basis"] = summary.group(1)
        seen_codes.add(code)
        if case_folder.is_dir():
            meta = read_json(case_folder / "meta.json")
            case["prior_peer_overlap_in_final_candidates"] = [
                {"corp_code": p.get("corp_code"), "name": p["name"]}
                for p in meta["peers"] if p["status"].startswith("최종")
                and (p.get("corp_code") in peer_codes or p["name"] in peer_names)
            ]
        records.append({**case, "status": status})
    return records


def download_original(case):
    receipt = case["receipt"]
    path = OUT / "originals" / f"{receipt}.pdf"
    provenance_path = OUT / "source_provenance" / f"{receipt}.json"
    if path.is_file() and provenance_path.is_file():
        provenance = read_json(provenance_path)
        if digest(path.read_bytes()) != provenance["pdf_sha256"]:
            raise ValueError(f"Archived PDF hash mismatch for {receipt}")
        return path, provenance

    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=60, follow_redirects=True) as client:
        response = client.get(case["official_source_url"])
        response.raise_for_status()
        landing = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        target_title = f'{case["issuer"]}/{TITLE}/{case["date"].replace("-", ".")}'
        if landing.title.get_text(strip=True) != target_title:
            raise ValueError(f"Official DART title differs for {receipt}")
        corp_codes = set(re.findall(r"openCorpInfoNew\('(\d{8})'", response.text))
        if corp_codes != {case["corp_code"]}:
            raise ValueError(f"Official DART issuer code unconfirmed for {receipt}")
        originals = []
        for option in landing.select("#family option"):
            value = re.fullmatch(r"rcpNo=(\d{14})", option.get("value", ""))
            title = " ".join(option.stripped_strings).split(maxsplit=1)
            if value and len(title) == 2 and compact(title[1]) == TITLE:
                originals.append(value[1])
        if originals != [receipt]:
            raise ValueError(f"Initial DART report family unconfirmed for {receipt}")

        docs = set(re.findall(r"openPdfDownload\('" + receipt + r"',\s*'(\d+)'", response.text))
        if len(docs) != 1:
            raise ValueError(f"Expected one official PDF document number for {receipt}")
        dcm = docs.pop()
        params = urlencode({"rcp_no": receipt, "dcm_no": dcm})
        menu = f"{DART}/pdf/download/main.do?{params}"
        url = f"{DART}/pdf/download/pdf.do?{params}"
        pdf = client.get(url, headers={"Referer": menu})
        pdf.raise_for_status()
    if not pdf.content.startswith(b"%PDF-"):
        raise ValueError(f"DART returned a non-PDF for {receipt}")
    if path.exists():
        if path.read_bytes() != pdf.content:
            raise ValueError(f"Existing bytes differ from official DART PDF for {receipt}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(pdf.content)
    provenance = {
        "official_source_url": case["official_source_url"], "official_title": target_title,
        "document_no": dcm, "pdf_url": url, "family_earliest_receipt": receipt,
        "official_corp_code": case["corp_code"], "pdf_bytes": len(pdf.content),
        "pdf_sha256": digest(pdf.content), "pdf_path": path.relative_to(ROOT).as_posix(),
    }
    dump(provenance_path, provenance)
    return path, provenance


def locate_source(path, case):
    """Capture the cover and candidate pricing pages for independent human selection."""
    display_date = date.fromisoformat(case["date"])
    date_text = rf"{display_date.year}년0?{display_date.month}월0?{display_date.day}일"
    cover_page, ipo_page, candidates = None, None, []
    with fitz.open(path) as pdf:
        sections = [page for _, title, page in pdf.get_toc()
                    if "인수인의 의견" in title and "분석기관의 평가의견" in title]
        valuation_pages = range(len(pdf)) if not sections else range(
            sections[0] - 1, min(len(pdf), sections[0] + 7)
        )
        for offset in sorted(set(range(min(70, len(pdf)))) | set(valuation_pages)):
            if cover_page and ipo_page and offset not in valuation_pages:
                continue
            page = pdf[offset]
            text = page.get_text()
            flat = compact(text)
            if not cover_page and offset < 15 and (
                "금융위원회귀중" in flat and compact(case["issuer"]) in flat and re.search(date_text, flat)
            ):
                cover_page = offset + 1
            if not ipo_page and offset < 70 and re.search(
                r"(코스닥|유가증권)시장.{0,35}(상장.{0,20}(공모|모집)|상장을(위한|목적))", flat
            ):
                ipo_page = offset + 1
            if offset not in valuation_pages:
                continue
            if not ("PER" in flat and ("주당평가가액" in flat or "평가모형" in flat)
                    and ("당기순이익" in flat or "적용재무수치" in flat)):
                continue
            text = page.get_text(sort=True)
            lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
            for marker in ("적용재무수치", "적용당기순이익", "적용순이익", "주당평가가액산출"):
                for i, line in enumerate(lines):
                    if marker in compact(line):
                        candidates.append({"page": offset + 1, "marker": marker,
                                           "excerpt": " ".join(lines[max(0, i - 1):i + 6])[:750]})
                        break
            if not any(row["page"] == offset + 1 for row in candidates):
                lines_of_interest = [
                    line for line in lines if re.search(r"순이익|실적치|추정치|평가가액", line)
                ]
                candidates.append({"page": offset + 1, "marker": "관계어",
                                   "excerpt": " ".join(lines_of_interest[:7])[:750]})
        return {"pdf_pages": len(pdf), "cover_page": cover_page, "ipo_page": ipo_page,
                "valuation_candidates": candidates}


def intake_one(case):
    try:
        path, provenance = download_original(case)
        screen = locate_source(path, case)
        record = {**case, **provenance, **screen, "status": "source_review_pending"}
    except (httpx.HTTPError, OSError, ValueError, RuntimeError, AttributeError) as exc:
        record = {**case, "status": "source_check_failed", "reason": str(exc)}
    print(case["receipt"], case["issuer"], record["status"], flush=True)
    return record


def inspect_history(record, review):
    path = ROOT / record["pdf_path"]
    if digest(path.read_bytes()) != record["pdf_sha256"]:
        raise ValueError(f'Archived PDF hash mismatch for {record["receipt"]}')
    if not record["cover_page"] or not record["ipo_page"]:
        raise ValueError(f'Cover or IPO purpose locator missing for {record["receipt"]}')
    terms = [compact(term) for term in review["terms"]]
    if len(terms) < 2 or len(set(terms)) != len(terms):
        raise ValueError("Each valuation conclusion needs distinct source anchors")
    physical_page = review["page"]
    with fitz.open(path) as document:
        primary = compact(document[physical_page - 1].get_text(sort=True))
    with path.open("rb") as stream:
        reader = PdfReader(stream)
        secondary = compact(reader.pages[physical_page - 1].extract_text())
        cover = compact(reader.pages[record["cover_page"] - 1].extract_text())
        ipo = compact(reader.pages[record["ipo_page"] - 1].extract_text())
    checks = {
        "official_original_and_hash": (
            record["family_earliest_receipt"] == record["receipt"]
            and record["official_corp_code"] == record["corp_code"]
        ),
        "alternative_pdf_decoder_checks_issuer_and_listing": (
            compact(record["issuer"]) in cover and "금융위원회귀중" in cover
            and ("코스닥시장" in ipo or "유가증권시장" in ipo) and "상장" in ipo
        ),
        "two_pdf_decoders_reproduce_valuation_anchors": all(
            term in primary and term in secondary for term in terms
        ),
    }
    if not all(checks.values()):
        raise ValueError(f"Independent source checks did not pass: {checks}")
    return {**review, "checks": checks}


def freeze(records):
    decisions = read_json(OUT / "source_reviews.json")
    included, all_records = [], []
    for record in records:
        receipt = record["receipt"]
        state = record["status"]
        review = decisions.get(receipt)
        if state == "source_review_pending" and review:
            try:
                eligibility = inspect_history(record, review)
                state = "eligible" if review["decision"] == "historical_per" else review["decision"]
            except (OSError, ValueError, IndexError, RuntimeError) as exc:
                eligibility = {**review, "verification_error": str(exc)}
                state = "independent_verification_failed"
            record = {**record, "eligibility": eligibility, "status": state}
        all_records.append(record)
        if state == "eligible":
            included.append({k: v for k, v in record.items() if k != "valuation_candidates"})
    primary = [row for row in included if row["date"] >= PLAN["calibration_window"][0]]
    backfill = [row for row in included if row["date"] < PLAN["calibration_window"][0]]
    calibration_count = sum(row["cohort"] == "calibration" for row in primary)
    backfill = sorted(backfill, key=lambda row: row["receipt"], reverse=True)
    picked = {row["receipt"] for row in backfill[:max(0, 8 - calibration_count)]}
    included = sorted(
        primary + [row for row in backfill if row["receipt"] in picked],
        key=lambda row: (row["date"], row["receipt"]),
    )
    for row in all_records:
        if row["status"] == "eligible" and row["date"] < PLAN["calibration_window"][0] and row["receipt"] not in picked:
            row["status"] = "eligible_backfill_not_required"
    for cohort in ("calibration", "confirmation"):
        cases = [row for row in included if row["cohort"] == cohort]
        assert len({row["corp_code"] for row in cases}) == len(cases)
    pending = {
        "source_review_pending", "source_check_failed", "independent_verification_failed",
    }
    unique = len({row["corp_code"] for row in included}) == len(included)
    assert unique
    status = "provisional" if any(row["status"] in pending for row in all_records) else "frozen"
    dump(OUT / "roster.json", {
        "status": status, "plan": PLAN, "index_sha256": digest(INDEX.read_bytes()),
        "cohort_counts": dict(Counter(row["cohort"] for row in included)), "records": included,
        "all_dispositions": [
            {k: row[k] for k in ("case_id", "receipt", "issuer", "cohort", "status")}
            for row in all_records
        ],
    })
    print(status, dict(Counter(row["status"] for row in all_records)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("intake", "freeze"))
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    dump(OUT / "selection_protocol.json", PLAN)
    if args.stage == "intake":
        initial = inventory()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            reviewed = {
                row["receipt"]: row for row in pool.map(
                    intake_one, [row for row in initial if row["status"] == "source_review_pending"],
                )
            }
        dump(OUT / "intake.json", [reviewed.get(row["receipt"], row) for row in initial])
    else:
        freeze(read_json(OUT / "intake.json"))


if __name__ == "__main__":
    main()
