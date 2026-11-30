# -*- coding: utf-8 -*-
"""C 재설계 실험용 패킷 생성기.
usage: python -I build_c2.py <case_dir> <out_dir> [pilot]
"""
import sys, os, re, json, csv, random, hashlib

FAKE_NAMES = ["한결정밀", "대명테크", "세원산업", "누리정공", "가람전자", "보성하이텍", "새한부품",
              "동해메카닉스", "청운솔루션", "온결산업", "미래온", "다솔테크", "은성산업", "해람전기"]
LABELS = "ABCDEFGHIJKLMN"

def read(p):
    with open(p, encoding="utf-8-sig") as f:
        return f.read()

def section(text, start_pat, end_pat, cap):
    m = re.search(start_pat, text, re.M)
    if not m:
        return ""
    rest = text[m.start():]
    e = re.search(end_pat, rest[1:], re.M)
    body = rest[: e.start() + 1] if e else rest
    if len(body) > cap:
        body = body[:cap] + "\n…(이하 생략)"
    return body.strip()

def biz_excerpt(text, cap):
    a = section(text, r"^## 1\. 사업의 개요", r"^## 3\.", cap)
    return a if a else text[:cap]

ALIASES = {}
BRANDS = {}
SHORT_PRE = r"(?<![가-힣A-Za-z0-9])"
SHORT_POST = r"(?=$|[^가-힣A-Za-z0-9]|(?:와의|과의|은|는|이|가|을|를|의|와|과|에|로|도|으로|에서|보다|및)(?![가-힣]))"

def roots(name):
    n = re.sub(r"\(주\)|㈜|주식회사|\(株\)", "", name).strip()
    out = {name, n}
    eng = re.match(r"^([A-Za-z&]{3,})", n)
    if eng:
        out.add(eng.group(1))
    out |= set(ALIASES.get(name, []))
    return {x for x in out if len(x) >= 2}

def masker(pairs):
    """pairs: list of (real_name, replacement). longest first."""
    reps = []
    for real, rep in pairs:
        for r in roots(real):
            reps.append((r, rep))
    reps.sort(key=lambda x: -len(x[0]))
    CORP_SFX = "증권|저축은행|자산운용|캐피탈|생명|손해보험|화재|건설|전자|화학|물산|산업|제약|바이오|에프앤아이|경제연구소|투자|파트너스|인베스트먼트|홀딩스|테크|정밀|모터스|글로벌|아메리카|차이나|베트남|재팬|유한공사|법인|은행|금융지주|엔지니어링|이앤씨|에너지|머티리얼즈|솔루션|시스템|네트웍스|로지스|푸드|헬스케어|메디칼|코리아"
    kroots = []
    for real, rep in pairs:
        n = re.sub(r"\(주\)|㈜|주식회사", "", real).strip()
        m = re.match(r"^([가-힣]{2,}?)(" + CORP_SFX + r")$", n)
        if m and len(m.group(1)) >= 2:
            kroots.append((m.group(1), rep, 3))
        elif re.fullmatch(r"[가-힣]{2,4}|[A-Za-z&]{2,4}", n):
            kroots.append((n, rep, 1))
    def f(t):
        for r, rep in reps:
            if len(r) <= 3 or rep == "[다른 상장사]":
                t = re.sub(SHORT_PRE + re.escape(r) + SHORT_POST, rep, t)
            else:
                t = t.replace(r, rep)
        for kr, rep, kmin in kroots:
            t = re.sub(r"(?<![가-힣A-Za-z])" + re.escape(kr) + r"(?=(" + CORP_SFX + r"))", rep + " 계열 ", t)
            if kr not in ("한국", "대한", "서울", "부산", "동양", "국제", "세계", "미래", "중앙", "동방", "대성", "제일"):
                t = re.sub(r"(?<![가-힣A-Za-z])" + re.escape(kr) + r"(?=[가-힣]{" + str(kmin) + ",}|[A-Za-z])(?!(?:은|는|이|가|을|를|의|와|과|에|로|도|및|과의|와의|에서|으로)(?![가-힣]))", rep + " 계열 ", t)
        t = re.sub(r"https?://\S+|www\.\S+", "[URL]", t)
        t = re.sub(r"\b\d{2,4}-\d{3,4}-\d{4}\b", "[전화]", t)
        t = re.sub(r"\S+@\S+\.\S+", "[이메일]", t)
        t = re.sub(r"\(주\)\s*\[|㈜\s*\[", "[", t)
        return t
    return f

TECH = set("""K-IFRS K-GAAP LTM PER PBR PSR EBITDA IPO OEM ODM OBM MLCC BLDC PCB EPS HEV PHEV BEV FCEV ESS SOFC LED OLED LCD AMOLED IATF ISO CEO CFO R&D ICT IOT AI EV SUV ADAS ECU HVAC AC DC SMT SMD CNC MRI CT DRAM NAND HBM LNG LPG API CDMO CMO GMP FDA KGMP CE UL ABS PVC PET PP PE IT SW HW B2B B2C SaaS OTT VR AR SCM ERP MES PLM CAD CAM""".split())
def generalize(t):
    t = re.sub(r"(\d{4})년\s*(\d{1,2}월\s*)?(\d{1,2}일\s*)?(?=[^|]{0,60}?(설립|창업|창립|상장|분사|인수|합병))", lambda m: m.group(1)[:3] + "0년대 ", t)
    t = re.sub(r"(설립|창업|창립)\s*\((\d{3})\d[.\-/]\d{1,2}\)", lambda m: f"{m.group(1)}({m.group(2)}0년대)", t)
    def tok(m):
        w = m.group(0)
        if re.fullmatch(r"(C2|A0)-p\d+", w):
            return w
        if w.upper() in TECH or w in TECH:
            return w
        if re.fullmatch(r"\d+(\.\d+)?(V|W|kW|MW|kWh|mm|nm|um|μm|GB|TB|Hz|GHz|kg|t|L|WD|G|K|D)", w):
            return w
        if re.search(r"[A-Za-z]", w) and re.search(r"\d", w):
            return "[모델명]"
        if re.fullmatch(r"[A-Z]{5,}", w) or re.fullmatch(r"[A-Z][a-z]+[A-Z][A-Za-z]+", w):
            return "[고유명]"
        return w
    return re.sub(r"[A-Za-z0-9][A-Za-z0-9\-\.]*[A-Za-z0-9]", tok, t)

def para_lines(text):
    return [l for l in text.split("\n") if l.strip()]

class Packet:
    def __init__(self, prefix):
        self.prefix, self.n, self.out = prefix, 0, []
    def h(self, t):
        self.out.append("\n## " + t + "\n")
    def note(self, t):
        self.out.append("> " + t + "\n")
    def add(self, tag, text):
        for l in para_lines(text):
            if l.startswith("# ") or l.startswith("## "):
                l = l.lstrip("# ")
            self.n += 1
            self.out.append(f"[{self.prefix}-p{self.n:03d}] [{tag}] {l}")
    def text(self):
        return "\n".join(self.out) + "\n"

def fin_table(csvpath):
    if not os.path.exists(csvpath):
        return "(재무 자료 없음)"
    rows = list(csv.reader(open(csvpath, encoding="utf-8-sig")))
    lines = ["| 항목 | 기간 | 금액(백만원) | 누적(백만원) | 비교기간 | 금액(백만원) |"]
    def mm(x):
        try:
            return f"{int(x)/1e6:,.0f}"
        except Exception:
            return x or ""
    for r in rows[1:]:
        r = r + [""] * 7
        lines.append(f"| {r[0]} | {r[2]} | {mm(r[3])} | {mm(r[4])} | {r[5]} | {mm(r[6])} |")
    return "\n".join(lines)

def issuer_fin(text):
    s = section(text, r"^## 1\. 요약재무정보", r"\[별도 요약재무정보\]|^## 2\.", 6000)
    return s

def criteria_block(val):
    """선정 요약표에서 '선정회사' 열을 지운 기준만."""
    lines = val.split("\n")
    out, on = [], False
    for i, l in enumerate(lines):
        if re.search(r"\|\s*(?:구\s*분|요건)\s*\|\s*선정\s*기준", l) or re.search(r"\|\s*구\s*분\s*\|.*(세부|검토)\s*기준", l):
            on = True
        if on:
            if not l.startswith("|"):
                break
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if len(cells) >= 4:
                cells = cells[:-1]  # 마지막 열(선정회사/결과) 제거
            out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)

def screening_tables(val, names):
    """신고서 표 중 후보 이름이 첫 열에 나오는 표. 선정 여부·사유 열은 뺀다. return [ {header, rows{name: row}} ]"""
    tabs, cur = [], None
    for l in val.split("\n"):
        if not l.startswith("|"):
            cur = None
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if cells and re.search(r"회사명|기업명|^회사$|^기업$|^구\s*분$", cells[0]) and len(cells) >= 3:
            keep = [i for i, h in enumerate(cells) if not re.search(r"선정|사유|결과|여부|비고", h)]
            cur = {"header": [cells[i] for i in keep], "keep": keep, "n": len(cells), "rows": {}}
            tabs.append(cur)
            continue
        if cur and cells and cells[0] in names and len(cells) == cur["n"]:
            cur["rows"].setdefault(cells[0], [cells[i] for i in cur["keep"]])
    return [t for t in tabs if t["rows"]]

def main(case, out, pilot=False):
    ap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aliases.json")
    if os.path.exists(ap):
        ALIASES.update(json.load(open(ap, encoding="utf-8")))
    bp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brands.json")
    if os.path.exists(bp):
        BRANDS.update(json.load(open(bp, encoding="utf-8")))
    meta = json.load(open(os.path.join(case, "meta.json"), encoding="utf-8"))
    probes = json.load(open(os.path.join(case, "probes.json"), encoding="utf-8")) if os.path.exists(os.path.join(case, "probes.json")) else {"items": []}
    issuer = meta["corp_name"]
    a0dir = os.path.join(case, "A0_원문")
    val = read(os.path.join(a0dir, "01_공모가_산정근거.md"))
    biz = read(os.path.join(a0dir, "02_발행인_사업의내용.md"))
    fin = read(os.path.join(a0dir, "03_발행인_재무.md"))

    # 후보 풀: 사업 자료가 있는 후보만
    pool = []
    for p in meta["peers"]:
        d = os.path.join(case, "peers", p["name_masked"])
        if os.path.exists(os.path.join(d, "사업의내용.md")):
            pool.append(p)
    seed = int(hashlib.sha256(meta["rcept_no"].encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    order = pool[:]
    rng.shuffle(order)
    fakes = FAKE_NAMES[:]
    rng.shuffle(fakes)
    key = []
    for i, p in enumerate(order):
        key.append({"label": f"후보 {LABELS[i]}", "real": p["name"], "fake": fakes[i],
                    "final": p["status"].startswith("최종"), "per_in_filing": p.get("per_in_filing"),
                    "src_dir": p["name_masked"]})
    all_names = [p["name"] for p in meta["peers"]]
    pool_names = {k["real"] for k in key}
    finals = {k["real"] for k in key if k["final"]}
    tabs = screening_tables(val, pool_names)
    c2_tabs, tab_log = [], []
    for t in tabs:
        have = set(t["rows"])
        if have == pool_names:
            c2_tabs.append(t); tab_log.append(("C2 포함(전 후보)", t["header"]))
        else:
            tab_log.append(("C2 제외(일부 후보만 있어 선정 단계·채택 여부가 드러남)", t["header"]))
    scr = {}

    os.makedirs(out, exist_ok=True)
    # ---------- items ----------
    items = []
    for k in key:
        items.append({"item_id": f"{meta['rcept_no']}-{k['label'][-1]}-FIT", "type": "P적합성", "target": k["label"],
                      "question": f"{k['label']}는 발행사 X와 사업이 비교할 만한 회사인가 (주요 제품·전방산업·매출 구성 기준)"})
        items.append({"item_id": f"{meta['rcept_no']}-{k['label'][-1]}-REQ", "type": "P요건", "target": k["label"],
                      "question": f"{k['label']}는 공시된 비교기업 선정 기준(사업 유사성·일반 요건)을 충족하는가",
                      "has_numbers": any(k["real"] in t["rows"] for t in c2_tabs)})
    items.append({"item_id": f"{meta['rcept_no']}-I-PERIOD", "type": "I기간", "target": "발행사 X",
                  "question": "아래 이익 기간 선택지 각각이 발행사 X의 PER 평가에 적용할 이익으로 적절한가. 선택지마다 판정"})
    with open(os.path.join(out, "items.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["item_id", "type", "target", "question", "has_numbers"])
        w.writeheader()
        for it in items:
            w.writerow(it)

    issuer_biz = biz_excerpt(biz, 9000)
    issuer_fin_t = issuer_fin(fin)
    period_opts = ("이익 '기간' 선택지 (일회성 손익 조정 여부는 이 문항에서 판단하지 않음)\n"
                   "선택지 1: 직전 사업연도(연간) 당기순이익\n"
                   "선택지 2: 최근 누적 중간기간(3·6·9개월) 실적을 12개월로 환산(각각 ×4, ×2, ×4/3)한 당기순이익\n"
                   "선택지 3: 최근 12개월(LTM, 직전 4개 분기 합계) 당기순이익\n"
                   "선택지 4: 직전 사업연도 이익과 최근 연환산 이익의 평균")
    crit = criteria_block(val)

    def peer_block(pk, k, mode, tf=lambda x: x):
        d = os.path.join(case, "peers", k["src_dir"])
        b = biz_excerpt(read(os.path.join(d, "사업의내용.md")), 7000)
        b = re.sub(r"^# .*\n", "", b)
        pk.add(k["_tag"], tf(b))
        pk.add(k["_tag"], tf("재무 요약 (접수일 전 최근 정기보고서)\n" + fin_table(os.path.join(d, "재무_주요.csv"))))
        for t in (tabs if mode == "A0" else c2_tabs):
            if k["real"] in t["rows"]:
                pk.add(k["_tag"], tf("신고서 표의 이 회사 행 (선정 여부·사유 열 제외)\n| " + " | ".join(t["header"]) + " |\n| " + " | ".join(t["rows"][k["real"]]) + " |"))

    # ---------- A0 packet ----------
    pk = Packet("A0")
    pk.note(f"A0 패킷: {issuer} 최초 증권신고서 원문 발췌 (이름·주관사 설명 포함). 원문 전체는 A0_원문/ 폴더.")
    pk.h("1. 발행사 사업 개요")
    pk.add("발행사 " + issuer, issuer_biz)
    pk.h("2. 발행사 요약재무")
    pk.add("발행사 " + issuer, issuer_fin_t)
    pk.h("3. 공모가 산정근거: 비교기업 선정과 적용 이익 (원문)")
    selsec = ""
    for mm in re.finditer(r"^(?:\(\d\)|\d\)|[가-하]\.)?\s*(?:비교|유사)(?:대상)?(?:회사|기업)(?:의)?\s*(?:선정|$)", val, re.M):
        chunk = val[mm.start(): mm.start() + 40000]
        if chunk.count("선정") >= 5:
            selsec = chunk + "\n…(이하 생략)"
            break
    pk.add("주관사 설명", selsec or val[:30000])
    m = re.search(r"\| 평가모형 \|.*?(?=\n[^|])", val, re.S)
    if m:
        pk.add("주관사 설명", m.group(0)[:4000])
    pk.h("4. 비교 후보 회사 자료")
    for k in key:
        k["_tag"] = k["real"]
        pk.add(k["real"], f"### {k['real']} ({'최종 선정' if k['final'] else '후보(미선정 또는 선정 단계 미확인)'})")
        peer_block(pk, k, "A0")
    pk.h("5. 이익 기간 선택지")
    pk.add("질문 자료", period_opts)
    open(os.path.join(out, "A0_패킷.md"), "w", encoding="utf-8").write(pk.text())

    # ---------- C2 packets (3 name conditions) ----------
    # 이름은 먼저 자리표시(⟦i⟧)로 바꾸고 일반화한 뒤, 조건별 표시 이름으로 되돌린다 → 세 조건은 이름 말고 같다
    ph = {k["real"]: f"⟦{i}⟧" for i, k in enumerate(key)}
    msk0 = masker([(issuer, "발행사 X")] + [(k["real"], ph[k["real"]]) for k in key])
    brands = BRANDS.get(meta["rcept_no"], [])
    def msk_common(t):
        t = generalize(msk0(t))
        for b_ in brands:
            t = re.sub(r"(?<![A-Za-z가-힣])" + re.escape(b_) + r"(?![A-Za-z])", "[고유명]", t)
        t = re.sub(r"(⟧)(?=[A-Za-z0-9])", r"\1 ", t)
        return t
    def build_c2(cond):
        fld = {"기본": "label", "가짜이름": "fake", "진짜이름": "real"}[cond]
        disp = {ph[k["real"]]: k[fld] for k in key}
        def msk(t):
            t = msk_common(t)
            for p_, nm_ in disp.items():
                t = t.replace(p_, nm_)
            return t
        pk = Packet("C2")
        pk.note("C2 패킷: 회사 이름, 주관사의 선정 이유 설명, 실제 채택 여부를 뺀 자료. 후보 순서는 무작위.")
        pk.h("1. 발행사 X 사업 개요")
        pk.add("발행사 X", msk(issuer_biz))
        pk.h("2. 발행사 X 요약재무")
        pk.add("발행사 X", msk(issuer_fin_t))
        pk.h("3. 공시된 비교기업 선정 기준 (결과 열 제외)")
        pk.add("선정 기준", msk(crit) if crit else "(선정 기준 표를 자동으로 찾지 못함: 수작업 확인 필요)")
        pk.h("4. 비교 후보 회사 자료")
        for k in key:
            nm = k[fld]
            k["_tag"] = nm
            pk.add(nm, f"### {nm}")
            peer_block(pk, k, "C2", msk)
        pk.h("5. 이익 기간 선택지")
        pk.add("질문 자료", period_opts)
        return pk.text()

    for cond in ["기본", "가짜이름", "진짜이름"]:
        open(os.path.join(out, f"C2_{cond}.md"), "w", encoding="utf-8").write(build_c2(cond))

    # ---------- 재식별 위험 토큰 ----------
    base = read(os.path.join(out, "C2_기본.md"))
    risky = {}
    for m in re.finditer(r"\[C2-p\d+\] \[([^\]]+)\] (.*)", base):
        tag, line = m.group(1), m.group(2)
        for t in (m_.group(0) for m_ in re.finditer(r"[A-Z][A-Za-z0-9&\-]{2,}|[가-힣A-Za-z]*\d+[A-Za-z]+[\w\-]*|[가-힣]{2,}(?:브랜드|시리즈)|['‘「\"][가-힣A-Za-z0-9 ]{2,10}['’」\"]", line)):
            t = t.strip("'‘’「」\"")
            if t in ("K-IFRS", "K-GAAP", "CFS", "OFS", "LTM", "PER", "PBR", "PSR", "EBITDA", "IPO", "OEM", "ODM"):
                continue
            risky.setdefault(tag, {}).setdefault(t, 0)
            risky[tag][t] += 1
    leftovers = [n for n in [k["real"] for k in key] + [issuer] if re.search(SHORT_PRE + re.escape(n) + (SHORT_POST if len(n) <= 3 else ""), base)]
    with open(os.path.join(out, "재식별_점검.md"), "w", encoding="utf-8") as f:
        f.write(f"# 재식별 점검 목록 ({issuer})\n\n")
        f.write("자동으로 찾은 '회사를 알아볼 수 있는 단어' 후보다. 제품 모델명, 영문 브랜드, 고유 상표는 일반명으로 바꾸고, 업계 일반 용어는 그대로 둔다. 그다음 절차서 2.6의 재식별 검사(다른 AI에게 회사 맞히기)를 돌린다.\n\n")
        f.write(f"- 가림본에 남은 실제 회사 이름: {', '.join(leftovers) if leftovers else '없음'}\n\n")
        for tag, d in risky.items():
            top = sorted(d.items(), key=lambda x: -x[1])[:25]
            f.write(f"## {tag}\n" + ", ".join(f"{t}({c})" for t, c in top) + "\n\n")

    # ---------- 흔들기 초안 ----------
    lab = {k["src_dir"]: k["label"] for k in key}
    pr = []
    for it in probes.get("items", []):
        x = {k: it.get(k) for k in ("item_id", "rule", "area", "relation", "matched_text", "threshold_in_filing", "threshold_bounds")}
        sp = it.get("suggested_peer_for_variant")
        x["target_label"] = lab.get(sp, "발행사 X" if it.get("rule", "").startswith("D") else None)
        vs = []
        for v in it.get("variants", []):
            ch = v["change"]
            for src, l in lab.items():
                ch = ch.replace(src, l)
            vs.append({"kind": v["kind"], "change": ch, "expect": v["expect"]})
        x["variants"] = vs
        pr.append(x)
    json.dump({"case": meta["case_id"], "probes": pr}, open(os.path.join(out, "흔들기_초안.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---------- 연구자 전용 키 ----------
    CHOSEN = {"20250314001121": (1, "2024년 온기 조정순이익"), "20250616000353": (4, "2024년 온기 당기순이익과 2025년 1분기 연환산 당기순이익의 평균"),
              "20250625000450": (3, "2025년 1분기 기준 LTM 당기순이익"), "20250627000439": (3, "2025년 1분기 기준 LTM 순이익"),
              "20250630000790": (3, "2025년 1분기 기준 LTM 지배주주 당기순이익"), "20260202000606": (2, "2025년 3분기 연환산 조정 당기순이익"),
              "20260626000715": (3, "2026년 1분기 기준 LTM 지배기업지분 조정 당기순이익"), "20260827001060": (3, "2026년 반기 기준 LTM 당기순이익"),
              "20260904000286": (3, "2026년 상반기 기준 LTM 당기순이익"), "20260907000305": (3, "2026년 2분기 기준 직전 4분기(LTM) 조정 당기순이익"),
              "20261001000579": (3, "2026년 상반기 기준 LTM 당기순이익"), "20261002000390": (3, "2026년 반기 기준 LTM 당기순이익"),
              "20261008000649": (3, "2026년 반기 기준 최근 4개 분기 순이익(외화환산손익·유형자산손상차손환입 조정)"),
              "20261016000412": (2, "2026년 반기말 연환산 조정 당기순이익")}
    ch = CHOSEN.get(meta["rcept_no"])
    if ch:
        applied, chosen, chosen_src = ch[1], [ch[0]], "팀 보고서(공식_참고자료) 기준"
    else:
        m2 = re.search(r"\|\s*적용\s*(재무수치|재무 수치|실적|이익)\s*\|([^\n]*)", val)
        applied = m2.group(2).strip(" |") if m2 else ""
        m3 = re.search(r"적용근거[^\n]*\n\|\s*①\s*\|([^|\n]*)", val)
        if m3:
            applied += " / ① " + m3.group(1).strip()
        if not applied:
            for pat in [r"적용\s*(?:당기)?순이익은\s*([^|\n]{5,90})", r"주당가치를 평가함에 있어[^.]*?(\d{4}\s*년[^.]{0,70}?순이익)", r"(\d{4}\s*년[^|.\n]{0,40}(?:LTM|연환산|과거\s*12\s*개월)[^|.\n]{0,30}순이익)"]:
                mm = re.search(pat, val)
                if mm:
                    applied = mm.group(1).strip(); break
        if re.search(r"평균", applied): chosen = [4]
        elif re.search(r"LTM|12\s*개월|4\s*개\s*분기|직전\s*4", applied): chosen = [3]
        elif re.search(r"연환산", applied): chosen = [2]
        elif re.search(r"온기|\d{4}년\s*(연간|사업연도)?\s*(조정)?\s*(당기)?순이익", applied): chosen = [1]
        else: chosen = []
        chosen_src = "자동 추정: 원문으로 확인 필요"

    for k in key:
        k.pop("_tag", None)
    json.dump({"issuer": issuer, "rcept_no": meta["rcept_no"], "rcept_dt": meta["rcept_dt"], "pilot": pilot,
               "pool": key, "신고서표_처리": [{"처리": a, "열": h} for a, h in tab_log],
               "criteria_found": bool(crit),
               "I기간_실제선택_원문": applied,
               "I기간_실제선택_추정": chosen, "I기간_출처": chosen_src},
              open(os.path.join(out, "_연구자전용_정답키.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(issuer, "pool", len(key), "final", sum(k["final"] for k in key), "tabs", len(tabs), "c2tabs", len(c2_tabs), "crit", bool(crit),
          "sizes", len(open(os.path.join(out, "C2_기본.md"), encoding="utf-8").read()), "left", leftovers)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], len(sys.argv) > 3)
