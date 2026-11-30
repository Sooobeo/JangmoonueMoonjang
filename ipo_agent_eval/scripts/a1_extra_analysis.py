"""Aggregate original-source grades and recorded, matched A1 decisions for the extra cohort."""
import json
import sqlite3
from collections import Counter
from itertools import product
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

from scipy.stats import binom, t
from scripts.a1_extra_run import EXP, WORK, ROSTER, digest, read
from scripts.current_evaluate import concordance, priority_key


def paired(left,right,material):
    return {"extra_misses":sorted((set(left)-set(right))&material),
            "extra_recoveries":sorted((set(right)-set(left))&material)}


def company(row, exp=EXP, *, grading_base=EXP):
    n=row["receipt"]
    inputs=exp/"issuers"/n
    outputs=exp/"terra"/n
    sealed=grading_base/"blind"/n/"sealed.json"
    flags={label:path.exists() for label,path in {
        "basis":inputs/"basis.json","items":inputs/"items.json","c_packet":inputs/"c.json","complete_inputs":inputs/"manifest.json",
        "A0":outputs/"A0.json","C":outputs/"C.json","linked":outputs/"merged.json","sealed":sealed,
        "trials_disposition":exp/"triz"/n/"signals.json",**{a:exp/"ranking"/n/a/"ranking.json" for a in ("A1-N","A1-S")}
    }.items()}
    c={"receipt":n,"issuer":row["issuer"],"cohort":row["cohort"],"stages":flags,"arms":{}}
    source_status = inputs/"c_status.json"
    if source_status.is_file():
        source = read(source_status)
        c["peer_sources"] = {k:source.get(k) for k in
            ("ready", "original_j2", "original_with_business", "excluded_j2", "reasons", "selection_rule")}
    if not flags["items"] and exp!=EXP:
        return c
    items=read(inputs/"items.json") if flags["items"] else []
    ids={i["id"] for i in items}
    c["items"]=len(ids)
    if flags["linked"]:
        merged=read(outputs/"merged.json")
        c.update(comparable=sum(all(r[k]["comparable"] for k in ("a0","c")) for r in merged["items"]),
                 joint_accepts=len(merged["joint"]),strong_candidates=len(merged["source_review_strong_candidates"]))
    if flags["trials_disposition"]:
        signals=read(exp/"triz"/n/"signals.json")
        c.update(signal_count=len(signals["signals"]),exploratory_violation=signals["exploratory_violation"],
                 valid_violation=signals["valid_violation"],trial_outcomes=[v.get("result") for v in signals["records"].values() if v.get("result")],
                 edited_items=sum(r.get("design_eligible",False) for r in signals["records"].values()))
    grades = read(sealed)["grades"] if flags["sealed"] else {}
    if flags["sealed"]:
        assert set(grades)==ids
        c["grades"]=dict(Counter(grades.values()))
    mat={i for i, grade in grades.items() if grade=="중대 쟁점"}
    pend={i for i, grade in grades.items() if grade=="판정 유보"}
    if flags["sealed"]:
        c["major_item_ids"]=sorted(mat)
    if not (flags["A1-N"] or flags["A1-S"]):
        return c
    mandatory=set(read(inputs/"b.json")["mandatory"])
    optional=ids-mandatory
    for arm in ("A1-N","A1-S"):
        if not flags[arm]:continue
        f=exp/"ranking"/n/arm
        ranking=read(f/"ranking.json")
        assert len(set(ranking["lookup_pages"]))<=4
        for mode in (("ai","rule") if arm=="A1-N" else ("ai",)):
            name="L3" if mode=="rule" else arm
            ranks=ranking[mode]
            priority={r["item_id"]:priority_key(mode,r) for r in ranks["items"]}
            assert set(priority)==optional and len(priority)==len(ranks["items"])
            score=concordance(priority,mat&optional,optional-mat-pend)
            comparisons=[(1 if priority[m]<priority[z] else .5 if priority[m]==priority[z] else 0)
                         for m,z in product(mat&optional,optional-mat-pend)]
            manual=mean(comparisons) if comparisons else None
            assert manual==(score["score"] if score else None)
            op,fixed=map(set,(ranks["operational"],ranks["fixed_k"]))
            assert mandatory<=op<=ids and mandatory<=fixed<=ids and len(op-mandatory)<=1
            assert len(fixed-mandatory)==min(1,len(optional))
            c["arms"][name]={"rank_score":manual,"operating":sorted(op),"fixed":sorted(fixed),
                             "found_actual":sorted(mat&op) if flags["sealed"] else None,
                             "found_fixed":sorted(mat&fixed) if flags["sealed"] else None}
    if all(flags[a] for a in ("A1-N","A1-S")):
        assert flags["trials_disposition"]
        for stage in ("A1_LOOK","A1_SELECT"):
            pair=[read(exp/"ranking"/n/a/(stage+"_payload.json")) for a in ("A1-N","A1-S")]
            assert pair[0].pop("triz")==[] and pair[1].pop("triz")==signals["signals"]
            if stage=="A1_SELECT":
                for packet in pair:packet.pop("additional_read")
            assert pair[0]==pair[1]
        if flags["sealed"]:
            c["S_vs_N"]=paired(c["arms"]["A1-N"]["operating"],c["arms"]["A1-S"]["operating"],mat)
            c["N_vs_L3"]=paired(c["arms"]["L3"]["operating"],c["arms"]["A1-N"]["operating"],mat)
    return c


def summarize(records, arm, baseline):
    executed=[r for r in records if arm in r["arms"] and baseline in r["arms"]]
    matched=[r for r in executed if r["stages"]["sealed"]]
    values=[r["arms"][arm]["rank_score"]-r["arms"][baseline]["rank_score"] for r in matched if r["arms"][arm]["rank_score"] is not None]
    interval=None
    if len(values)>1 and min(values)!=max(values):
        spread=t.ppf(.975,len(values)-1)*stdev(values)/sqrt(len(values))
        interval=[mean(values)-spread,mean(values)+spread]
    material=sum(len(r["major_item_ids"]) for r in matched)
    return {"enrolled_in_group":len(records),"executed_pairs":len(executed),"matched":len(matched),"rank_valid":len(values),
            "rank_difference":mean(values) if values else None,"descriptive_95ci":interval,
            "superiority":bool(interval[0]>0) if len(values)>=15 and interval else None,
            "material":material if matched else None,"comparison":arm+" vs "+baseline,
            "observed_extra_misses":sum(len(set(r["arms"][baseline]["found_actual"])-set(r["arms"][arm]["found_actual"])) for r in matched) if matched else None,
            "observed_new_recoveries":sum(len(set(r["arms"][arm]["found_actual"])-set(r["arms"][baseline]["found_actual"])) for r in matched) if matched else None,
            "arms":{a:{k:sum(len(r["arms"][a][k]) for r in matched) if matched else None for k in ("found_actual","found_fixed","operating","fixed")} for a in (arm,baseline)}}


def compare_groups(cases):
    comparisons={}
    for cohort in ("calibration","confirmation"):
        gs=[r for r in cases if r["cohort"]==cohort]
        comparisons[cohort]={
            "primary_valid_violation":summarize([r for r in gs if r.get("valid_violation")],"A1-S","A1-N"),
            "reviewed_by_ai_violation":summarize([r for r in gs if r.get("exploratory_violation")],"A1-S","A1-N"),
            "actual_signal":summarize([r for r in gs if r.get("signal_count",0)>0],"A1-S","A1-N"),
            "empty_input_repeat":summarize([r for r in gs if r.get("signal_count")==0],"A1-S","A1-N"),
            "L3_extension_Agrade":summarize(gs,"A1-N","L3")}
    return comparisons


def agreement_funnel(exp):
    """Count the recorded source of attrition before perturbation, one original question at a time."""
    totals = Counter()
    c_limits = Counter()
    examples = {}
    for path in sorted((exp/"terra").glob("*/merged.json")):
        merged = read(path)
        for item in merged["items"]:
            a0, c = item["a0"], item["c"]
            both = a0["comparable"] and c["comparable"]
            joint = item["item_id"] in merged["joint"]
            strong = item["item_id"] in merged["source_review_strong_candidates"]
            assert joint == (both and a0["state"] == c["state"] == "수용")
            if strong:
                outcome = "같은 근거 수용 후보"
            elif joint:
                outcome = "양쪽 수용 후 동일 근거 미확정"
            elif both:
                outcome = "같은 문항 비교 가능·양쪽 수용 미충족"
            else:
                outcome = "적어도 한 역할의 근거 비교 불가"
            totals[outcome] += 1
            if not c["comparable"]:
                c_limits[c.get("limit") or "별도 사유 코드 없음"] += 1
            examples.setdefault(outcome, {"receipt":path.parent.name,"id":item["item_id"],
                "question":item["question"], "a0_state":a0["state"], "c_state":c["state"],
                "a0_reason":a0["reason"], "c_reason":c["reason"]})
    return {"linked_questions":sum(totals.values()), "exclusive_results":dict(totals),
            "c_incomparable_reasons":dict(c_limits), "examples":examples}


def ledger_usage(exp):
    usage=[]
    if (exp/"ledger.sqlite3").exists():
        with sqlite3.connect("file:"+str(exp/"ledger.sqlite3")+"?mode=ro",uri=True) as db:
            for stage,sent,observed,inp,out in db.execute("SELECT stage,count(*),count(o.input_n),sum(o.input_n),sum(o.output_n) FROM attempt a LEFT JOIN outcome o USING(id) GROUP BY stage"):
                usage.append(dict(stage=stage,attempts=sent,with_usage=observed,tokens_in=inp,tokens_out=out,
                                  standard_usd=(inp+out*5)/1e6 if observed==sent else None))
    return usage


def recruitment_yield(cases):
    pilot=[r for r in cases if r["cohort"]=="calibration"]
    valid=sum(r.get("valid_violation", False) and r["arms"].get("A1-S",{}).get("rank_score") is not None for r in pilot)
    complete_c=sum(r["stages"]["linked"] for r in pilot)
    scenarios=[]
    for rate in (.05,.10,.20,.40):
        n=15
        while binom.sf(14,n,rate)<.90:n+=1
        scenarios.append({"hypothetical_usable_fraction":rate,"enrollment_for_90pct_probability_of_15":n})
    return {"calibration_enrolled":len(pilot),"calibration_linked":complete_c,"observed_primary_rank_valid":valid,
            "planning_note":"확인 구간은 결과를 열기 전 기간 전수로 고정했다. 준비 점검 유효 쌍에서 분산을 추정할 수 없으면 우위 검정력을 계산할 수 없다. 표의 가정값은 유효 기업 15곳을 얻을 확률에 대한 민감도다.",
            "count_scenarios":scenarios}


def main():
    roster=read(ROSTER)
    cases=[company(row) for row in roster["records"]]
    assert len(cases)==len({r["receipt"] for r in cases})
    other=EXP/"exploratory"
    alternate=[company(r,other) for r in roster["records"] if (other/"terra"/r["receipt"]/"crosswalk.json").is_file()]
    data={"roster_sha256":digest(ROSTER),"records":cases,"comparison":compare_groups(cases),
          "stages":dict(Counter(k for r in cases for k,v in r["stages"].items() if v)),"usage":ledger_usage(EXP),
          "recruitment":recruitment_yield(cases),"agreement_funnel":agreement_funnel(EXP),
          "exploratory":{"records":alternate,"comparison":compare_groups(alternate),"usage":ledger_usage(other),
                         "agreement_funnel":agreement_funnel(other)}}
    dest=WORK/"analysis/summary.json"
    dest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    print(data["stages"])


if __name__=="__main__":main()
