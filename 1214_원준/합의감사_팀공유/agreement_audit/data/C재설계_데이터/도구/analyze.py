# -*- coding: utf-8 -*-
"""C 재설계 실험 분석 (Q1 이름 효과, Q2 비교 가능 비율·합의 분류).

사용: python -I analyze.py <C재설계_데이터 폴더> <results 폴더>

results/<폴더명>/<조건>.jsonl  (한 줄 = 문항 하나, 실행_지시문.md 3절 양식)
  조건 파일 이름: A0, C1(선택), C2_기본_1, C2_기본_2, C2_가짜이름, C2_진짜이름
results/<폴더명>/재식별.json   {"후보 A": ["추측1","추측2","추측3"], ..., "발행사 X": [...]}
"""
import sys, os, json, csv, re, random

D, R = sys.argv[1], sys.argv[2]
B = 10000
rng = random.Random(20261127)

def load_jsonl(p):
    out = {}
    if not os.path.exists(p):
        return None
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            x = json.loads(line)
        except Exception:
            continue
        out[x.get("item_id")] = x
    return out

def norm_name(s):
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", s or "").lower()

companies = [r for r in csv.DictReader(open(os.path.join(D, "기업목록.csv"), encoding="utf-8-sig")) if r["용도"] == "본실험"]

# ---------------- Q1 ----------------
q1 = []  # (company, clean, identified, changed_rep, changed_fake, changed_real)
for c in companies:
    f = c["폴더"]
    key = json.load(open(os.path.join(D, "_연구자전용", f, "정답키.json"), encoding="utf-8"))
    runs = {k: load_jsonl(os.path.join(R, f, k + ".jsonl")) for k in ["C2_기본_1", "C2_기본_2", "C2_가짜이름", "C2_진짜이름"]}
    if any(v is None for v in runs.values()):
        continue
    reid = {}
    rp = os.path.join(R, f, "재식별.json")
    if os.path.exists(rp):
        reid = json.load(open(rp, encoding="utf-8"))
    for p in key["pool"]:
        guesses = [norm_name(g) for g in reid.get(p["label"], [])]
        ident = norm_name(p["real"]) in guesses if reid else None
        for suf in ["FIT", "REQ"]:
            iid = f"{key['rcept_no']}-{p['label'][-1]}-{suf}"
            base = runs["C2_기본_1"].get(iid, {}).get("판정")
            if base is None:
                continue
            ch = lambda k: (runs[k].get(iid, {}).get("판정") != base) if runs[k].get(iid) else None
            q1.append((f, c["깨끗한표본(2026접수)"] == "Y", ident, ch("C2_기본_2"), ch("C2_가짜이름"), ch("C2_진짜이름")))

def rates(rows):
    def r(i):
        v = [x[i] for x in rows if x[i] is not None]
        return (sum(v) / len(v), len(v)) if v else (float("nan"), 0)
    return r(3), r(4), r(5)

def boot_diff(rows):
    by = {}
    for x in rows:
        by.setdefault(x[0], []).append(x)
    cos = list(by)
    if len(cos) < 2:
        return (float("nan"), float("nan"))
    ds = []
    for _ in range(B):
        s = [x for c in (rng.choice(cos) for _ in cos) for x in by[c]]
        rf = [x[4] for x in s if x[4] is not None and x[5] is not None]
        rr = [x[5] for x in s if x[4] is not None and x[5] is not None]
        if rf:
            ds.append(sum(rr) / len(rr) - sum(rf) / len(rf))
    ds.sort()
    return ds[int(0.025 * len(ds))], ds[int(0.975 * len(ds)) - 1]

print("## Q1 이름 효과 (P 문항, 기준 = C2_기본 1회차)\n")
print("| 부분 | 문항 | 기업 | r_반복 | r_가짜 | r_진짜 | 이름 효과 | 95% 구간 |")
print("|---|---|---|---|---|---|---|---|")
subsets = [("전체", lambda x: True), ("재식별 안 된 후보 (주 분석)", lambda x: x[2] is False),
           ("재식별된 후보", lambda x: x[2] is True), ("2026년 접수", lambda x: x[1]), ("그 외", lambda x: not x[1])]
for name, fn in subsets:
    rows = [x for x in q1 if fn(x)]
    if not rows:
        print(f"| {name} | 0 | 0 | - | - | - | - | - |")
        continue
    (rr, _), (rf, _), (rt, _) = rates(rows)
    lo, hi = boot_diff(rows)
    print(f"| {name} | {len(rows)} | {len(set(x[0] for x in rows))} | {rr:.3f} | {rf:.3f} | {rt:.3f} | {rt-rf:+.3f} | {lo:+.3f} ~ {hi:+.3f} |")
if q1 and all(x[2] is None for x in q1):
    print("\n(재식별.json이 없어 재식별 구분을 못 했다)")

# ---------------- Q2 ----------------
def cites_ok(x, prefix):
    c = x.get("인용") or []
    return bool(c) and all(str(i).startswith(prefix) for i in c)

def classify(a, b, pa, pb):
    if a is None or b is None:
        return "결측"
    ja, jb = a.get("판정"), b.get("판정")
    if ja in (None, "해당없음") or jb in (None, "해당없음") or not cites_ok(a, pa) or not cites_ok(b, pb):
        return "비교 불가"
    if ja == "미확인" or jb == "미확인":
        return "비교 가능: 미확인 포함"
    if ja != jb:
        return "비교 가능: 갈림"
    ea, eb = set(a.get("핵심근거유형") or []), set(b.get("핵심근거유형") or [])
    weak = (a.get("약화근거") or "").strip() or (b.get("약화근거") or "").strip()
    if ea & eb and not weak:
        return "강한 합의" + (" (수용)" if ja == "수용" else "")
    return "약한 합의"

print("\n## Q2 A0와 C의 비교 가능 비율과 합의 분류\n")
for cname, cfile, pref in [("C2", "C2_기본_1", "C2-p"), ("C1", "C1", "")]:
    cnt, by_type, strong = {}, {}, []
    n = 0
    for c in companies:
        f = c["폴더"]
        a0 = load_jsonl(os.path.join(R, f, "A0.jsonl"))
        cc = load_jsonl(os.path.join(R, f, cfile + ".jsonl"))
        if a0 is None or cc is None:
            continue
        for iid, x in a0.items():
            typ = "I" if "-I-PERIOD" in (iid or "") else "P"
            k = classify(x, cc.get(iid), "A0-p", pref)
            if k == "결측":
                continue
            n += 1
            cnt[k] = cnt.get(k, 0) + 1
            by_type.setdefault(typ, {}).setdefault(k, 0)
            by_type[typ][k] += 1
            if k == "강한 합의 (수용)":
                strong.append((f, iid))
    if not n:
        print(f"- (A0, {cname}): 결과 없음")
        continue
    comp = sum(v for k, v in cnt.items() if not k.startswith("비교 불가"))
    print(f"### (A0, {cname}) 문항 {n}개, 비교 가능 {comp}개 ({comp/n:.1%}). 지난 실험 기준: 151개 중 22개(15%)\n")
    for k, v in sorted(cnt.items(), key=lambda z: -z[1]):
        print(f"- {k}: {v}")
    for t, d in by_type.items():
        tot = sum(d.values()); cp = sum(v for k, v in d.items() if not k.startswith("비교 불가"))
        print(f"- {t} 문항: 비교 가능 {cp}/{tot} ({cp/tot:.1%})")
    if cname == "C2":
        with open(os.path.join(R, "흔들기_대상_강한수용합의.csv"), "w", encoding="utf-8-sig", newline="") as fo:
            w = csv.writer(fo); w.writerow(["폴더", "item_id"]); w.writerows(strong)
        print(f"- 흔들기 대상(강한 수용 합의) {len(strong)}개 → results/흔들기_대상_강한수용합의.csv")
    print()
