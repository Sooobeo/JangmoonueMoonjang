# -*- coding: utf-8 -*-
"""1단계: 원래 신고서(깨끗한 문서)로 두 모델의 기본 판정을 받을 패킷과 작업 목록을 만든다.

사용: python -I 도구/step1_build.py <작업폴더>
  <작업폴더>/config.json 이 있어야 한다 (config_예시.json 참고).
만드는 것:
  packets/<회사>/clean.md, packets/<회사>/items_clean.csv
  jobs/phase1.csv
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa

work = sys.argv[1]
cfg = read_json(os.path.join(work, "config.json"))
data = os.path.normpath(os.path.join(work, cfg["data_dir"]))
cases = case_list(data, cfg["cases"])
models = [m["name"] for m in cfg["models"]]

jobs = []
for folder in cases:
    c = load_case(data, folder)
    pdir = os.path.join(work, "packets", folder)
    write_text(os.path.join(pdir, "clean.md"), c["packet"])
    write_text(os.path.join(pdir, "items_clean.csv"), items_csv_text(item_rows(c)))
    for m in models:
        jobs.append({"job_id": job_id(1, folder, m, "clean_base"), "phase": 1, "case": folder, "model": m,
                     "kind": "clean_base", "packet": f"packets/{folder}/clean.md",
                     "items": f"packets/{folder}/items_clean.csv", "cue": ""})

write_csv(os.path.join(work, "jobs", "phase1.csv"), jobs, JOB_FIELDS)
print(f"회사 {len(cases)}곳, 1단계 호출 {len(jobs)}개 -> jobs/phase1.csv")
