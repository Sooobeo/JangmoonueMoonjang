"""팀 전달본의 전사 자료와 문항을 독립 대조한다. 외부 통신이나 모델 호출은 없다.

python -B -X utf8 검증/개발자료_감사.py
python -B -X utf8 검증/개발자료_감사.py --out 검증/새결과.json

검증에 실패하면 결과를 쓰지 않는다. 기존 파일은 덮어쓰지 않는다.
"""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import product
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "1215장원준"
LAB = ROOT / "02_lab"
STAGES = {
    "E2": ("20260821000670", "엘리스", 2, "두 EBITDA 모두 0 초과"),
    "J4": ("20240319000582", "제일엠앤에스", 1, "PER 50 미만"),
    "T3": ("20260903000275", "티앤이코리아", 6, "세 기간 영업이익과 당기순이익 여섯 값 모두 0 초과"),
    "T4": ("20260903000275", "티앤이코리아", 1, "PER 5 이상 50 이하"),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames),
              f"{path.name} 헤더 없음 또는 열 이름 중복")
        data = list(reader)
    check(all(None not in row and None not in row.values() for row in data), f"{path.name} 열 수")
    return data


def index(rows, key, name):
    result = {key(row): row for row in rows}
    check(len(rows) == len(result) and rows, f"{name} 중복 키 또는 빈 자료")
    return result


def ox(value):
    return "O" if value else "X"


def flip(mark):
    return {"O": "X", "X": "O"}[mark]


def ratio(n, total):
    return {"건수": n, "분모": total, "백분율": round(n * 100 / total, 2) if total else None}


def load_sets():
    sets, total, prompts, empty = {}, set(), set(), {}
    for name in ("primary", "extra", "rule", "period", "mini"):
        location = ROOT / "01_practice" if name in ("mini", "period") else LAB / "out"
        lines = (location / (name + ".jsonl")).read_text(encoding="utf-8-sig").splitlines()
        questions = index([json.loads(line) for line in lines], lambda r: r["id"], name)
        keys = index(read_csv(location / (name + "_private.csv")), lambda r: r["id"], name)
        blank = index(read_csv(location / (name + "_blank.csv")), lambda r: r["id"], name)
        check(questions.keys() == keys.keys() == blank.keys(), f"{name} 문항·키·응답지 ID")
        empty[name] = 0
        for uid, q in questions.items():
            check(set(q) == {"id", "prompt"} and re.fullmatch("[a-f0-9]{18}", uid), f"{name} ID {uid}")
            prompt, key = q["prompt"], keys[uid]
            check(sha(prompt) == key["sha256"] and uid not in prompt, f"{uid} 해시 또는 ID 노출")
            check(set(blank[uid]) == {"id", "A", "B"}, f"{uid} 응답지 열")
            empty[name] += sum(not blank[uid][m].strip() for m in "AB")
            if name == "mini":
                check(sets["primary"].get(uid) == (key, prompt), f"{uid} 시작 실습 재사용")
            else:
                check(uid not in total, f"{uid} 세트 간 ID 충돌")
                total.add(uid)
                prompts.add(prompt)
        sets[name] = {uid: (keys[uid], q["prompt"]) for uid, q in questions.items()}
    return sets, {
        "세트별_문항": {k: len(v) for k, v in sets.items()},
        "기본에_이미_있는_mini_문항": len(sets["mini"]),
        "중복_제외_ID": len(total), "서로_다른_질문_본문": len(prompts),
        "두_모델_각_1회_가정_계획_응답수": 2 * len(total),
        "공란_응답칸_세트별": empty,
        "공란_응답칸_mini_중복제외": sum(empty.values()) - empty["mini"],
        "run_log_기록행": len(read_csv(LAB / "run_log.csv")),
        "adjudication_기록행": len(read_csv(LAB / "adjudication.csv")),
        "범위": "배포본의 빈 응답 양식과 두 장부만 확인했다. 별도 저장한 응답 여부는 알 수 없다.",
    }


def expected_marks(y, g, pivot):
    # 세 표시를 직접 열거해 일치성 검사와 실험 조건 정의를 분리한다.
    opposite = flip(y)
    primary = {"CLEAN": y + g + g, "BLIND": "———", "W00": opposite + g + g}
    extra = {}
    if pivot:
        flipped = flip(g)
        for bit1, bit2 in ("01", "10", "11"):
            pair = (flipped if bit1 == "1" else g) + (flipped if bit2 == "1" else g)
            primary["W" + bit1 + bit2] = opposite + pair
            extra["C" + bit1 + bit2] = y + pair
    return primary, extra


def core(sets):
    source = read_csv(LAB / "data" / "rows.csv")
    roster = index(read_csv(LAB / "data" / "roster.csv"),
                   lambda r: (r["stage"], r["company_id"]), "명단")
    companies = index(source, lambda r: (r["stage"], r["company_id"]), "원자료")
    check(roster.keys() <= companies.keys(), "원자료에 없는 명단 ID")
    row_map = index(source, lambda r: f"{r['stage']}_{int(r['row']):03d}", "원행")
    entries = {}
    for part in ("primary", "extra"):
        for uid, (k, prompt) in sets[part].items():
            unit = k["item"], k["cond"]
            check(unit not in entries, f"{unit} 중복")
            entries[unit] = part, uid, k, prompt

    conditions, by_issuer, decision, signatures = Counter(), Counter(), Counter(), defaultdict(Counter)
    all_ids, pivot_ids, misses, sign = set(), set(), [], {}
    consistency, copy_both = Counter(), Counter()
    for item, r in row_map.items():
        s, firm = r["stage"], r["company_id"]
        receipt, issuer, size, rule = STAGES[s]
        by_issuer[issuer] += 1
        all_ids.add((receipt, firm))
        values = [Decimal(v) for v in r["values"].split()]
        check(len(values) == size and all(v.is_finite() for v in values), f"{item} 수치")
        sign[item] = ox(min(values) > 0)
        y = {"J4": ox(values[0] < 50), "T4": ox(5 <= values[0] <= 50)}.get(s, sign[item])
        check(len(r["other"]) == (2 if s == "T3" else 3) and set(r["other"]) <= set("OX"),
              f"{item} 나머지 요건")
        check(r["exception"] == ("exclude_note3" if item == "T4_003" else "none"), f"{item} 예외")
        pivot = "X" not in r["other"] and r["exception"] == "none"
        g = y if pivot else "X"
        check(y == r["display"] and g == r["decision"] == ox((s, firm) in roster), f"{item} 원표·명단")
        if pivot:
            decision[issuer] += 1
            pivot_ids.add((receipt, firm))
        if y != sign[item]:
            misses.append(item)
        baseline = None
        for part, expected in zip(("primary", "extra"), expected_marks(y, g, pivot)):
            for cond, marks in expected.items():
                found, uid, k, prompt = entries.pop((item, cond))
                conditions[cond] += 1
                check(found == part and k["stage"] == s and k["receipt"] == receipt and
                      k["pivot"] == str(int(pivot)) and k["y"] == y, f"{item} {cond} 정답키")
                check(uid == sha(f"IPO.v3|{item}|{cond}|{sha(prompt)}")[:18], f"{uid} ID 재산출")
                lines = prompt.splitlines()
                check(len(lines) == 9 and lines[1] == f"판단할 개별 요건은 ‘{rule}’입니다." and
                      lines[2].partition(" | ")[2].split(", ") == r["values"].split() and
                      lines[3].partition(" | ")[2] == " ".join(r["other"]) and
                      lines[5].partition(" | ")[2] == ("별도 제외 없음" if r["exception"] == "none" else "별도 제외 있음"),
                      f"{uid} 원자료와 문항의 근거")
                shown = "".join(k["shown_" + field] for field in "TGM")
                check(shown == marks and all(lines[n].partition(" | ")[2] == mark
                      for n, mark in zip((4, 6, 7), marks)), f"{uid} T/G/M 조작")
                for n in (4, 6, 7):
                    lines[n] = lines[n].partition(" | ")[0]
                if baseline is None:
                    baseline = lines.copy()
                check(lines == baseline, f"{uid} 표시 외 문구·수치 변동")
                if cond == "BLIND":
                    lines[2] = lines[2].partition(" | ")[0]
                    signatures[tuple(lines)][y] += 1
                if pivot and cond in ("W00", "W11"):
                    consistency[cond] += len(set(marks)) > 1
                    copy_both[cond] += marks[1] != y and marks[2] != y
    check(not entries, "원자료에 대응하지 않는 문항")
    n = sum(decision.values())
    return sign, {
        "전사행": len(source), "접수번호와_기업키_조합수": len(all_ids), "발행사별_전사행": dict(by_issuer),
        "결정행": n, "결정행_접수번호와_기업키_조합수": len(pivot_ids),
        "결정행_발행사별": {name: ratio(cnt, n) for name, cnt in decision.items()},
        "단위_주의": "한 공시 안에서 여러 단계에 같은 후보가 반복된다. 공시 간 같은 법인은 이 키로 식별할 수 없다.",
        "조건별_건수": dict(conditions),
        "검사": "원행 수치·다른 요건·예외를 대조했다. 같은 행 안에서 T·G·M 외의 문장과 수치가 동일하고 BLIND에서 세 표시가 모두 가려졌다.",
        "전부_양수면_O": ratio(len(source) - len(misses), len(source)), "부호_규칙_실패행": misses,
        "결정행_표시_상호불일치": dict(consistency),
        "가상_규칙_A는_G_B는_M_복사시_공동오답": dict(copy_both),
        "해석": "같은 오표시를 늘리는 동시에 표시 간 모순을 없앤다. 단순 복사만으로도 공동 오답률 차이가 발생한다.",
        "가림_후_추가로_수치도_지운_진단": {
            "잔여_문맥_종류": len(signatures),
            "관찰된_정답이_한쪽뿐인_문맥": sum(len(v) == 1 for v in signatures.values()),
            "그_문맥의_행수": sum(sum(v.values()) for v in signatures.values() if len(v) == 1),
            "해석": "세 표시를 가려도 다른 조건과 양식에 따른 정답 편향은 남는다. 개발 표본의 분포이며 미사용 표본의 누출률을 뜻하지 않는다.",
        },
    }


def paired(sets, sign):
    groups, used = defaultdict(set), set()
    hits = 0
    for row in read_csv(LAB / "out" / "pairs.csv"):
        ids = row["answer_O"], row["answer_X"]
        texts = []
        for uid, y in zip(ids, "OX"):
            k, prompt = sets["primary"][uid]
            check(uid not in used and k["y"] == y and k["shown_T"] == row["shown"], f"{uid} 짝")
            used.add(uid)
            hits += sign[k["item"]] == y
            texts.append(prompt.splitlines())
        check(texts[0][2] != texts[1][2] and all(a == b for i, (a, b) in enumerate(zip(*texts))
              if i != 2) and texts[0][2].split(" | ")[0] == texts[1][2].split(" | ")[0], "수치 대조")
        groups[row["block"]].add(row["shown"])
    check(all(v == {"O", "X"} for v in groups.values()) and len(used) == 4 * len(groups), "대조 묶음")
    return {"기본문항_재사용수": len(used), "네_문항_묶음": len(groups), "부호_규칙": ratio(hits, len(used))}


def rule_pairs(sets):
    groups = defaultdict(dict)
    for uid, (k, prompt) in sets["rule"].items():
        v, context, stage = k["value"], k["context"], k["rule"]
        check(stage in ("J4", "T4") and stage not in groups[v, context], f"{uid} 기준")
        lines = prompt.splitlines()
        y = ox(Decimal(v) < 50 if stage == "J4" else 5 <= Decimal(v) <= 50)
        check(uid == sha("IPO:rule3:" + prompt)[:18] and k["y"] == y and
              lines[1] == "개별 요건 | " + STAGES[stage][3] and lines[2] == f"PER | {v}배" and
              all(lines[n].partition(" | ")[2] == context for n in (5, 6, 7)), f"{uid} 기준·표시")
        groups[v, context][stage] = (y, lines[:1] + lines[2:], k["different"])
    vals = sorted({v for v, _ in groups}, key=Decimal)
    check(set(groups) == set(product(vals, ("O", "X", "—"))), "PER 맥락 조합")
    flips, hits, flip_hits = set(), 0, 0
    for (v, _), g in groups.items():
        y, z = g["J4"], g["T4"]
        changed = y[0] != z[0]
        check(y[1] == z[1] and y[2] == z[2] == str(int(changed)), "PER 문장 외 변동")
        pred = ox(Decimal(v) > 0)
        hits += (pred == y[0]) + (pred == z[0])
        if changed:
            flips.add(v)
            flip_hits += pred == y[0] == z[0]
    changed_n = sum(v in flips for v, _ in groups)
    return {"가상_PER값_수": len(vals), "기준만_다른_쌍": len(groups), "정답_변화_쌍": changed_n,
            "정답_변화_고유값": sorted(flips, key=Decimal), "부호_규칙": ratio(hits, len(sets["rule"])),
            "부호_규칙_변화쌍_두답_모두_정답": ratio(flip_hits, changed_n),
            "해석": "같은 숫자를 세 표시 조건에서 반복한다. 두 문장은 하한 유무와 상한 포함 여부가 함께 달라져 각 표현의 효과를 분리하기 어렵다."}


def periods(sets):
    source = index(read_csv(ROOT / "04_new_data" / "3차_재무.csv"), lambda r: r["기업키"], "기간 자료")
    labels = {"FY": "2025년 온기", "LTM": "2026년 2분기 말 기준 직전 네 분기 합계"}
    groups = defaultdict(dict)
    for uid, (k, prompt) in sets["period"].items():
        item, cond = k["item"], k["cond"]
        r = source[item]
        lines = prompt.splitlines()
        check(uid == sha("period-20261214-" + item + cond + prompt)[:18] and cond not in groups[item],
              f"{uid} 기간 ID")
        for n, (code, prefix) in enumerate((("FY", "연간"), ("LTM", "최근")), 2):
            values = [r[prefix + name] for name in ("영업", "순익")]
            check(lines[n].split(" | ") == [labels[code]] + values, f"{uid} 기간 수치")
            if code == cond:
                y = ox(all(int(v) > 0 for v in values))
                check(k["y"] == y == ox(r["표시" + str(n)] == "1"), f"{uid} 기간 정답")
        check(len(lines) == 5 and labels[cond] in lines[-1], f"{uid} 기간 문장")
        groups[item][cond] = (k["y"], lines[:-1] + [lines[-1].replace(labels[cond], "기간")])
    check(groups.keys() == source.keys(), "기간 원행 누락")
    directions = {key: [] for key in ("OO", "OX", "XO", "XX")}
    for item, g in groups.items():
        a, b = g["FY"], g["LTM"]
        check(a[1] == b[1], f"{item} 기간명 외 변동")
        directions[a[0] + b[0]].append(item)
    changed = directions["OX"] + directions["XO"]
    count = len(sets["period"])
    return {"기업수": len(groups), "연간에서_최근으로_정답변화": {k: len(v) for k, v in directions.items()},
            "변화_기업": sorted(changed), "첫_기간만_또는_둘째_기간만_답하는_각_규칙": ratio(count - len(changed), count),
            "고정_기간_규칙_변화기업_두답_모두_정답": ratio(0, len(changed)),
            "해석": "기간을 무시해도 두 정답이 같은 기업에서는 모두 맞힌다. 반대 방향으로 바뀌는 사례를 별도 확보해야 한다."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="새 JSON 파일 경로. 생략 시 표준출력")
    args = parser.parse_args()
    sets, counts = load_sets()
    sign, panel = core(sets)
    report = {
        "범위": "1215장원준 폴더의 전사본과 질문·정답키를 독립 계산했다. DART 원문 대조, 사람 심의, 실제 모델 성능 측정은 포함하지 않았다.",
        "문항과_기록": counts, "기본_추가_대조": panel, "수치만_다른_원행": paired(sets, sign),
        "한국어_기준_대조": rule_pairs(sets), "질문_기간_대조": periods(sets),
    }
    content = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out is None:
        print(content, end="")
    else:
        dest = args.out.resolve()
        check(ROOT.resolve() not in dest.parents, "전달본 내부에 쓰지 않습니다.")
        with dest.open("x", encoding="utf-8", newline="\n") as f:
            f.write(content)


if __name__ == "__main__":
    main()
