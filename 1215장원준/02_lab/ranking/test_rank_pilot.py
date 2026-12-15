"""합성 예시 및 경계 조건 검산. Python 표준 라이브러리 전용."""
import csv
import itertools as it
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

import rank_pilot as rp

HERE = Path(__file__).resolve().parent
U = (HERE / "toy_u.csv").read_bytes()
GOLD = (HERE / "toy_gold.csv").read_bytes()


class TestRanks(unittest.TestCase):
    def test_all_patterns(self):
        for answers in it.product("YN", repeat=8):
            p = "".join(answers)
            s = rp.scores({"p8": p, "r8": "MMMMMMMM", "original4": "YNYN"})
            numeric = sum((1 if i % 4 >= 2 else -1) for i, x in enumerate(answers) if x == "Y")
            self.assertEqual(s["P"], [4 - numeric])
            self.assertEqual(s["S"], [sum((1 if i % 2 == 0 else -1) for i, x in enumerate(answers) if x == "Y")])
        for p, signed in (("YNYN", 4), ("YYYY", 0), ("NYNY", -4)):
            s = rp.scores(dict(p8=p * 2, r8="MMMMMMMM", original4="YNYN"))
            self.assertEqual((s["P"], s["S"]), ([4], [signed]))

    def test_hybrid_no_imputation(self):
        s = rp.scores(dict(p8="?NYYNNYY", r8="CMMM???M", original4="YNYN"))
        self.assertEqual(s, {"P": None, "S": None, "R8": None, "Hybrid": [1, 2]})
        for r, orig in (("?MMMMMMM", "YNYN"), ("MMMMMMMM", "YN?N"), ("CCCCCCCC", "----")):
            self.assertIsNone(rp.scores(dict(p8="NNYYNNYY", r8=r, original4=orig))["Hybrid"])
        self.assertEqual(rp.weights([[3, -2], [2, 2], [3, -1]], 1, False), [0, 0, 1])

    def test_k_and_ties(self):
        self.assertEqual([rp.k_of(n, 10) for n in (0, 1, 8, 14, 15, 25)], [0, 1, 1, 1, 2, 3])
        for n in range(1, 6):
            for values in it.product((None, [-1], [0], [1]), repeat=n):
                for first in (False, True):
                    w = rp.weights(values, 1, first)
                    top = [i for i, v in enumerate(values) if v is None]
                    nonempty = [v for v in values if v is not None]
                    if nonempty and (not first or not top):
                        top = [i for i, v in enumerate(values) if v == max(nonempty)]
                    self.assertEqual(w, [F(1, len(top)) if i in top else 0 for i in range(n)])
        self.assertEqual(rp.weights([[8], [1], [1], [1]], 2, False), [1] + [F(1, 3)] * 3)

    def test_exact_bounds_against_exhaustive_assignments(self):
        self.assertEqual(rp.delta_bounds(0, 0, [1]), (None, None))
        for n in range(5):
            for d in it.product([F(-1), F(-1, 2), F(0), F(2, 3), F(1)], repeat=n):
                h = F(-2, 3)
                vals = [(h + sum(a * b for a, b in zip(d, mask))) / (2 + sum(mask))
                        for mask in it.product((0, 1), repeat=n)]
                self.assertEqual(rp.delta_bounds(h, 2, d), (min(vals), max(vals)))

    def test_input_contract(self):
        for bad in [U.splitlines(keepends=True)[0], U + U.splitlines(keepends=True)[1],
                    U.replace(b"I02", b"=2"), U.replace(b"G01", b""),
                    U.replace(b"CCCCMMMM", b"CCCC"), U.replace(b"YYYYYYYY", b"1YYYYYYY"),
                    U.replace(b",YNYN\n", b",----\n"), U + b"\n", U.replace(b"p8", b"gold")]:
            with self.assertRaises(ValueError):
                rp.parse(bad, rp.U_COLUMNS)
        with self.assertRaises(ValueError):
            rp.parse(GOLD.replace(b"unknown", b"??"), rp.GOLD_COLUMNS)
        with self.assertRaises(ValueError):
            rp.build_lock(U, "1234")

    def test_seal_ids_and_unobserved_truth(self):
        extra = GOLD + b"I21,match\n"
        short = GOLD.split(b"I20,")[0]
        for g, full in ((extra, False), (short, True)):
            with self.assertRaises(ValueError):
                list(rp.compare(rp.build_lock(U, rp.sha256(g), full), g))
        full_lock = rp.build_lock(U, rp.sha256(extra), True)
        self.assertEqual(len(list(rp.compare(full_lock, extra))), 12)
        with self.assertRaises(ValueError):
            list(rp.compare(full_lock, GOLD))
        zeros = GOLD.replace(b"conflict", b"match")
        for row in rp.compare(rp.build_lock(U, rp.sha256(zeros)), zeros):
            for col in ("delta_pp", "low_pp", "high_pp", "recall_method", "recall_R8"):
                self.assertEqual(row[col], "")
        all_pos = GOLD.replace(b"match", b"conflict").replace(b"unknown", b"conflict")
        for row in rp.compare(rp.build_lock(U, rp.sha256(all_pos)), all_pos):
            self.assertIn("no_confirmed_match", row["notes"])
            self.assertEqual(float(row["delta_pp"]), 0)

    def test_hybrid_is_optional(self):
        omitted = b"\n".join([U.splitlines()[0]] +
                             [line.rsplit(b",", 1)[0] + b",----" for line in U.splitlines()[1:]])
        rows = list(rp.compare(rp.build_lock(omitted, rp.sha256(GOLD)), GOLD))
        self.assertEqual(len(rows), 8)
        self.assertEqual(set(r["method"] for r in rows), {"P", "S"})

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as temp:
            def call(*args, ok=True):
                result = subprocess.run([sys.executable, "-B", str(HERE / "rank_pilot.py"), *args],
                                        cwd=temp, capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
            u, gold = HERE / "toy_u.csv", HERE / "toy_gold.csv"
            call("seal", gold, "digest")
            call("freeze", u, "digest", "lock")
            call("score", u, "lock", gold, "results.csv")
            with (Path(temp) / "results.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 12)
            self.assertEqual([float(r["net_hits"]) for r in rows[:3]], [-0.5, 0, 1])
            self.assertEqual(rows[2]["low_pp"], "0.00000000")
            call("score", u, "lock", gold, "results.csv", ok=False)
            (Path(temp) / "tampered").write_bytes(U.replace(b"I01", b"Z01"))
            call("score", "tampered", "lock", gold, "other.csv", ok=False)
            (Path(temp) / "lock").write_bytes((Path(temp) / "lock").read_bytes() + b" ")
            call("score", u, "lock", gold, "other.csv", ok=False)


if __name__ == "__main__":
    unittest.main()
