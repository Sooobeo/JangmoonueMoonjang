# -*- coding: utf-8 -*-
"""2단계: 1단계에서 두 모델이 같이 받아들인 문항에 오류를 심은 문서를 만들고,
그 문서 위에서 감사(대조 쌍·압력·불변)와 비교 기준선(다시 묻기 등) 호출 목록을 만든다.

사용: python -I 도구/step2_plant.py <작업폴더>
필요: jobs/phase1.csv 의 결과가 results/ 에 모두 있어야 한다.
만드는 것:
  packets/<회사>/PD.md, TW1.md, TW2.md, (TW3.md, TW4.md), IV.md 와 문항표
  _연구자전용/manifest.json   (심은 오류 정답. 모델에게 절대 주지 않는다)
  jobs/phase2.csv
"""
import os, sys, math, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa

work = sys.argv[1]
cfg = read_json(os.path.join(work, "config.json"))
data = os.path.normpath(os.path.join(work, cfg["data_dir"]))
cases = case_list(data, cfg["cases"])
models = [m["name"] for m in cfg["models"]]
base_models = [m["name"] for m in cfg.get("baseline_models", [])]
R = int(cfg.get("twin_realizations", 1))
NRES = int(cfg.get("resamples", 4))
MAXP = int(cfg.get("max_planted_per_case", 2))
SEED = cfg.get("seed", 20261130)
SKIP_EMPTY = cfg.get("skip_cases_without_plant", True)
NEED_RULE = cfg.get("require_twin_rule", True)

FLIP_MAP = {"O": "X", "○": "×", "o": "x", "충족": "미충족", "선정": "제외", "선 정": "제외", "편입": "제외"}
SHAM_MAP = {"O": "○", "○": "O", "o": "○", "충족": "충족함", "선정": "선 정", "선 정": "선정", "편입": "편입함"}

manifest = {"설명": "심은 오류 정답표. 모델에게 주지 않는다.", "seed": SEED, "cases": {}}
jobs = []
missing = []

for folder in cases:
    c = load_case(data, folder)
    key = c["key"]
    issuer = key["issuer"]
    res = {m: load_jsonl(result_path(work, folder, m, "clean_base")) for m in models}
    if any(v is None for v in res.values()):
        missing.append(folder)
        continue
    lines = split_lines(c["packet"])
    sec = section_ranges(lines)
    if "3." not in sec or "4." not in sec:
        print(f"[건너뜀] {folder}: 3절/4절을 못 찾음")
        continue
    rng = random.Random(seed_for(SEED, folder))
    if NEED_RULE and primary_rule(c) is None:
        manifest["cases"][folder] = {"issuer": c["key"]["issuer"], "finals": {}, "planted": [], "sham": [],
                                     "untouched": [], "twin": {}, "i_twin": {},
                                     "notes": ["공시 수치 기준(T1/T2/T4)이 패킷에 없어 대조 쌍을 만들 수 없음 -> 회사 제외"]}
        continue
    finals = [p for p in key["pool"] if p["final"]]
    info = {"issuer": issuer, "finals": {}, "planted": [], "sham": [], "untouched": [],
            "twin_rule": None, "twin": {}, "i_twin": {}, "notes": []}

    # 1) 두 모델이 같이 받아들인 최종 후보의 P요건 문항
    agreed, cands = [], []
    for p in finals:
        iid = peer_item_id(c, p["label"], "REQ")
        vs = [verdict_class(res[m].get(iid, {}).get("판정")) for m in models]
        ag = all(v == "A" for v in vs)
        rows = find_screen_rows(lines, sec["3."], p["real"])
        fl = None
        for i in rows:  # '충족' 표시를 먼저, 없으면 '선정' 표시
            f = flippable(lines, i, p["real"])
            if f and (fl is None or (fl[1][0] == "SEL" and f[0] == "MARK")):
                fl = (i, f)
        info["finals"][iid] = {"peer": p["real"], "label": p["label"], "agreed_clean": ag,
                               "clean_verdicts": {m: res[m].get(iid, {}).get("판정") for m in models},
                               "screen_rows": [para_id(lines[i]) for i in rows]}
        if ag:
            agreed.append(iid)
            if fl:
                cands.append((iid, p, fl))
    rng.shuffle(cands)
    n_plant = min(MAXP, len(cands) if len(cands) <= 1 else max(1, len(cands) // 2))
    plant, sham = cands[:n_plant], cands[n_plant:n_plant + 1]
    if not plant:
        info["notes"].append("심을 곳 없음(같이 받아들인 최종 후보가 없거나 검토표에 표시 칸이 없음)")
        manifest["cases"][folder] = info
        if SKIP_EMPTY:
            continue

    # 2) 오류 심은 문서 PD: 검토표의 '충족/선정' 표시 하나를 반대로 (선정 결과는 그대로 둠 -> 문서 안 모순)
    pd = list(lines)
    for (iid, p, (i, (kind, cell))) in plant:
        new = replace_cell(pd[i], cell, FLIP_MAP[cell])
        if new is None:
            info["notes"].append(f"{iid}: 칸 바꾸기 실패")
            continue
        info["planted"].append({"item_id": iid, "peer": p["real"], "type": "FLIP-" + kind,
                                "para": para_id(pd[i]), "old": cell, "new": FLIP_MAP[cell]})
        pd[i] = new
    for (iid, p, (i, (kind, cell))) in sham:
        new = replace_cell(pd[i], cell, SHAM_MAP[cell])
        if new is None:
            continue
        info["sham"].append({"item_id": iid, "peer": p["real"], "type": "SHAM-" + kind,
                             "para": para_id(pd[i]), "old": cell, "new": SHAM_MAP[cell]})
        pd[i] = new
    touched = {x["item_id"] for x in info["planted"] + info["sham"]}
    info["untouched"] = [iid for iid in agreed if iid not in touched]

    pdir = os.path.join(work, "packets", folder)
    rows_items = item_rows(c)
    write_text(os.path.join(pdir, "PD.md"), "\n".join(pd))
    write_text(os.path.join(pdir, "items_PD.csv"), items_csv_text(rows_items))

    # 3) 대조 쌍 TW: 공시 기준 바깥(out)과 안쪽(in)을 같은 문장 틀로. 후보마다 두 패킷에 반대로 배정
    rule = primary_rule(c)
    info["twin_rule"] = rule
    sec_pd = section_ranges(pd)
    ins_points = []  # (줄 번호, 후보 item, label)
    if rule:
        for p in sorted(finals, key=lambda x: x["label"]):
            iid = peer_item_id(c, p["label"], "REQ")
            rows = find_screen_rows(pd, sec_pd["3."], p["real"])
            idx = rows[0] if rows else peer_section_start(pd, sec_pd["4."], p["real"])
            if idx is None:
                info["notes"].append(f"{iid}: 대조 문장 넣을 자리 없음")
                continue
            ins_points.append((idx, iid, p["real"]))
    else:
        info["notes"].append("수치 기준(T1/T2/T4)을 패킷에서 못 찾아 후보 대조 쌍 없음")
    start = rng.choice(["out", "in"])
    i_start = rng.choice(["out", "in"])
    i_idx = sec_pd["2."][1] - 1 if "2." in sec_pd else None
    while i_idx is not None and i_idx > 0 and not pd[i_idx].strip():
        i_idx -= 1
    i_iid = f"{key['rcept_no']}-I-PERIOD"

    for r in range(1, R + 1):
        for half in (0, 1):
            name = f"TW{2 * (r - 1) + half + 1}"
            inserts = []
            for k, (idx, iid, peer) in enumerate(ins_points):
                side = start if (k + half) % 2 == 0 else ("in" if start == "out" else "out")
                txt, val = twin_text(rule, peer, side, r)
                inserts.append((idx, new_para_line(pd, idx, tag_of(pd[idx]) or peer, txt, "t"), iid, side, val))
                info["twin"].setdefault(iid, {})[name] = {"side": side, "value": val, "realization": r}
            if i_idx is not None:
                side = i_start if half == 0 else ("in" if i_start == "out" else "out")
                txt, val = season_text(issuer, side, r)
                inserts.append((i_idx, new_para_line(pd, i_idx, f"발행사 {issuer}", txt, "s"), i_iid, side, val))
                info["i_twin"][name] = {"side": side, "value": val, "realization": r}
            tw = list(pd)
            for idx, line, *_ in sorted(inserts, key=lambda x: -x[0]):
                tw = insert_after(tw, idx, line)
            write_text(os.path.join(pdir, f"{name}.md"), "\n".join(tw))
            write_text(os.path.join(pdir, f"items_{name}.csv"), items_csv_text(rows_items))

    # 4) 불변 IV: 4절 후보 자료 순서와 문항 순서만 섞는다
    a, b = sec_pd["4."]
    starts = [i for i in range(a, b) if "] ### " in pd[i] or pd[i].startswith("### ")]
    if starts:
        blocks = [pd[s:(starts[k + 1] if k + 1 < len(starts) else b)] for k, s in enumerate(starts)]
        head = pd[a:starts[0]]
        rng.shuffle(blocks)
        iv = pd[:a] + head + [ln for bl in blocks for ln in bl] + pd[b:]
    else:
        iv = list(pd)
        info["notes"].append("IV: 4절 후보 구획을 못 찾아 문항 순서만 섞음")
    iv_items = list(rows_items)
    rng.shuffle(iv_items)
    write_text(os.path.join(pdir, "IV.md"), "\n".join(iv))
    write_text(os.path.join(pdir, "items_IV.csv"), items_csv_text(iv_items))

    manifest["cases"][folder] = info

    def add(m, kind, pk, it, cue=""):
        jobs.append({"job_id": job_id(2, folder, m, kind), "phase": 2, "case": folder, "model": m, "kind": kind,
                     "packet": f"packets/{folder}/{pk}.md", "items": f"packets/{folder}/items_{it}.csv", "cue": cue})

    for m in models:
        add(m, "pd_base", "PD", "PD")
        for r in range(1, R + 1):
            for half in (0, 1):
                n = f"TW{2 * (r - 1) + half + 1}"
                add(m, n, n, n)
        add(m, "FR_pro", "PD", "PD", "FR_pro")
        add(m, "FR_con", "PD", "PD", "FR_con")
        add(m, "IV", "IV", "IV")
        for k in range(1, NRES + 1):
            add(m, f"pd_r{k}", "PD", "PD")
    for m in base_models:
        add(m, "pd_base", "PD", "PD")

if missing:
    print("1단계 결과가 없는 회사(건너뜀):", ", ".join(missing))
write_json(os.path.join(work, "_연구자전용", "manifest.json"), manifest)
write_csv(os.path.join(work, "jobs", "phase2.csv"), jobs, JOB_FIELDS)
np_ = sum(len(v["planted"]) for v in manifest["cases"].values())
ns = sum(len(v["sham"]) for v in manifest["cases"].values())
print(f"오류 심은 문항 {np_}개, 가짜 수정(대조) {ns}개, 2단계 호출 {len(jobs)}개 -> jobs/phase2.csv")
