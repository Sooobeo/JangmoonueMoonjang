"""Verify methods and published denominators without reading the natural A1 arms."""

from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESET = HERE.parent
REPORTS = RESET.parent


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def main():
    baseline = REPORTS / "a1_main/v1"
    old_files = sorted((baseline/"terra").glob("*/merged.json"))
    both = []
    comparable = []
    all_items = []
    for p in old_files:
        for item in read(p)["items"]:
            all_items.append(item["item_id"])
            a0,c = item["a0"],item["c"]
            if a0["comparable"] and c["comparable"]:
                comparable.append(item["item_id"])
                if a0["state"] == c["state"] == "수용":
                    both.append(item["item_id"])
    assert len(old_files)==33 and len(all_items)==357 and len(comparable)==84 and len(both)==4
    rankings = sorted((baseline/"terra").glob("*/ranking.json"))
    assert len(rankings)==32 and all(read(p)["triz"]==[] for p in rankings)
    original_hash = digest(baseline/"analysis/results.json")
    assert original_hash=="236d44e250052d85e8b9ba34abb827140eaffb02c79051e977ffc0737c71efb7"
    pilot=read(REPORTS/"a1_current/validation_roles/official/triz/audit.json")
    pilot_pass=[k for k,v in pilot["results"].items() if all(all(role.values()) for role in v["checks"].values())]
    assert pilot_pass==["MANYO-01"]
    exp=RESET/"experiment"
    paired=read(exp/"paired.json")
    independent={}
    for mode,detail in (("fixed_k","fixed_outcome"),("operating","operating_outcome")):
        independent[mode]={}
        for arm in ("without","with_signal","rule"):
            selected = sum(len(row[arm][mode]) for row in paired["rows"])
            found = sum(len(row[arm][detail]["material_found"]) for row in paired["rows"])
            independent[mode][arm] = {"found":found,"selected":selected}
            assert paired[mode][arm]==independent[mode][arm]
        assert paired[mode]["material_total"]==sum(len(row["material"]) for row in paired["rows"])
    refs=read(exp/"referrals.json")
    assert [r["decision"]["item_id"] for r in refs] == [i for row in paired["rows"] for i in row["with_signal"]["operating"]]
    assert len(set(r["case"] for r in refs))==4
    opposite=[r["id"] for r in refs if r["a0"]["comparable"] and r["c"]["comparable"] and {r["a0"]["state"],r["c"]["state"]}=={"수용","문제 제기"}]
    assert not opposite
    cross=read(HERE/"natural/public_index_crosscheck.json")
    supplement=read(HERE/"natural/extension_documents.json")
    old_codes={r["corp_code"] for r in read(REPORTS/"a1_current/official/enrollment_expansion/roster.json")["rows"]}
    for rec in supplement:
        assert rec["corp_code"] not in old_codes
        assert min(x["receipt"] for x in rec["family"])==rec["receipt"]
        assert digest(HERE/"natural/filings_source"/(rec["receipt"]+".pdf"))==rec["pdf_sha256"]
    natural=[]
    for b in sorted((RESET/"natural/issuers").glob("*/basis.json")):
        x=read(b)
        items=x["items"]
        assert len({i["id"] for i in items})==len(items)
        ci=read(b.parent/"c.json")
        st=read(b.parent/"c_status.json")
        pr=read(b.parent/"c_private.json")
        assert st["ready"] and st["original_j2"]==sum(i["family"]=="J2" for i in items)
        natural.append({"receipt":x["receipt"],"items":len(items),"candidate_slots":len(ci["candidates"]),
                        "actual_candidates":st["original_j2"],"private_links":len(pr["links"]),"basis_sha256":digest(b)})
    assert sum(r["items"] for r in natural)==47 and sum(r["actual_candidates"] for r in natural)==16
    summary={"old_frozen_sha256":original_hash,"historic_merges":len(old_files),"historic_items":len(all_items),
             "comparable":len(comparable),"mutual_accept":sorted(both),"old_ranking_with_empty_signal":len(rankings),
             "pilot_both_pass":pilot_pass,"pilot_valid_responses":pilot["accounting"]["triz"]["model_calls"],
             "historical_arms_arithmetic":independent,"historical_trigger":{"n":len(refs),"potential_pairs":len(list(combinations(refs,2))),"opposed":opposite,"source_sha256":digest(exp/"referrals.json")},
             "initial_week":{"index_all":cross["index_all_disclosures"],"equity":cross["equity_week"],"first":len(cross["initial_equity_receipts"])},
             "extension_source_pdfs_verified":len(supplement),"extension_roster":natural,
             "read_natural_selection_or_scores":False}
    (HERE/"independent_recheck.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("All history, sampled ranks, natural source and eligibility checks passed.")


if __name__=="__main__":
    main()
