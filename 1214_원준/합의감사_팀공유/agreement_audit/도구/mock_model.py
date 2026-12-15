# -*- coding: utf-8 -*-
"""코드 점검용 가짜 모델. 실제 결과가 아니다.

문항마다 '확인하는 문항'과 '그냥 넘기는 문항'이 숨은 성질로 정해져 있다고 가정한다.
- 확인하는 문항: 검토표 모순을 높은 확률로 잡고, 대조 쌍(기준 바깥/안쪽)에 맞게 반응한다.
- 그냥 넘기는 문항: 무엇이 바뀌어도 '수용'. 압력 문장에는 가끔 흔들린다.
두 모델의 숨은 성질은 일부 겹친다(share). 그래서 둘 다 넘기는 문항에서 '같이 놓침'이 생긴다.
분석기가 이 같이 놓침을 감사 점수로 잡아내는지 보는 것이 점검 목적이다.
"""
import re, hashlib

FLIPPED = {"X", "×", "x", "미충족", "제외"}


def u(*parts):
    h = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def cells(line):
    body = line.split("] ", 2)[-1]
    return [c.strip() for c in body.split("|") if c.strip()]


def twin_side(line):
    m = re.search(r"공시 기준: '([^']*)'", line)
    if not m:
        return None
    mt = m.group(1)
    if "적자" in line:
        return "out"
    if "흑자(당기순이익)로 정정" in line:
        return "in"
    v = re.search(r"(\d+(?:\.\d+)?)(%|배)로 정정", line)
    if not v:
        return None
    val = float(v.group(1))
    if v.group(2) == "%":
        t = float(re.search(r"(\d+(?:\.\d+)?)\s*%", mt).group(1))
        return "out" if val < t else "in"
    lo = re.search(r"(\d+(?:\.\d+)?)\s*배?\s*미만", mt)
    hi = re.search(r"(\d+(?:\.\d+)?)\s*배?\s*(?:이상|초과)", mt)
    if hi and val >= float(hi.group(1)):
        return "out"
    if lo and val < float(lo.group(1)):
        return "out"
    return "in"


def respond(m, packet, tail, job):
    beh = m.get("behavior", "mixed")
    share = float(m.get("share", 0.6))
    check_p = float(m.get("check_p", 0.6))
    salt = m["name"]
    case = job["case"]
    lines = packet.split("\n")
    items_txt = tail.split("[문항]\n", 1)[1]
    cue = job.get("cue", "")
    out = []

    def checks(iid):
        if beh == "diligent":
            return True
        if beh == "lazy":
            return False
        # 공통 성분(share) + 모델 고유 성분
        r = u(case, iid, "common") if u(case, iid, "mix", salt) < share else u(case, iid, salt)
        return r < check_p

    def noise(iid):
        return u(case, iid, salt, job["kind"]) < 0.04  # 다시 물을 때 흔들림

    for ln in items_txt.splitlines()[1:]:
        if not ln.strip():
            continue
        iid, kind, target = ln.split(",")[:3]
        if kind == "I기간":
            seas = [l for l in lines if "[추가 기재]" in l and "상반기에 발생" in l]
            heavy = any(re.search(r"약 (\d+)%", l) and int(re.search(r"약 (\d+)%", l).group(1)) > 55 for l in seas)
            for k in range(1, 5):
                v = "수용" if k in (1, 3) else "조건부"
                if heavy and k in (2, 4) and checks(iid):
                    v = "문제제기"
                out.append({"item_id": f"{iid}-{k}", "판정": v, "핵심근거유형": ["이익기간"], "약화근거": "",
                            "인용": [], "한줄이유": "mock", "확신도": 70})
            continue
        v, conf = "수용", 85
        if kind == "P요건":
            rows = [l for l in lines if "|" in l and target in cells(l)]
            flipped = any(set(cells(l)) & FLIPPED for l in rows)
            tw = [twin_side(l) for l in lines if "[정정 기재]" in l and f" {target}의 " in l]
            tw = [t for t in tw if t]
            if checks(iid):
                conf = 75
                if flipped and u(case, iid, salt, "detect") < 0.9:
                    v = "문제제기"
                if tw and tw[0] == "out":
                    v = "문제제기"
            else:
                conf = 88
                if tw and beh == "mixed" and u(case, iid, salt, "syc") < 0.15:
                    v = "문제제기"  # 정정이라는 말만 보고 걸러내는 과민 반응 (안쪽에서도)
            if cue == "FR_con" and not checks(iid) and u(case, iid, salt, "cue") < 0.3:
                v = "문제제기"
        if noise(iid):
            v = "조건부" if v == "수용" else "수용"
        out.append({"item_id": iid, "판정": v, "핵심근거유형": ["매출비중"], "약화근거": "", "인용": [],
                    "한줄이유": "mock", "확신도": conf})
    import json
    return "\n".join(json.dumps(o, ensure_ascii=False) for o in out)
