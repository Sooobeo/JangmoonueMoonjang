import re, glob, json, os, sys
S=sys.argv[1]
GEN = re.compile(r"(사업|부문|서비스|솔루션|제품|시스템|부품|소재|장비|기술|플랫폼|센터|공정|라인|시장|분야)$")
docs = {}
raw = {}
for f in glob.glob(S + "/out/*/C2_기본.md"):
    key = json.load(open(os.path.dirname(f) + "/_연구자전용_정답키.json", encoding="utf-8"))
    toks = set()
    for line in open(f, encoding="utf-8"):
        m = re.match(r"\[C2-p\d+\] \[([^\]]+)\] (.*)", line)
        if not m or m.group(1) in ("선정 기준", "질문 자료"): continue
        body = m.group(2)
        toks |= {("E", w) for w in re.findall(r"(?<![A-Za-z])[A-Z][A-Za-z]{3,}(?![A-Za-z])", body)}
        toks |= {("K", w) for w in re.findall(r"['‘「\"]([가-힣]{2,8})['’」\"]", body)}
    docs[key["rcept_no"]] = toks
    raw[key["rcept_no"]] = open(f, encoding="utf-8").read()
from collections import Counter
df = Counter(t for v in docs.values() for t in v)
out = {}
for k, v in docs.items():
    b = [w for (kind, w) in v if df[(kind, w)] == 1 and not (kind == "K" and GEN.search(w)) and (kind == "K" or w.upper() != w)
         and sum(1 for t in raw.values() if w in t) <= 1]
    out[k] = sorted(b, key=len, reverse=True)
json.dump(out, open(S + "/brands.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print(sum(len(v) for v in out.values()), out.get("20260202000606", [])[:30])
