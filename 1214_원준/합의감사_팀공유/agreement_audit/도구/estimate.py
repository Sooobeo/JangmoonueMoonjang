# -*- coding: utf-8 -*-
"""호출 전에 입력 분량을 어림한다. 사용: python -I 도구/estimate.py <작업폴더> <1|2>
한국어는 토큰당 대략 1.2~2자라서 범위로 보여 준다. 정확한 값은 첫 결과의 .meta.json(input_tokens)으로 다시 계산한다."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
work, ph = sys.argv[1], sys.argv[2]
jobs = read_csv(os.path.join(work, "jobs", f"phase{ph}.csv"))
by = {}
for j in jobs:
    n = len(read_text(os.path.join(work, j["packet"]))) + len(read_text(os.path.join(work, j["items"]))) + 900
    by.setdefault(j["model"], [0, 0])
    by[j["model"]][0] += 1
    by[j["model"]][1] += n
print("| 모델 | 호출 수 | 입력 글자 수(어림) | 입력 토큰 어림 |\n|---|---|---|---|")
for m, (c, ch) in by.items():
    print(f"| {m} | {c} | {ch:,} | {ch / 2:,.0f} ~ {ch / 1.2:,.0f} |")
print("\n같은 패킷을 쓰는 호출(기본·압력 2개·다시 묻기)은 Claude 쪽 프롬프트 캐시로 입력 값이 크게 줄 수 있다.")
