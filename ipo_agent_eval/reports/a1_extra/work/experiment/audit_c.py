"""Recheck the exact released C inputs against their independently stored sources."""

import json
import re
from collections import Counter

from prepare_c import BASE, ROOT, ROSTER, CONTACT, DISALLOWED, digest, fitz, market, prep, read, load_packet


def compact(text):
    return "".join(text.split()).casefold()


def check_excerpt(record, cutoff):
    if "original_pdf" in record:
        path = ROOT / record["original_pdf"]
        assert digest(path.read_bytes()) == record["sha256"], path
        assert record["published"] == cutoff, path
        with fitz.open(path) as pdf:
            page = pdf[record["physical_page"] - 1].get_text(sort=True)
        assert compact(record["quote"]) in compact(page), (path, record["physical_page"])
        return "issuer_pdf"

    assert record["published"].replace("-", "") < cutoff.replace("-", ""), record["published"]
    if "workspace_snapshot" in record:
        path = ROOT.parent / record["workspace_snapshot"]
        assert digest(path.read_bytes()) == record["sha256"], path
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        line = int(record["location"].rsplit(" line ", 1)[1])
        assert record["receipt"] in lines[0] and record["quote"] == lines[line - 1], (path, line)
        return "supplied_own_document"

    path = BASE / record["snapshot"]
    assert digest(path.read_bytes()) == record["sha256"], path
    body = market.html(path.read_bytes())
    assert compact(record["quote"]) in compact(body.get_text(" ", strip=True)), path
    return "official_own_document"


def audit(folder, canonical):
    receipt = folder.name
    status = read(folder / "c_status.json")
    if not status["ready"]:
        return {"receipt": receipt, "ready": False, "reasons": status["reasons"]}
    original = BASE / "issuers" / receipt
    population = {r["id"] for r in read(original / "basis_release.json")["items"] if r["family"] == "J2"}
    packet, ids = load_packet(folder / "c.json", status["sha256"])
    private = read(folder / "c_private.json")
    assert set(private["sources"]) == ids
    assert set(private["links"]) == {candidate["candidate_id"] for candidate in packet["candidates"]}
    candidates = list(private["links"].values())
    assert len({record["ticker"] for record in candidates}) == len(candidates)
    assert [record["ticker"] for record in candidates] == sorted(
        (record["ticker"] for record in candidates), key=lambda ticker: digest(f"{receipt}/{ticker}".encode()))
    assert sum(candidate["supplementary"] for candidate in candidates) == 1
    assigned = {candidate["item_id"] for candidate in candidates if not candidate["supplementary"]}
    assert assigned <= population
    assert status["original_with_business"] == len(assigned)
    wire = list(packet["issuer_evidence"])
    for candidate in packet["candidates"]:
        assert 0 < len(candidate["business"]) <= 2 and len(candidate["financials"]) <= 2 and not candidate["multiples"]
        wire += candidate["business"] + candidate["financials"]
    source_counts = Counter()
    for excerpt in wire:
        source = private["sources"][excerpt["evidence_id"]]
        assert excerpt["text"] == source["masked_excerpt"] and len(excerpt["text"]) <= 350
        assert not DISALLOWED.search(excerpt["text"]) and not CONTACT.search(excerpt["text"])
        for candidate in candidates:
            for identity in (candidate["ticker"], candidate["name"]):
                assert not re.search(prep.alias_pattern(identity), excerpt["text"], re.I), (receipt, identity)
        source_counts[check_excerpt(source, private["cutoff"])] += 1
    if canonical:
        assert not source_counts["supplied_own_document"]
    return {"receipt": receipt, "ready": True, "sha256": status["sha256"], "excerpts": sum(source_counts.values()),
            "originals_with_business": len(assigned), "source_checks": source_counts,
            "selection_rule": status.get("selection_rule", "canonical_historical_order")}


def main():
    audits = {}
    enrolled = [row["receipt"] for row in read(ROSTER)["records"]]
    for kind, directory in (("canonical", BASE / "issuers"), ("exploratory", BASE / "exploratory/issuers")):
        records = []
        for receipt in enrolled:
            status = directory / receipt / "c_status.json"
            if not status.is_file():
                records.append({"receipt": receipt, "ready": False, "reasons": ["no C preparation decision"]})
                continue
            try:
                records.append(audit(status.parent, kind == "canonical"))
            except (AssertionError, OSError, ValueError, KeyError) as error:
                records.append({"receipt": status.parent.name, "ready": False, "audit_error": repr(error)})
        audits[kind] = records
    (BASE / "c_input_audit.json").write_text(json.dumps(audits, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for kind, records in audits.items():
        print(kind, sum(row["ready"] for row in records), "ready source checks", flush=True)
        print({row["receipt"]: row["audit_error"] for row in records if "audit_error" in row}, flush=True)


if __name__ == "__main__":
    main()
