"""Audit original ranks, gold labels, behavior and actual wire bytes after gold lock."""

import itertools
import json
import sqlite3
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAT = HERE.parents[1]/"natural"


def read(p):
    return json.loads(p.read_bytes())


def signed_concordance(order,ties,labels):
    positive = [i for i in order if labels[i]=="중대 쟁점"]
    negative = [i for i in order if labels[i] in {"비중대 쟁점","수용 가능"}]
    pairs=[0.5 if ties[m]==ties[n] else int(order.index(m)<order.index(n)) for m,n in itertools.product(positive,negative)]
    return sum(pairs)/len(pairs) if pairs else None


def one_arm(ranking,arm,labels,must):
    body = ranking[arm]
    entries = body["items"]
    order = [r["item_id"] for r in entries]
    if arm=="ai":
        assert order == [r["item_id"] for r in sorted(entries,key=lambda r:(-r["priority"],r["item_id"]))]
    assert len(order)==len(set(order)) and set(order)==set(labels)
    non=[i for i in order if i not in must]
    candidates=[r["item_id"] for r in entries if r["item_id"] not in must and r["eligible"]]
    fixed=list(must)+non[:1]
    actual=list(must)+candidates[:1]
    assert set(body["fixed_k"])==set(fixed) and set(body["operational"])==set(actual)
    mat={i for i,g in labels.items() if g=="중대 쟁점"}
    pending={i for i,g in labels.items() if g=="판정 유보"}
    ties={r["item_id"]:r["tie_key"] for r in entries}
    return {"concordance":signed_concordance(non,ties,labels),"material_positions":{i:order.index(i)+1 for i in sorted(mat)},
            "tie_values_at_material":{i:ties[i] for i in sorted(mat)},
            "fixed_k":fixed,"fixed_material":sorted(mat.intersection(fixed)),"fixed_pending":sorted(pending.intersection(fixed)),
            "operating":actual,"operating_material":sorted(mat.intersection(actual)),"operating_pending":sorted(pending.intersection(actual)),
            "operating_material_missed":sorted(mat-set(actual)),"waiting":candidates[1:],
            "action_count":dict(Counter(r["action"] for r in entries)) if arm=="ai" else None}


def verify_pair(db,case,signals,raw):
    stages={}
    for stage,fk in [("A1_LOOK","lookup_run"),("A1_SELECT","decision_run")]:
        packs={}; envs={}
        metadata=[]
        for arm in ("with","without"):
            record=raw[arm]
            rid=record[fk]
            req,req_hash,body,body_hash,receipt,label,started=db.execute(
                "SELECT a.request,a.request_hash,o.body,o.body_hash,a.receipt,a.stage,a.started FROM attempt a JOIN outcome o USING(id) WHERE id=?",(rid,)
            ).fetchone()
            assert sha256(req).hexdigest()==req_hash and sha256(body).hexdigest()==body_hash
            assert receipt==case+"/"+arm and label==stage
            request=json.loads(req)
            payload=json.loads(request.pop("input"))
            assert payload==read(NAT/"ranking"/case/arm/(stage+"_payload.json"))
            metadata.append({"arm":arm,"run_id":rid,"request_sha256":req_hash,"response_sha256":body_hash,
                             "response_id":json.loads(body)["id"],"start_epoch":started})
            assert payload.pop("triz")== (signals if arm=="with" else [])
            envs[arm]=request
            packs[arm]=payload
        assert metadata[0]["response_id"]!=metadata[1]["response_id"] and envs["with"]==envs["without"]
        actual_lookup_diff=None
        if stage=="A1_SELECT":
            actual_lookup_diff=packs["with"].pop("additional_read")!=packs["without"].pop("additional_read")
        assert packs["with"]==packs["without"]
        stages[stage]={"wires":metadata,"otherwise_same_except_subsequent_lookup":True,"subsequent_lookup_diff":actual_lookup_diff}
    return stages


def aggregate(rows):
    detail={"n":len(rows),"items":sum(r["items"] for r in rows),
            "known_material":sum(len(r["material"]) for r in rows),"undecided":sum(len(r["pending"]) for r in rows)}
    for mode in ("fixed","operating"):
        detail[mode]={}
        for arm in ("without","with","rule"):
            detail[mode][arm]=sum(len(r[arm][mode+"_material"]) for r in rows)
        detail[mode]["new_missed_vs_without"]=[i for r in rows for i in sorted(set(r["without"][mode+"_material"])-set(r["with"][mode+"_material"]))]
        detail[mode]["new_found_vs_without"]=[i for r in rows for i in sorted(set(r["with"][mode+"_material"])-set(r["without"][mode+"_material"]))]
        detail[mode]["new_missed_vs_rule"]=[i for r in rows for i in sorted(set(r["rule"][mode+"_material"])-set(r["with"][mode+"_material"]))]
    matched=[r["with"]["concordance"]-r["without"]["concordance"] for r in rows if r["with"]["concordance"] is not None and r["without"]["concordance"] is not None]
    detail["valid_rank_n"]=len(matched)
    detail["mean_with_minus_without"]=sum(matched)/len(matched) if matched else None
    return detail


def verify_trials(db):
    plan=read(NAT/"agreement/freeze_v3.json")
    frozen=datetime.fromisoformat(plan["frozen_utc"]).timestamp()
    outcomes={}
    for t in plan["tasks"]:
        key="/".join(("trial",t["item"],t["role"],t["form"]))
        rec=read(NAT/"agreement/calls/trial"/t["item"]/t["role"]/(t["form"]+".json"))
        req,body,started,remote_key=db.execute("SELECT a.request,o.body,a.started,a.receipt FROM attempt a JOIN outcome o USING(id) WHERE id=?",
                                               (rec["attempt"],)).fetchone()
        assert frozen < started and remote_key==key
        assert json.loads(body)["id"]==rec["id"] and sha256(body).hexdigest()==rec["response_sha256"]
        rr=json.loads(req)
        assert rr["model"]=="gpt-6.1-terra" and "previous_response_id" not in rr
        sent=json.loads(rr["input"])
        canonical=json.dumps(sent,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        assert sha256(canonical).hexdigest()==t["payload_hash"]
        outcomes[key]={"attempt":rec["attempt"],"response_id":rec["id"],"payload_sha":t["payload_hash"]}
    assert len(outcomes)==len({v["response_id"] for v in outcomes.values()})==24
    return {"before_first_send_v3":True,"n":len(outcomes),"source_digests":outcomes}


def main():
    db=sqlite3.connect((NAT/"ledger.sqlite3").as_uri()+"?mode=ro",uri=True)
    rows=[]
    for folder in sorted((NAT/"issuers").iterdir()):
        case=folder.name
        b=read(folder/"basis.json"); labels=read(NAT/"blind"/case/"sealed.json")["grades"]
        reviewed=read(NAT/"roles"/case/"merged.json")["items"]
        coaccepts=sorted(r["item_id"] for r in reviewed if all(r[role]["comparable"] and r[role]["state"]=="수용" for role in ("a0","c")))
        assert coaccepts==sorted(read(NAT/"roles"/case/"accepted_candidates.json"))
        signals=read(NAT/"signals"/(case+".json"))
        assert set(s["item_id"] for s in signals)<=set(coaccepts)
        ranks={arm:read(NAT/"ranking"/case/arm/"ranking.json") for arm in ("with","without")}
        assert ranks["with"]["rule"]==ranks["without"]["rule"] and ranks["with"]["mandatory"]==ranks["without"]["mandatory"]
        must=ranks["with"]["mandatory"]
        row={"receipt":case,"issuer":b["issuer"],"items":len(labels),"comparable":sum(all(r[role]["comparable"] for role in ("a0","c")) for r in reviewed),
             "accepted":coaccepts,"signals":signals,"arm_exposure":"signal" if signals else "empty_repeat",
             "material":sorted(i for i,g in labels.items() if g=="중대 쟁점"),"pending":sorted(i for i,g in labels.items() if g=="판정 유보"),
             "wire":verify_pair(db,case,signals,ranks)}
        for arm,rank in ranks.items(): row[arm]=one_arm(rank,"ai",labels,must)
        row["rule"]=one_arm(ranks["with"],"rule",labels,must)
        row["actual_route_role_evidence"]=[{"item":r["item_id"],"a0":r["a0"]["state"],"c":r["c"]["state"],
                                            "a0_reason":r["a0"]["reason"],"c_reason":r["c"]["reason"]}
                                           for r in reviewed if r["item_id"] in row["with"]["operating"]]
        rows.append(row)
    summary={g:aggregate(rs) for g,rs in [("all_enrollment",rows),("signal_exposed",[r for r in rows if r["signals"]]),("empty_repeat",[r for r in rows if not r["signals"]])]}
    assert summary["all_enrollment"]["items"]==47
    published=read(NAT/"결과.json")
    for group,saved in published["groups"].items():
        own=summary[{"signal":"signal_exposed","empty_repeat":"empty_repeat"}[group]]
        assert own["n"]==saved["complete"]==saved["issuers"] and own["valid_rank_n"]==saved["valid_rank"]
        assert abs(own["mean_with_minus_without"]-saved["mean_rank_delta"]) < 1e-12
        assert own["known_material"]==saved["material_complete"]
        for a,metrics in saved["arms"].items():
            assert metrics["found"]==own["operating"][a] and metrics["fixed_found"]==own["fixed"][a]
    output={"stage":"after original grade and source audit seal","method":"원장 송신 바이트와 응답 SHA 대조. 역할별 공동 수용, 같은 점수 동률 0.5, 원문 등급, 같은 K와 실제 이관, 추가 누락을 재계산했다.",
            "natural_result_groups_match":True,"summary":summary,"triz_trials":verify_trials(db),"rows":rows}
    (HERE.parent/"자연결과_독립검산.json").write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(summary,ensure_ascii=False,indent=1))


if __name__=="__main__":
    main()
