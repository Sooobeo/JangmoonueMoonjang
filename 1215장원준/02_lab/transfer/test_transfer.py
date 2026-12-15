"""실제 파일의 대조와 임시 복사본의 오류 감지 시험을 분리한다."""
import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path

if __package__:
    from .check_transfer import BASE, audit, firm_key, from_roster, recompute
else:
    from check_transfer import BASE, audit, firm_key, from_roster, recompute


class TransferChecks(unittest.TestCase):
    def test_observed_tables(self):
        result = audit()
        self.assertEqual(result, json.loads((BASE / "result.json").read_text(encoding="utf-8")))
        self.assertEqual(result["sign_pairs"], {"++": 77, "+-": 11, "-+": 3, "--": 41})
        for key in ("financial_rule", "leaked_roster"):
            block = result[key]
            self.assertEqual([block[c] for c in ("tp", "tn", "fp", "fn")], [77, 55, 0, 0])
        self.assertEqual(result["always_selected"]["matches"], 77)
        self.assertEqual(result["selected_missing_from_roster"], [])
        self.assertEqual(result["roster_extra"], [])

    def test_key_normalization(self):
        self.assertEqual(firm_key(" 고 영 "), "a80309c292b66961")
        self.assertEqual(firm_key("ＧＳＴ"), firm_key("gst"))
        with self.assertRaises(ValueError):
            firm_key("   ")

    def test_boundaries_on_synthetic_numbers(self):
        for op, net, month, expected in [(1, 1, 12, 1), (1, 1, 3, 0), (0, 1, 12, 0),
                                         (1, 0, 12, 0), (-1, 1, 12, 0), (1, -1, 12, 0)]:
            data = {0: dict(operating_mkrw=op, net_parent_mkrw=net, month=month)}
            self.assertEqual(recompute(data)[0], expected)

    def test_unknown_roster_member_is_rejected(self):
        with self.assertRaises(ValueError):
            from_roster({1}, {1, 2})

    def altered(self, filename, change):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for src in BASE.glob("*.csv"):
                shutil.copyfile(src, root / src.name)
            dest = root / filename
            with dest.open(encoding="utf-8", newline="") as f:
                data = list(csv.reader(f))
            change(data)
            with dest.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows(data)
            return audit(root)

    def test_change_one_profit_only(self):
        def change(table):
            table[1][2] = str(-int(table[1][2]))
        out = self.altered("stage2_inputs.csv", change)
        self.assertEqual(out["financial_rule"]["matches"], 131)
        self.assertEqual(out["leaked_roster"]["matches"], 132)

    def test_swap_one_roster_member_only(self):
        def change(table):
            # 실제 2차 후보 중 순번 4의 ID로 순번 1을 대체하는 인위적 시험.
            table[1][1] = "f1c1c97370c7a282"
        out = self.altered("stage3_roster.csv", change)
        self.assertEqual(out["financial_rule"]["matches"], 132)
        self.assertEqual(out["leaked_roster"]["matches"], 130)
        self.assertEqual(out["leaked_roster"]["fp"], 1)
        self.assertEqual(out["leaked_roster"]["fn"], 1)

    def test_label_is_scoring_only(self):
        def change(table):
            table[1][2] = "0"
        out = self.altered("stage2_labels.csv", change)
        self.assertEqual(out["financial_rule"]["matches"], 131)
        self.assertEqual(out["leaked_roster"]["matches"], 131)
        self.assertEqual(out["methods_disagree"], 0)

    def test_missing_or_duplicate_row_is_rejected(self):
        with self.assertRaises(ValueError):
            self.altered("stage3_roster.csv", lambda table: table.pop())
        def change(table):
            table[1][1] = table[2][1]
        with self.assertRaises(ValueError):
            self.altered("stage3_roster.csv", change)


if __name__ == "__main__":
    unittest.main()
