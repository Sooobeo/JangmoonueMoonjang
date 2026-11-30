"""Locate item-specific citation failures in the two original, independent first submissions."""
import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent / "experiment"


def read(path):
    return json.loads(path.read_bytes())


def first_submission(folder, allowed, pages):
    attempt = folder / "attempt-1"
    log = attempt / "stdout.jsonl"
    closed = read(attempt / "closed.json")
    assert not closed["tool_events"] and len(closed["sessions"]) == 1
    messages = []
    for line in log.read_bytes().splitlines():
        event = json.loads(line)
        item = event.get("item", {})
        if event["type"] == "item.completed" and item["type"] == "agent_message":
            messages.append(json.loads(item["text"]))
    assert len(messages) == 1
    rows = {r["item_id"]: r for r in messages[0]["items"]}
    assert len(rows) == len(messages[0]["items"]) and set(rows) == set(allowed)
    checks = {}
    for item_id, row in rows.items():
        page = row["physical_page"]
        quote = "".join(row["quote"].split())
        exact = bool(quote) and quote in "".join(pages.get(str(page), "").split())
        checks[item_id] = {"allowed": page in allowed[item_id], "match":exact,
                           "reason_present":bool(row["reason"].strip()), "claimed_page":page}
    return closed["sessions"][0], hashlib.sha256(log.read_bytes()).hexdigest(), checks


def main():
    result = []
    for issuer in read(HERE.parent / "enrollment/roster.json")["records"]:
        receipt = issuer["receipt"]
        blind = EXP / "blind" / receipt
        if (blind / "sealed.json").is_file():
            continue
        items = read(EXP / "issuers" / receipt / "items.json")
        allowed = {r["id"]: r["pages"] for r in items}
        pages = read(EXP / "issuers" / receipt / "grading.json")["pages"]
        attempts = [first_submission(blind / role, allowed, pages) for role in ("first","second")]
        assert attempts[0][0] != attempts[1][0]
        counts = Counter()
        offenders = []
        for item_id in allowed:
            for idx, (_, _, checks) in enumerate(attempts, start=1):
                meta = checks[item_id]
                if not (meta["allowed"] and meta["match"] and meta["reason_present"]):
                    offenders.append({"item":item_id,"reader":idx,"allowed_pages":allowed[item_id],**meta})
            counts["both_citations_valid"] += all(
                checks[item_id]["allowed"] and checks[item_id]["match"] and checks[item_id]["reason_present"]
                for _, _, checks in attempts)
        result.append({"issuer":issuer["issuer"],"receipt":receipt,"ungraded_items":len(items),
                       **counts,"first_submission_hashes":[r[1] for r in attempts],"invalid_citations":offenders})
    payload = {"scope":"기업 기준표가 결측인 모든 기업의 두 독립 채점자 최초 제출만 사용했다. 문항의 인용 적격성만 확인하며, 원래 등급이나 성과 지표를 재구성하지 않는다.",
               "cases":result,"ungraded_items":sum(r["ungraded_items"] for r in result),
               "both_citations_valid":sum(r["both_citations_valid"] for r in result)}
    (HERE / "grade_missingness.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf8")
    print({k:v for k,v in payload.items() if k not in ("cases","scope")})


if __name__ == "__main__":
    main()
