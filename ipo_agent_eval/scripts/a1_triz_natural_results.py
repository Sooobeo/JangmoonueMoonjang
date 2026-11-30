"""Compute issuer-level results from saved selectors and independently sealed original grades."""
from collections import Counter
from itertools import combinations
from pathlib import Path
import json
import sqlite3
from statistics import mean

from scripts.a1_triz_natural import NAT, OUT, read, digest
from scripts.current_evaluate import concordance, outcome, pending_rank_bounds, priority_key

def shortcase(case):
    folder=NAT/"issuers"/case
    items=read(folder/"items.json")
    ids={i["id"] for i in items}
    merged=read(NAT/"roles"/case/"merged.json")["items"]
    g=read(NAT/"blind"/case/"sealed.json")["grades"]
    assert set(g)==ids
    mat={k for k,v in g.items() if v=="중대 쟁점"}
    pending={k for k,v in g.items() if v=="판정 유보"}
    mandatory=set(read(folder/"b.json")["mandatory"])
    optional=ids-mandatory
    signals=read(NAT/"signals"/(case+".json"))
    result={"issuer":read(folder/"basis.json")["issuer"],"receipt":case,"item_count":len(items),
            "comparable":sum(all(r[k]["comparable"] for k in ("a0","c")) for r in merged),
            "original_consent":read(NAT/"roles"/case/"accepted_candidates.json"),"signals":signals,
            "signal_exposed":bool(signals),"grades":dict(Counter(g.values())),"material":sorted(mat),
            "pending":sorted(pending),"mandatory":sorted(mandatory),"arms":{}}
    orders={}
    ranks={}
    for arm in ("without","with"):
        path=NAT/"ranking"/case/arm/"ranking.json"
        if not path.exists():
            result.setdefault("failures",{})[arm]=read(path.with_name("failure.json"))
            continue
        rank=read(path)
        ranks[arm]=rank
        for key,mode in [(arm,"ai")]+([("rule","rule")] if arm=="without" else []):
            body=rank[mode]
            rows=body["items"]; keys=[r["item_id"] for r in rows]
            assert not (set(keys)&mandatory) and set(keys)==optional and len(keys)==len(optional)
            priorities={r["item_id"]:priority_key(mode,r) for r in rows}
            assert keys==sorted(keys,key=lambda i:(priorities[i],i))
            orders[key]=priorities
            c=concordance(priorities,mat&optional,optional-mat-pending)
            a={"rank_score":c,"lookup_pages":rank["lookup_pages"] if mode=="ai" else [],
               "operating":body["operational"],"fixed":body["fixed_k"],
               "top_issue":next((i["question"] for i in items if i["id"] in set(body["operational"])-mandatory),None),
               "operator":outcome(set(body["operational"]),mat,pending),"fixed_outcome":outcome(set(body["fixed_k"]),mat,pending)}
            for name in ("fixed","operating"):
                assert set(a[name])>=mandatory and len(set(a[name])-mandatory)<=1
            result["arms"][key]=a
    if set(ranks)=={"with","without"}:
        assert ranks["with"]["rule"]==ranks["without"]["rule"]
        for stage in ("A1_LOOK","A1_SELECT"):
            pair=[read(NAT/"ranking"/case/a/(stage+"_payload.json")) for a in ("without","with")]
            assert pair[0].pop("triz")==[] and pair[1].pop("triz")==signals
            if stage=="A1_SELECT":
                for payload in pair:
                    payload.pop("additional_read")
            assert pair[0]==pair[1]
        left,right=[result["arms"][a] for a in ("without","with")]
        a,b=[set(x["operating"]) for x in (left,right)]
        result["additional_known_miss"]=sorted((a-b)&mat)
        result["additional_known_recovery"]=sorted((b-a)&mat)
        result["net_recovery_bounds"]=[len(b&mat)-len(a&mat)-len((a-b)&pending),len(b&mat)-len(a&mat)+len((b-a)&pending)]
        result["rank_delta"]=right["rank_score"]["score"]-left["rank_score"]["score"] if left["rank_score"] else None
        result["rank_delta_pending"]=pending_rank_bounds({"rule":orders["without"],"ai":orders["with"]},mat&optional,pending&optional)
    return result

def main():
    cases=sorted(d.name for d in (NAT/"issuers").iterdir() if d.is_dir() and d.name.isdecimal())
    records=[shortcase(c) for c in cases]; pools={}
    for label,group in (("signal",[r for r in records if r["signal_exposed"]]),("empty_repeat",[r for r in records if not r["signal_exposed"]])):
        complete=[r for r in group if "failures" not in r]
        valid=[r["rank_delta"] for r in complete if r["rank_delta"] is not None]
        pools[label]={"issuers":len(group),"complete":len(complete),"valid_rank":len(valid),"mean_rank_delta":mean(valid) if valid else None,
            "material_complete":sum(len(r["material"]) for r in complete),
            "known_extra_misses":sum(len(r["additional_known_miss"]) for r in complete),
            "known_extra_recoveries":sum(len(r["additional_known_recovery"]) for r in complete),
            "arms":{a:{"operating_n":sum(len(r["arms"][a]["operating"]) for r in complete),
                       "found":sum(len(r["arms"][a]["operator"]["material_found"]) for r in complete),
                       "fixed_found":sum(len(r["arms"][a]["fixed_outcome"]["material_found"]) for r in complete)} for a in ("rule","without","with")}}
    with sqlite3.connect(NAT/"ledger.sqlite3") as db:
        usage=[dict(zip(["stage","attempts","inputs","outputs","seconds"],row)) for row in db.execute(
            "SELECT a.stage,count(*),sum(o.input_n),sum(o.output_n),sum(o.elapsed) FROM attempt a LEFT JOIN outcome o USING(id) GROUP BY a.stage ORDER BY a.stage")]
    for row in usage:
        row["standard_usd"]=(row["inputs"]+5*row["outputs"])/1e6
    result={"cohort":"2026-11 additional consecutive DART filings","receipts":cases,"records":records,"groups":pools,"ledger_usage":usage,
            "reference_note":"Sealed independent original grades. Signal-exposed and duplicate empty inputs are kept separate."}
    (NAT/"결과.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(pools,ensure_ascii=False))

if __name__=="__main__":
    main()

