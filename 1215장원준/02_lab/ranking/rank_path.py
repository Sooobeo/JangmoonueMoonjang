"""공동 수용 목록 U의 탐색용 순위 비교. Python 3.9 이상, 표준 라이브러리만 사용."""
import argparse
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

U_COLUMNS = ("item_id", "cluster_id", "p8", "r8", "original4", "blind8", "repeat8", "direct")
GOLD_COLUMNS = ("item_id", "gold")
ID = re.compile(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣._-]{0,127}")
METHODS = ("P", "S", "R8", "Blind2", "Blind8", "Repeat8", "Direct", "Random", "Hybrid")
VERSION = "ipo-rank-path-3"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse(data, columns):
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(next(reader, [])) != columns:
        raise ValueError("열 이름과 순서 확인 필요 " + ",".join(columns))
    rows = {}
    for cells in reader:
        line = str(reader.line_num) + "행 "
        if len(cells) != len(columns):
            raise ValueError(line + "빈 행 또는 열 개수 불일치")
        row = dict(zip(columns, cells))
        item = row["item_id"]
        if not ID.fullmatch(item) or item in rows:
            raise ValueError(line + "문항 ID 형식 오류 또는 중복")
        if columns == U_COLUMNS:
            if not ID.fullmatch(row["cluster_id"]):
                raise ValueError(line + "묶음 ID 형식 오류")
            for col, regex in (("p8", r"[YN?]{8}"), ("r8", r"[CM?]{8}"),
                               ("original4", r"(?:[YN?]{4}|----)"), ("blind8", r"[CM?]{8}"),
                               ("repeat8", r"[CM?]{8}"), ("direct", r"[CM?]")):
                if not re.fullmatch(regex, row[col]):
                    raise ValueError(line + col + " 응답 형식 오류")
        elif row["gold"] not in ("conflict", "match", "unknown"):
            raise ValueError(line + "정답은 conflict, match, unknown 중 하나")
        rows[item] = row
    if not rows:
        raise ValueError("문항이 없습니다. U가 비어 있으면 순위 비교를 생략하세요.")
    if columns == U_COLUMNS and len({r["original4"] == "----" for r in rows.values()}) != 1:
        raise ValueError("혼합 비교 생략(----)은 U 전체에서만 허용됩니다.")
    return dict(sorted(rows.items()))


def signed(answers):
    # 각 쌍의 첫 답은 같은 수치에 O를 붙인 경우, 둘째는 X를 붙인 경우다.
    return answers[::2].count("Y") - answers[1::2].count("Y")


def scores(row):
    p, r, orig = row["p8"], row["r8"], row["original4"]
    # 한 성분의 값도 리스트로 감싸서 사전식 순위와 같은 규칙으로 다룬다.
    blind,repeat,d = row["blind8"],row["repeat8"],row["direct"]
    return {
        "Blind2": None if "?" in blind[:2] else [blind[:2].count("C")],
        "Blind8": None if "?" in blind else [blind.count("C")],
        "Repeat8": None if "?" in repeat else [repeat.count("C")],
        "Direct": None if d=="?" else [d.count("C")],
        "Random": [0],
        "P": None if "?" in p else [sum(a != b for a, b in zip(p, "NNYYNNYY"))],
        "S": None if "?" in p else [signed(p)],
        "R8": None if "?" in r else [r.count("C")],
        "Hybrid": None if "?" in r[:4] or "?" in orig or orig == "----"
                  else [r[:4].count("C"), signed(orig)],
    }


def k_of(n, percent):
    return max(1, (n * percent + 50) // 100) if n else 0


def weights(values, k, missing_first):
    """순위 경계의 동점에 같은 유리수 가중치를 부여한다."""
    if not 0 <= k <= len(values):
        raise ValueError("검토 수 범위 오류")
    groups = defaultdict(list)
    for i, v in enumerate(values):
        key = ((v is None) == missing_first, tuple(v or ()))
        groups[key].append(i)
    left, w = k, [F(0)] * len(values)
    for key in sorted(groups, reverse=True):
        group = groups[key]
        fill = min(left, len(group))
        for i in group:
            w[i] = F(fill, len(group))
        left -= fill
        if not left:
            break
    if sum(w) != k:
        raise ArithmeticError("가중치의 합이 K와 다릅니다.")
    return w


def delta_bounds(h, m, unresolved_diffs):
    """미확정 문항이 양쪽에서 같은 정답을 갖는다는 제약 아래의 정확한 범위."""
    if not m:
        return None, None
    low = high = F(h, m)
    ordered = sorted(unresolved_diffs)
    low_sum = high_sum = F(h)
    for j, (small, large) in enumerate(zip(ordered, reversed(ordered)), 1):
        low_sum += small
        high_sum += large
        low = min(low, low_sum / (m + j))
        high = max(high, high_sum / (m + j))
    return low, high


def build_lock(u_data, gold_sha, full_gold=False):
    if not re.fullmatch(r"[0-9a-f]{64}", gold_sha):
        raise ValueError("정답 파일 SHA-256 형식 오류")
    inputs = parse(u_data, U_COLUMNS)
    methods = METHODS if next(iter(inputs.values()))["original4"] != "----" else METHODS[:-1]
    items = [{"id": item, "cluster": row["cluster_id"],
              "scores": {k: v for k, v in scores(row).items() if k in methods}}
             for item, row in inputs.items()]
    runs = []
    for percent in (10, 20):
        k = k_of(len(items), percent)
        for policy in ("last", "first"):
            w = {}
            for method in methods:
                values = [item["scores"][method] for item in items]
                w[method] = list(map(str, weights(values, k, policy == "first")))
            runs.append({"pct": percent, "K": k, "missing": policy, "weights": w})
    return {"version": VERSION, "u_sha256": sha256(u_data), "gold_sha256": gold_sha,
            "allow_gold_outside_u": full_gold, "items": items, "runs": runs}


def serialize(lock):
    return (json.dumps(lock, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def fixed(value):
    return "" if value is None else f"{float(value):.8f}"


def compare(lock, gold_data):
    if sha256(gold_data) != lock["gold_sha256"]:
        raise ValueError("봉인 뒤 정답 파일이 바뀌었습니다.")
    gold = parse(gold_data, GOLD_COLUMNS)
    items = lock["items"]
    ids = {it["id"] for it in items}
    if ids - gold.keys() or (not lock["allow_gold_outside_u"] and gold.keys() - ids):
        raise ValueError("정답과 U의 문항 ID가 다릅니다. 전체 사전 정답표는 freeze --full-gold로 등록하세요.")
    y = [gold[it["id"]]["gold"] for it in items]
    n, m, b = len(items), y.count("conflict"), y.count("unknown")
    clusters = {it["cluster"] for it in items}
    positive_groups = {it["cluster"] for it, v in zip(items, y) if v == "conflict"}
    for run in lock["runs"]:
        ref = list(map(F, run["weights"]["R8"]))
        for method in METHODS:
            if method == "R8" or method not in run["weights"]:
                continue
            test = list(map(F, run["weights"][method]))
            hp = sum((a for a, v in zip(test, y) if v == "conflict"), F(0))
            hr = sum((a for a, v in zip(ref, y) if v == "conflict"), F(0))
            unknown = [a - r for a, r, v in zip(test, ref, y) if v == "unknown"]
            low, high = delta_bounds(hp - hr, m, unknown)
            missing_t = sum(it["scores"][method] is None for it in items)
            missing_r = sum(it["scores"]["R8"] is None for it in items)
            notes = ["pilot_only"]
            if not m:
                notes.append("no_confirmed_conflict")
            if not y.count("match"):
                notes.append("no_confirmed_match")
            if n == run["K"]:
                notes.append("review_all")
            if missing_t == n or missing_r == n:
                notes.append("all_missing_for_a_method")
            if test == ref:
                notes.append("identical_top_weights")
            yield {
                "method": method, "reference": "R8", "pct": run["pct"], "missing": run["missing"],
                "n": n, "K": run["K"], "clusters_in_U": len(clusters),
                "clusters_with_conflict": len(positive_groups), "conflict": m,
                "match": n - m - b, "unknown": b, "missing_method": missing_t,
                "missing_R8": missing_r, "hits_method": fixed(hp), "hits_R8": fixed(hr),
                "gained_weight": fixed(sum(max(a-r,F(0)) for a,r,v in zip(test,ref,y) if v=="conflict")),
                "displaced_weight": fixed(sum(max(r-a,F(0)) for a,r,v in zip(test,ref,y) if v=="conflict")),
                "net_hits": fixed(hp - hr), "recall_method": fixed(hp / m if m else None),
                "recall_R8": fixed(hr / m if m else None),
                "delta_pp": fixed(100 * (hp - hr) / m if m else None),
                "low_pp": fixed(100 * low if m else None),
                "high_pp": fixed(100 * high if m else None), "notes": "|".join(notes)
            }


def write_new(path, data):
    with path.open("xb") as f:
        f.write(data)


def run(args):
    if args.operation == "seal":
        data = args.gold.read_bytes()
        parse(data, GOLD_COLUMNS)
        write_new(args.digest, (sha256(data) + "\n").encode("ascii"))
        print("정답표 SHA-256을 저장했습니다. 정답 원본은 판정 담당자가 보관하세요.")
    elif args.operation == "freeze":
        lock = build_lock(args.u.read_bytes(), args.digest.read_text(encoding="ascii").strip(),
                          args.full_gold)
        frozen = serialize(lock)
        write_new(args.lock, frozen)
        print("순위 잠금 파일 SHA-256", sha256(frozen))
    else:
        frozen = args.lock.read_bytes()
        meta = json.loads(frozen)
        lock = build_lock(args.u.read_bytes(), meta["gold_sha256"], meta["allow_gold_outside_u"])
        if frozen != serialize(lock):
            raise ValueError("U 또는 잠금 파일이 변경됐습니다.")
        rows = list(compare(lock, args.gold.read_bytes()))
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        write_new(args.results, stream.getvalue().encode("utf-8-sig"))
        print("탐색 결과", len(rows), "행을 저장했습니다. 통계적 우위 판정은 포함하지 않습니다.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    for name, fields, usage in [
        ("seal", ["gold", "digest"], "정답 담당자가 정답표의 해시 생성"),
        ("freeze", ["u", "digest", "lock"], "정답표 없이 점수와 포함 가중치 잠금"),
        ("score", ["u", "lock", "gold", "results"], "잠금을 확인하고 정답표 결합")]:
        child = sub.add_parser(name, help=usage)
        for field in fields:
            child.add_argument(field, type=Path)
        if name == "freeze":
            child.add_argument("--full-gold", action="store_true",
                               help="U 밖의 문항도 들어 있는 사전 정답표 허용")
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, ValueError, csv.Error, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
