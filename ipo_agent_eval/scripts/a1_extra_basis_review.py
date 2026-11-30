"""Review and release W12 physical-source question sets and B calculations."""

import argparse
import hashlib
import json
import re
from decimal import Decimal as D
from pathlib import Path

import fitz
from pypdf import PdfReader

from scripts.a1_extra_enrollment import dump, read_json
from scripts.a1_extra_basis import UNIT


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "reports/a1_extra/work"
ISSUERS = WORK / "experiment/issuers"
REVIEW_FILE = WORK / "experiment/basis_review_sources.json"


def compact(text):
    return re.sub(r"\s+", "", text)


def normalized_name(text):
    return re.sub(r"(주식회사|\(주\)|㈜|[^\w가-힣])", "", text or "").casefold()


def number(raw):
    return D(str(raw).replace(",", ""))


def contains_number(text, needle):
    return bool(re.search(r"(?<![\d.])" + re.escape(str(needle).replace(",", ""))
                          + r"(?!\d|\.\d)", text.replace(",", "")))


def precision(raw):
    return D(1).scaleb(number(raw["value"]).as_tuple().exponent) * UNIT[raw["unit"]]


def verify_value_bounds(values, widths):
    vals = [(values[k], widths[k] / 2) for k in ("income", "multiple", "shares", "price")]
    (income, i_half), (per, p_half), (shares, _), (price, price_half) = vals
    central = income * per / shares
    lower = (income - i_half) * (per - p_half) / shares
    upper = (income + i_half) * (per + p_half) / shares
    return {
        "name": "독립 주당 평가가액 검산", "formula": "적용이익 × 적용 PER ÷ 적용 주식수",
        "published": str(price), "calculated": str(central), "bounds": [str(lower), str(upper)],
        "status": "표시 정밀도에서 일치" if lower <= price + price_half and upper >= price - price_half
        else "표시 정밀도에서 불일치",
    }


def share_check(spec, values, pdf_page):
    if not spec:
        return {"name": "독립 적용주식수 구성 검산", "status": "미확인"}
    page, pieces = spec["page"], spec["components"]
    for label, value in pieces.items():
        if not any(compact(label) in compact(line) and contains_number(line, abs(value))
                   for line in pdf_page(page)):
            raise ValueError(f"Share anchor missing at {page}: {label} {value}")
    total = sum(pieces.values())
    return {"name": "독립 적용주식수 구성 검산", "page": page, "components": pieces,
            "calculated": total, "published": int(values["shares"]),
            "status": "일치" if total == values["shares"] else "불일치"}


def per_check(spec, values, pdf_page):
    page, names = spec["page"], spec["names"]
    parts = spec.get("groups", [{"values": spec.get("values", []), "page": page}])
    pdf_text = "".join(pdf_page(page)) + "".join(pdf_page(page + 1))
    if not all(normalized_name(name) in normalized_name(pdf_text) for name in names):
        raise ValueError(f"At least one actual final valuation peer missing at {page}")
    group_centers = []
    group_bounds = []
    for group in parts:
        vals = [number(v) for v in group["values"]]
        if not vals:
            return {"name": "독립 최종 비교기업 PER 검산", "page": page, "names": names,
                    "status": "개별 배수의 같은 비교 기준 집계 미확인"}
        if not all(contains_number(" ".join(pdf_page(group["page"])), value) for value in group["values"]):
            raise ValueError(f"Peer multiple anchor missing at {group['page']}")
        center = sum(vals) / len(vals)
        half = sum(D(1).scaleb(v.as_tuple().exponent) / 2 for v in vals) / len(vals)
        group_centers.append(center)
        group_bounds.append(half)
    calculated = sum(group_centers) / len(group_centers)
    uncertainty = sum(group_bounds) / len(group_bounds)
    printed = values["multiple"]
    target_radius = D(1).scaleb(printed.as_tuple().exponent) / 2
    return {"name": "독립 최종 비교기업 PER 검산", "page": page, "names": names,
            "groups": parts, "calculated": str(calculated), "published": str(printed),
            "status": "표시 정밀도에서 일치" if abs(calculated - printed) <= uncertainty + target_radius
            else "표시 정밀도에서 불일치"}


def discount_checks(values, raw):
    checks = []
    for end in ("low", "high"):
        k = f"discount_{end}_band"
        calculated = (1 - values[f"band_{end}"] / values["price"]) * 100
        expected = values[k]
        checks.append({"name": f"독립 할인율 역산 {end}", "calculated": str(calculated),
                       "published": str(expected), "status": "표시 정밀도에서 일치"
                       if abs(calculated - expected) <= precision(raw[k]) / 2 else "표시 정밀도에서 불일치"})
    return checks


def source_alternatives(spec, values, items, pdf_page):
    alternatives = []
    for row in spec.get("alternatives", []):
        original = items[row["item"] - 1]
        if not all(compact(term) in compact(" ".join(pdf_page(row["page"]))) for term in row["terms"]):
            raise ValueError(f"Alternative evidence lost from physical page {row['page']}")
        new_income = number(row["income"]) if "income" in row else values["income"] + number(row.get("income_delta", 0))
        new_per = number(row["per"]) if "per" in row else values["multiple"]
        new_shares = number(row["shares"]) if "shares" in row else values["shares"]
        price = new_income * new_per / new_shares
        impact = abs(price - values["price"]) / values["price"]
        alternative = {**row, "item_id": original["id"], "applied_income": str(new_income),
                       "applied_per": str(new_per), "applied_shares": str(new_shares),
                       "alternative_price": str(price), "absolute_relative_change": str(impact)}
        alternatives.append(alternative)
        if row.get("eligible_for_selection"):
            original["impact"] = min(float(impact), original["impact"]) if original["impact"] is not None else float(impact)
    return alternatives


def verified_source_number(key, row, pdf_page, reader, secondary_cache):
    page, line = map(int, row["ref"].split("."))
    if not contains_number(pdf_page(page)[line - 1], row["value"]):
        raise ValueError(f"Wrong physical number: {key} {row}")
    if page not in secondary_cache:
        secondary_cache[page] = reader.pages[page - 1].extract_text()
    if not contains_number(secondary_cache[page], row["value"]):
        raise ValueError(f"Independent PDF decoder cannot recover number {key}")
    return number(row["value"]) * UNIT[row["unit"]], precision(row)


def check_receipt(receipt, spec):
    folder = ISSUERS / receipt
    draft = folder / "basis.json"
    if not draft.exists():
        return "draft_pending"
    basis = read_json(draft)
    source = ROOT / basis["source_pdf"]
    if hashlib.sha256(source.read_bytes()).hexdigest() != basis["sha256"]:
        raise ValueError("Original PDF hash differs")
    findings = []
    updates = spec.get("item_updates", {})
    for i, item in enumerate(basis["items"], 1):
        if fix := updates.get(str(i)):
            findings.append({"item_id": item["id"], "before": {k: item.get(k) for k in fix}, "after": fix})
            item.update(fix)
    peers = [item["target"] for item in basis["items"] if item["family"] == "J2"]
    approved_peers = spec["peer"]["names"]
    if [normalized_name(n) for n in peers] != [normalized_name(n) for n in approved_peers]:
        raise ValueError(f"Draft final peer order/membership differs: {peers} versus {approved_peers}")
    observed_adjustments = [item["target"] for item in basis["items"][7:] if item["family"] == "J1"]
    if observed_adjustments != spec["adjustments"]:
        raise ValueError(f"Draft applied adjustments differ: {observed_adjustments}")

    pdf_cache = {}
    secondary_cache = {}
    with fitz.open(source) as document, source.open("rb") as secondary:
        reader = PdfReader(secondary)

        def pdf_page(p):
            if p not in pdf_cache:
                text = document[p - 1].get_text(sort=True)
                pdf_cache[p] = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
            return pdf_cache[p]

        for item in basis["items"]:
            quote = " ".join(item["quote"].split())
            if not any(quote in " ".join(pdf_page(p)) for p in item["pages"]):
                raise ValueError(f'Physical PDF quote failed verification for {item["id"]}')

        raw = basis["source_numbers"]
        if spec.get("source_number_updates"):
            for key, new in spec["source_number_updates"].items():
                findings.append({"field": key, "before": raw[key], "after": new})
                raw[key] = new
        values, widths = {}, {}
        derived = {}
        for key, row in raw.items():
            if row is not None:
                values[key], widths[key] = verified_source_number(key, row, pdf_page, reader, secondary_cache)
                continue
            components = spec.get("mean_components", {}).get(key)
            if not components:
                raise ValueError(f"Cannot independently verify missing {key}")
            results = [verified_source_number(key, row, pdf_page, reader, secondary_cache)
                       for row in components]
            values[key] = sum(v for v, _ in results) / len(results)
            widths[key] = sum(w for _, w in results) / len(results)
            derived[key] = {"method": "산술평균", "sources": components, "derived": str(values[key])}

        checks = [
            verify_value_bounds(values, widths),
            share_check(spec.get("shares"), values, pdf_page),
            per_check(spec["peer"], values, pdf_page),
            *discount_checks(values, raw),
        ]
        alternatives = source_alternatives(spec, values, basis["items"], pdf_page)

    for confirmed in spec.get("mandatory_items", []):
        item = basis["items"][confirmed["item"] - 1]
        item["mandatory"] = True
        findings.append({"item_id": item["id"], "mandatory_source_confirmation": confirmed["reason"]})
    review = {
        "receipt": receipt, "draft_sha256": hashlib.sha256(draft.read_bytes()).hexdigest(),
        "pdf_sha256": basis["sha256"], "verified_final_peers": approved_peers,
        "verified_applied_adjustments": spec["adjustments"], "corrections": findings,
        "source_observations": spec["notes"], "independent_checks": checks, "alternatives": alternatives,
        "unresolved": spec.get("unresolved", []), "derived_arithmetic_inputs": derived,
    }
    basis["checks"] = checks
    basis["B_scope"] = "물리 PDF 원문과 독립 재계산으로 검증한 실제 적용이익·PER·주식수·주당가격·밴드. 인용 근거와 적용 범위를 basis_review.json에 기록."
    basis["review"] = review
    dump(folder / "basis_review.json", review)
    dump(folder / "basis_release.json", basis)
    return "released"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", nargs="*")
    args = parser.parse_args()
    specs = read_json(REVIEW_FILE)
    for receipt in args.receipts or specs:
        try:
            print(receipt, check_receipt(receipt, specs[receipt]), flush=True)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            print(receipt, type(exc).__name__, exc, flush=True)
