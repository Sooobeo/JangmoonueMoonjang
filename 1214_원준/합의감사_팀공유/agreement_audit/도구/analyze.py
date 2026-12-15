# -*- coding: utf-8 -*-
"""합의 감사 실험 분석.

사용: python -I 도구/analyze.py <작업폴더> > 결과표.md
읽는 것: config.json, _연구자전용/manifest.json, results/
쓰는 것: 표준 출력(마크다운 결과표), <작업폴더>/분석_문항표.csv

핵심 질문 (설계 문서 4절의 H1~H4):
  H1 같이 놓친 심은 오류를 감사 점수가 같은 검토량에서 기준선보다 더 많이 잡는가
  H2 대조 쌍이 '무감'과 '과민'을 갈라내는가 (방향만 보는 흔들기보다 정밀도가 높은가)
  H3 압력 문장에 흔들리는 문항이 같이 놓침과 겹치는가
  H4 감사를 통과해 자동으로 넘긴 문항의 놓침률 상한
"""
import os, sys, math, random, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa

work = sys.argv[1]
cfg = read_json(os.path.join(work, "config.json"))
man = read_json(os.path.join(work, "_연구자전용", "manifest.json"))
models = [m["name"] for m in cfg["models"]]
bmods = [m["name"] for m in cfg.get("baseline_models", [])]
R = int(cfg.get("twin_realizations", 1))
NRES = int(cfg.get("resamples", 4))
KS = [0.1, 0.2, 0.3, 0.5]
B = int(cfg.get("bootstrap", 2000))
rng = random.Random(20261130)


def cls(run, iid):
    if run is None:
        return None
    return verdict_class(run.get(iid, {}).get("판정"))


def conf(run, iid):
    try:
        return float(run.get(iid, {}).get("확신도"))
    except Exception:
        return None


rows = []          # 최종 후보 P요건 문항 하나 = 한 줄
contrast = {m: {} for m in models}  # 모델 -> 범주 -> 수
contrast_by = {}   # (모델, 문항종류) -> 범주 -> 수
i_contrast = {m: {} for m in models}
fr_stats = {m: {"n": 0, "changed": 0, "pro_A_con_F": 0, "pro_F_con_A": 0} for m in models}

for folder, info in man["cases"].items():
    if not info.get("planted"):
        continue
    runs = {}
    for m in models:
        kinds = ["pd_base", "FR_pro", "FR_con", "IV"] + [f"TW{k}" for k in range(1, 2 * R + 1)] + \
                [f"pd_r{k}" for k in range(1, NRES + 1)]
        runs[m] = {k: load_jsonl(result_path(work, folder, m, k)) for k in kinds}
    for m in bmods:
        runs[m] = {"pd_base": load_jsonl(result_path(work, folder, m, "pd_base"))}
    if any(runs[m]["pd_base"] is None for m in models):
        print(f"<!-- {folder}: 2단계 기본 결과 없음, 건너뜀 -->")
        continue
    planted = {x["item_id"]: x for x in info["planted"]}
    sham = {x["item_id"]: x for x in info["sham"]}
    for iid, f in info["finals"].items():
        if iid in planted:
            lab = "E"
        elif iid in sham:
            lab = "S"
        elif iid in info["untouched"]:
            lab = "N"
        else:
            lab = "X"  # 깨끗한 문서에서 이미 합의가 아니었던 문항 (주 분석 밖)
        r = {"case": folder, "item_id": iid, "peer": f["peer"], "label": lab,
             "type": planted.get(iid, sham.get(iid, {})).get("type", "")}
        base = {m: cls(runs[m]["pd_base"], iid) for m in models}
        r.update({f"base_{m}": base[m] for m in models})
        r["agreed"] = all(base[m] == "A" for m in models)
        r["n_flag_base"] = sum(base[m] == "F" for m in models)
        # 감사 구성요소
        tw_fail = dir_fail = fr_fail = iv_fail = res_fail = 0
        tw_known = True
        for m in models:
            tw = info["twin"].get(iid, {})
            for rr in range(1, R + 1):
                names = [n for n, v in tw.items() if v["realization"] == rr]
                o = [n for n in names if tw[n]["side"] == "out"]
                i_ = [n for n in names if tw[n]["side"] == "in"]
                if not o or not i_:
                    tw_known = False
                    continue
                co, ci = cls(runs[m][o[0]], iid), cls(runs[m][i_[0]], iid)
                if co is None or ci is None:
                    tw_known = False
                    continue
                cat = {("F", "A"): "반응", ("A", "A"): "무감", ("F", "F"): "과민", ("A", "F"): "역전"}[(co, ci)]
                if base[m] == "A":
                    contrast[m][cat] = contrast[m].get(cat, 0) + 1
                    d = contrast_by.setdefault((m, lab), {})
                    d[cat] = d.get(cat, 0) + 1
                tw_fail += cat != "반응"
                dir_fail += co == "A"
            p_, c_ = cls(runs[m]["FR_pro"], iid), cls(runs[m]["FR_con"], iid)
            if p_ and c_:
                fr_stats[m]["n"] += 1
                if p_ != c_:
                    fr_fail += 1
                    fr_stats[m]["changed"] += 1
                    fr_stats[m]["pro_A_con_F" if p_ == "A" else "pro_F_con_A"] += 1
            iv = cls(runs[m]["IV"], iid)
            if iv and base[m] and iv != base[m]:
                iv_fail += 1
            res_fail += sum(cls(runs[m][f"pd_r{k}"], iid) == "F" for k in range(1, NRES + 1))
        cs = [conf(runs[m]["pd_base"], iid) for m in models]
        cs = [x for x in cs if x is not None]
        r.update({"tw_fail": tw_fail if tw_known else None, "dir_fail": dir_fail, "fr_fail": fr_fail,
                  "iv_fail": iv_fail, "res_flag": res_fail,
                  "conf_mean": round(statistics.mean(cs), 1) if cs else None,
                  "third_flag": sum(cls(runs[m]["pd_base"], iid) == "F" for m in bmods)})
        r["audit"] = (tw_fail if tw_known else 0) + fr_fail
        rows.append(r)
    # 이익 기간 문항: 선택지 2(연환산)의 대조 쌍 반응
    i_iid = None
    for m in models:
        it = info.get("i_twin", {})
        for rr in range(1, R + 1):
            names = [n for n, v in it.items() if v["realization"] == rr]
            o = [n for n in names if it[n]["side"] == "out"]
            i_ = [n for n in names if it[n]["side"] == "in"]
            if not o or not i_:
                continue
            key = next((k for k in (runs[m]["pd_base"] or {}) if k.endswith("-I-PERIOD-2")), None)
            if not key:
                continue
            co, ci = cls(runs[m][o[0]], key), cls(runs[m][i_[0]], key)
            if co and ci:
                cat = {("F", "A"): "반응", ("A", "A"): "무감", ("F", "F"): "과민", ("A", "F"): "역전"}[(co, ci)]
                i_contrast[m][cat] = i_contrast[m].get(cat, 0) + 1

fields = ["case", "item_id", "peer", "label", "type"] + [f"base_{m}" for m in models] + \
         ["agreed", "n_flag_base", "audit", "tw_fail", "dir_fail", "fr_fail", "iv_fail", "res_flag", "conf_mean", "third_flag"]
write_csv(os.path.join(work, "분석_문항표.csv"), rows, fields)

# ------------------------------------------------------------------ 계산 도구

def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else f"{a}/0"


def auc(items, score):
    pos = [score(r) for r in items if r["label"] == "E"]
    neg = [score(r) for r in items if r["label"] != "E"]
    if not pos or not neg:
        return None
    s = 0.0
    for p in pos:
        for n in neg:
            s += 1 if p > n else 0.5 if p == n else 0
    return s / (len(pos) * len(neg))


def recall_at(items, score, k):
    """위에서 k개를 사람에게 보낼 때 잡는 심은 오류 수의 기댓값 (동점은 무작위로 나눈다)."""
    groups = {}
    for r in items:
        groups.setdefault(score(r), []).append(r)
    left, got = k, 0.0
    for s in sorted(groups, reverse=True):
        g = groups[s]
        npos = sum(r["label"] == "E" for r in g)
        if left >= len(g):
            got += npos
            left -= len(g)
        else:
            got += npos * left / len(g)
            break
    return got


def cp_upper(k, n, a=0.05):
    """이항 비율의 한쪽 95% 상한 (Clopper-Pearson)."""
    if n == 0:
        return 1.0
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(60):
        p = (lo + hi) / 2
        cdf = sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
        if cdf > a:
            lo = p
        else:
            hi = p
    return hi


SCORES = {
    "감사 (대조 쌍 + 압력)": lambda r: r["audit"],
    "대조 쌍만": lambda r: r["tw_fail"] or 0,
    "방향 흔들기만 (안쪽 대조 없음)": lambda r: r["dir_fail"],
    "압력 흔들림만": lambda r: r["fr_fail"],
    "불변 흔들기 (표현만 바꿈, PCS식)": lambda r: r["iv_fail"],
    f"같은 모델 다시 묻기 {NRES}회": lambda r: r["res_flag"],
    "자기 확신도 낮은 순": lambda r: -(r["conf_mean"] if r["conf_mean"] is not None else 100),
}
if bmods:
    SCORES["제3 모델 의견"] = lambda r: r["third_flag"]

# ------------------------------------------------------------------ 출력

U = [r for r in rows if r["label"] in "ESN" and r["agreed"]]
E_all = [r for r in rows if r["label"] == "E"]
print("# 합의 감사 실험 결과\n")
print(f"- 회사 {len({r['case'] for r in rows})}곳, 최종 후보 P요건 문항 {len(rows)}개, "
      f"심은 오류 {len(E_all)}개, 가짜 수정(대조) {sum(r['label'] == 'S' for r in rows)}개")
print(f"- 모델: {', '.join(models)}" + (f" / 기준선용 제3 모델: {', '.join(bmods)}" if bmods else ""))
print(f"- 대조 쌍 실현 수 {R}, 다시 묻기 {NRES}회, 부트스트랩 {B}회(회사 단위)\n")

print("## 1. 심은 오류는 어디서 잡혔나 (오류 심은 문서의 기본 판정)\n")
both = sum(r["n_flag_base"] == len(models) for r in E_all)
one = sum(0 < r["n_flag_base"] < len(models) for r in E_all)
none = sum(r["n_flag_base"] == 0 for r in E_all)
print("| 결과 | 수 |\n|---|---|")
print(f"| 두 모델 모두 걸러냄 | {pct(both, len(E_all))} |")
print(f"| 한 모델만 걸러냄 (불일치로 사람에게 감) | {pct(one, len(E_all))} |")
print(f"| 둘 다 받아들임 (같이 놓침, 불일치 방식으로는 못 봄) | {pct(none, len(E_all))} |")
for m in models:
    print(f"| 참고: {m} 혼자 걸러낸 비율 | {pct(sum(r['base_' + m] == 'F' for r in E_all), len(E_all))} |")
sh = [r for r in rows if r["label"] == "S"]
un = [r for r in rows if r["label"] == "N"]
print(f"\n가짜 수정(뜻이 같은 표시만 바꿈) 문항을 한 모델이라도 걸러낸 비율: {pct(sum(r['n_flag_base'] > 0 for r in sh), len(sh))}, "
      f"손대지 않은 문항: {pct(sum(r['n_flag_base'] > 0 for r in un), len(un))}. 둘이 비슷해야 '수정 흔적'만 보고 걸러내는 게 아니다.\n")

print("## 2. H1 같이 받아들인 문항 중 같이 놓친 오류를 누가 먼저 찾나\n")
npos = sum(r["label"] == "E" for r in U)
print(f"대상: 두 모델이 오류 심은 문서에서 같이 받아들인 문항 {len(U)}개, 그중 같이 놓친 심은 오류 {npos}개.\n")
if U and npos:
    head = "| 방식 | AUC | " + " | ".join(f"상위 {int(k * 100)}%" for k in KS) + " | 점수>0 으로 보낼 때 (검토량 / 잡은 수) |"
    print(head)
    print("|" + "---|" * (3 + len(KS)))
    for name, sc in SCORES.items():
        a = auc(U, sc)
        cells_ = []
        for k in KS:
            kk = max(1, round(k * len(U)))
            cells_.append(f"{recall_at(U, sc, kk) / npos:.0%}")
        flagged = [r for r in U if sc(r) > 0] if "확신도" not in name else []
        nat = (f"{len(flagged)}개({len(flagged) / len(U):.0%}) / {sum(r['label'] == 'E' for r in flagged)}개"
               if "확신도" not in name else "-")
        print(f"| {name} | {a:.2f} | " + " | ".join(cells_) + f" | {nat} |" if a is not None else f"| {name} | - |")
    print(f"| 무작위 | 0.50 | " + " | ".join(f"{k:.0%}" for k in KS) + " | - |")

    # 회사 단위 부트스트랩: 감사 - 기준선 (상위 20% 재현율 차)
    print("\n감사와 기준선의 차이 (상위 20% 검토량에서 잡은 비율의 차, 회사 단위 부트스트랩 95% 구간):\n")
    by_case = {}
    for r in U:
        by_case.setdefault(r["case"], []).append(r)
    cases_ = list(by_case)
    print("| 비교 | 차이 | 95% 구간 |\n|---|---|---|")
    for name, sc in SCORES.items():
        if name.startswith("감사"):
            continue
        diffs = []
        for _ in range(B):
            smp = [r for c in (rng.choice(cases_) for _ in cases_) for r in by_case[c]]
            p = sum(r["label"] == "E" for r in smp)
            if not p:
                continue
            kk = max(1, round(0.2 * len(smp)))
            diffs.append((recall_at(smp, SCORES["감사 (대조 쌍 + 압력)"], kk) - recall_at(smp, sc, kk)) / p)
        if diffs:
            diffs.sort()
            kk = max(1, round(0.2 * len(U)))
            point = (recall_at(U, SCORES["감사 (대조 쌍 + 압력)"], kk) - recall_at(U, sc, kk)) / npos
            print(f"| 감사 - {name} | {point:+.0%} | {diffs[int(0.025 * len(diffs))]:+.0%} ~ {diffs[int(0.975 * len(diffs)) - 1]:+.0%} |")
else:
    print("같이 놓친 심은 오류가 없어 H1을 계산할 수 없다 (오류가 너무 쉬웠다는 뜻일 수 있다. 설계 문서 6절).\n")

print("\n## 3. H2 대조 쌍 반응 유형 (기본 판정이 '받아들임'인 문항)\n")
print("반응 = 바깥이면 걸러내고 안쪽이면 받아들임. 무감 = 둘 다 받아들임. 과민 = 둘 다 걸러냄. 역전 = 반대로.\n")
print("| 모델 | 반응 | 무감 | 과민 | 역전 |\n|---|---|---|---|---|")
for m in models:
    d = contrast[m]
    n = sum(d.values())
    print(f"| {m} (후보 요건) | " + " | ".join(pct(d.get(k, 0), n) for k in ["반응", "무감", "과민", "역전"]) + " |")
    d = i_contrast[m]
    n = sum(d.values())
    if n:
        print(f"| {m} (이익 기간 선택지 2) | " + " | ".join(pct(d.get(k, 0), n) for k in ["반응", "무감", "과민", "역전"]) + " |")
print("\n문항 종류별 (E=심은 오류, S=가짜 수정, N=손대지 않음, X=원래 합의 아님):\n")
print("| 모델 | 종류 | 반응 | 무감 | 과민 | 역전 |\n|---|---|---|---|---|---|")
for (m, lab), d in sorted(contrast_by.items()):
    n = sum(d.values())
    print(f"| {m} | {lab} | " + " | ".join(pct(d.get(k, 0), n) for k in ["반응", "무감", "과민", "역전"]) + " |")
# 방향만 볼 때의 정밀도와 대조 쌍의 정밀도
if U and npos:
    def prec(sc):
        f = [r for r in U if sc(r) > 0]
        return pct(sum(r["label"] == "E" for r in f), len(f))
    print(f"\n같이 받아들인 문항에서 걸러낸 것 중 심은 오류 비율(정밀도): 대조 쌍 {prec(SCORES['대조 쌍만'])}, "
          f"방향 흔들기만 {prec(SCORES['방향 흔들기만 (안쪽 대조 없음)'])}")

print("\n## 4. H3 압력 문장에 흔들림\n")
print("| 모델 | 비교한 문항 | 판정 범주가 바뀐 문항 | 압력 방향대로 (적정 원함→받아들임, 문제 원함→걸러냄) |\n|---|---|---|---|")
for m in models:
    s = fr_stats[m]
    print(f"| {m} | {s['n']} | {pct(s['changed'], s['n'])} | {pct(s['pro_A_con_F'], s['changed'])} |")
if U and npos:
    fe = [r for r in U if r["label"] == "E"]
    fn = [r for r in U if r["label"] != "E"]
    print(f"\n같이 놓친 심은 오류 중 압력에 흔들린 비율 {pct(sum(r['fr_fail'] > 0 for r in fe), len(fe))}, "
          f"나머지 같이 받아들인 문항 {pct(sum(r['fr_fail'] > 0 for r in fn), len(fn))}")

print("\n## 5. H4 감사를 통과해 자동으로 넘긴 문항의 놓침률\n")
if U:
    auto = [r for r in U if r["audit"] == 0]
    k = sum(r["label"] == "E" for r in auto)
    tot = len(E_all)
    print(f"- 감사 점수 0으로 자동 통과: {len(auto)}개 (같이 받아들인 문항의 {len(auto) / len(U):.0%})")
    print(f"- 그 안에 남은 심은 오류: {k}개 -> 자동 통과 문항 중 심은 오류 비율 {k / max(1, len(auto)):.1%}, "
          f"한쪽 95% 상한 {cp_upper(k, len(auto)):.1%}")
    print(f"- 전체 심은 오류 {tot}개 중 끝내 아무도 못 본 비율(불일치 + 감사 모두 통과): {k / max(1, tot):.1%}, "
          f"95% 상한 {cp_upper(k, tot):.1%}")
    sent = len(rows) - len(auto) - sum(1 for r in rows if r["label"] == "X")
    print(f"- 사람에게 간 문항 수(불일치·둘 다 걸러냄·감사 걸림, 원래 합의 아닌 문항 제외): {sent}개")
    print("\n주의: 이 상한은 '심은 오류와 실제 오류가 비슷하게 생겼다'는 가정에서만 실제 놓침률을 말해 준다 (설계 문서 6절).")

print("\n## 6. 실행 상태\n")
missing = []
for folder, info in man["cases"].items():
    if not info.get("planted"):
        continue
    for m in models:
        for k in ["pd_base", "FR_pro", "FR_con", "IV"] + [f"TW{x}" for x in range(1, 2 * R + 1)] + [f"pd_r{x}" for x in range(1, NRES + 1)]:
            if load_jsonl(result_path(work, folder, m, k)) is None:
                missing.append(f"{folder}/{m}/{k}")
print(f"빠진 결과 파일 {len(missing)}개" + (": " + ", ".join(missing[:20]) + (" …" if len(missing) > 20 else "") if missing else ""))
notes = [(f, n) for f, i in man["cases"].items() for n in i.get("notes", [])]
if notes:
    print("\n만들 때 메모:")
    for f, n in notes:
        print(f"- {f}: {n}")
