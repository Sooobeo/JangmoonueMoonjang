from pathlib import Path
import json
import sys
from collections import Counter
from statistics import mean
from scripts.a1_triz_natural import OUT,NAT,read
from scripts.current_persona_time import verify_answer,REVIEW
from jsonschema import validate
def main():
    old=read(OUT/"experiment/paired.json")["rows"]
    new=read(NAT/"결과.json")["records"]
    rows={};work={}
    for source,data in (("historical",old),("november",new)):
        subset={}
        for r in data:
            issuer=r["issuer"]
            methods={}
            for arm in ("rule","without","with"):
                armname={"with":"with_signal"}.get(arm,arm) if source=="historical" else arm
                if source=="historical":
                    entry=r.get(armname) or r[arm]
                    picks=entry["operating"]
                else:
                    entry=r["arms"].get(arm)
                    if not entry:continue
                    picks=entry["operating"]
                times=[]
                for k in picks:
                    folder=OUT/"proxy/timing"/k[:14]/k
                    path=folder/"recovered_timing.json" if (folder/"recovered_timing.json").exists() else folder/"timing.json"
                    result=read(path)
                    times.append(result.get("whole_seconds"))
                    work[k]={"valid":result["valid_review"],"seconds":result.get("whole_seconds"),"recovered":path.name.startswith("recovered")}
                methods[arm]={"items":picks,"seconds":sum(times) if all(t is not None for t in times) else None}
            subset[issuer]=methods
        complete=[v for v in subset.values() if all(v.get(a,{}).get("seconds") is not None for a in ("rule","without","with"))]
        rows[source]={"firms":subset,"complete":len(complete),"totals":{a:sum(x[a]["seconds"] for x in complete) for a in ("rule","without","with")}}
    out={"groups":rows,"work_items":work,"valid":sum(v["valid"] for v in work.values()),"distinct":len(work),
         "actual_human_time":None,"model_notes":"Independent CLI reviewer per unique original item. Duplicate routing shares a review. Elapsed includes failed attempts and processing, not a comparably paced human. No overlap with ranking service cost."}
    all_reviews={}
    for f in (OUT/"proxy/timing").rglob("timing.json"):
        folder=f.parent
        rec=read(folder/"recovered_timing.json") if (folder/"recovered_timing.json").exists() else read(f)
        follow=folder/"independent_followup.json"
        if follow.exists():
            reply=read(follow)
            validate(reply,REVIEW)
            verify_answer(reply,read(folder/"request.json")["input"]["original_physical_pages"])
        all_reviews[rec["item"]]={"completed":rec["valid_review"] or follow.exists(),
              "timed":rec["valid_review"],"supplemental_reviewer":follow.exists(),
              "membership":"primary" if rec["item"] in work else "sensitivity"}
    out["all_reviews"]=all_reviews
    out["all_reviews_completed"]=sum(r["completed"] for r in all_reviews.values())
    out["all_reviews_timed"]=sum(r["timed"] for r in all_reviews.values())
    (OUT/"proxy/summary.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(out["distinct"],out["valid"],{k:v["totals"] for k,v in rows.items()})
if __name__=="__main__":main()

