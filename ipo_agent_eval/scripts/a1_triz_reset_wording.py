"""Post-primary sensitivity: specify temperature in the neutral question for Wort."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from random import Random

from scripts import a1_triz_reset_run as run
from scripts.a1_triz_reset_results import score
from scripts.current_evaluate import KOREAN_GRADES


def main():
    main_exp=run.EXP
    run.EXP=main_exp/"wording"
    key="20230912000404-09"
    case=key.split("-")[0]
    original=run.read(run.INPUT)
    spec={"materials":{key:original["materials"][key]},"tasks":[]}
    question="발행사의 공정 온도 제어 기능에 대응하는 기능을 후보가 수행하는지 자료로 확인할 수 있는가? 각 회사 자료가 뒷받침하는 기능과 차이를 제시하라."
    for task in original["tasks"]:
        if task["item"]!=key:
            continue
        packet=spec["materials"][key][task["role"]][task["form"]]
        packet["question"]=question
        spec["tasks"].append({**task,"payload_hash":run.fingerprint(packet)})
    Random(261128).shuffle(spec["tasks"])
    path=run.EXP/"freeze.json"
    spec.update(frozen_utc=run.read(path)["frozen_utc"] if path.exists() else datetime.now(UTC).isoformat(),
                original_sha=run.frozen(run.INPUT),code_sha=run.frozen(Path(__file__)),
                rationale="The broad original question admitted an independent remaining environmental-management overlap. The original directional C response explicitly withdrew temperature overlap, yet formally accepted the broad question. This exploratory replication changes only question wording, pre-specified before any corrected responses.",
                original_explicit_response=run.frozen(main_exp/"calls/trial"/key/"C/directional.json"),
                population="Single previously seen component; retain original primary outcomes, no H2 eligibility.",
                comparison="Both fresh A1 arms after 6 trials; corrected-signal first by registration; same constraints as primary.")
    run.write(path,spec)
    ledger=run.Ledger(run.EXP/"ledger.sqlite3",run.frozen(path))
    assessor=run.Assessor(ledger,run.Transport())
    assessor.specs["TRIZ"]=(run.TRIAL_RULE,run.TRIAL)
    with ThreadPoolExecutor(4) as pool:
        trials=list(pool.map(lambda t:run.trial(assessor,spec,t),spec["tasks"]))
    checks={role:{t["form"]:r.get("expected") for t,r in zip(spec["tasks"],trials) if t["role"]==role} for role in run.ROLES}
    complete=all(x is not None for v in checks.values() for x in v.values())
    status=("원본 또는 응답 미확인" if not complete or not all(v["original"] for v in checks.values()) else
            "양쪽 통과" if all(all(v.values()) for v in checks.values()) else "변형 시험 실패")
    sig={**run.read(main_exp/"signals.json")[key],"role_checks":checks,"result":status}
    run.write(run.EXP/"signals.json",{key:sig})
    arms={name:run.run_rank(assessor,case,name,[sig]) for name in ["with","without"]}
    codes=run.read(run.BASE/"blind"/case/"sealed.json")["grades"]
    ref={k:KOREAN_GRADES[v] for k,v in codes.items()}
    result={"checks":checks,"signal":status,"arms":{arm:(score(r,ref)[0] if "ai" in r else r) for arm,r in arms.items()},
            "usage":ledger.summary(),"primary_unchanged":True}
    run.write(run.EXP/"comparison.json",result)
    print(status,result["usage"])


if __name__=="__main__":
    main()
