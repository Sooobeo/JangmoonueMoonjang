"""python -B -X utf8 -m unittest -v test_verify_per"""
from fractions import Fraction as Q
import unittest
import verify_per as v


class TestPer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.screens = v.load("screening.csv")
        cls.data = v.load("inputs.csv")
        cls.means = v.load("means.csv")
        rows, cls.text = v.run()
        cls.rows = {r["회사"]: r for r in rows}

    def test_screening_table(self):
        self.assertEqual([r["reported_per"] for r in self.screens],
                         ["15.25", "30.46", "24.07", "13.70", "44.01", "30.46"])
        self.assertEqual([r["stage"] for r in self.screens],
                         ["선정", "선정", "미선정", "선정", "선정", "미선정"])
        self.assertTrue(all(r["gate4"] == "O" for r in self.screens))

    def test_both_tables_and_means(self):
        expected = {v.FY: (["15.25", "30.46", "13.70", "44.01"], "25.85"),
                    v.LTM: (["24.51", "71.96", "16.66", "51.04"], "41.04")}
        for m in self.means:
            basis = m["basis"]
            rs = [r for r in self.data if r["basis"] == basis]
            self.assertEqual([r["reported_per"] for r in rs], expected[basis][0])
            self.assertEqual(m["reported_mean"], expected[basis][1])
            exact = [v.numbers(r)[1] for r in rs]
            self.assertEqual([v.display(p) for p in exact], expected[basis][0])
            self.assertEqual(v.display(sum(exact) / 4), expected[basis][1])
            for r in rs:
                self.assertEqual(v.display(v.numbers(r)[0], 0), r["eps_krw"])

    def test_unobservable_stays_unknown(self):
        unknown = {n for n, r in self.rows.items() if r["검산"].startswith("보류")}
        self.assertEqual(unknown, {"코윈테크", "씨아이에스"})
        for name in unknown:
            self.assertNotIn("계산_④", self.rows[name])
        self.assertEqual(sum(r["검산"] == "일치" for r in self.rows.values()), 4)

    def test_same_number_wrong_company(self):
        screen = self.screens[5]
        false_links = [r["company"] for r in self.data if r["basis"] == screen["basis"]
                       and r["reported_per"] == screen["reported_per"]]
        self.assertEqual(false_links, ["윤성에프앤씨"])
        self.assertIsNone(v.lookup(screen, self.data))
        self.assertIn("타사 오연결 1건", self.text)

    def test_duplicate_or_missing_key(self):
        self.assertIsNone(v.lookup(self.screens[0], self.data + [self.data[0]]))
        self.assertIsNone(v.lookup(self.screens[0], self.data[1:]))
        self.assertEqual(v.lookup(self.screens[0], list(reversed(self.data))), self.data[0])

    def test_wrong_period(self):
        flips = [n for n, r in self.rows.items() if "계산_④" in r
                 and r["계산_④"] != r["LTM을_오용할때_④"]]
        self.assertEqual(flips, ["윤성에프앤씨", "엔시스"])

    def test_eps_loss(self):
        r = self.rows["엔시스"]
        self.assertEqual(v.numbers(self.data[3])[1], Q(9377 * 10556344, 2249342000))
        self.assertEqual((r["계산_PER_2자리"], r["정수_EPS로_계산한_PER"]), ("44.01", "44.02"))
        self.assertEqual(v.eps_only(9377, 213, "44.01"), ("O", True))
        self.assertEqual(v.eps_only(9377, 213, "54.01"), ("O", False))
        self.assertIn("불일치 경고 1건", self.text)

    def test_rounding_tie_and_threshold(self):
        self.assertEqual(v.display(Q(10956, 800)), "13.70")
        self.assertEqual(v.gate(Q("49.999")), "O")
        self.assertEqual(v.gate(Q(50)), "X")
        self.assertEqual(v.reported_only("49.99"), "O")
        self.assertEqual(v.reported_only("50.00"), "보류")
        self.assertEqual(v.reported_only("50.01"), "X")

    def test_interval_endpoints(self):
        # 가상 주가 4,975원과 EPS 100원. 가능한 최댓값이 정확히 50배다.
        self.assertEqual(v.eps_only(4975, 100, "50.00"), ("보류", True))
        self.assertEqual(v.eps_only(4974, 100, "49.99")[0], "O")
        self.assertEqual(v.eps_only(5025, 100, "50.00")[0], "X")
        self.assertEqual(v.eps_only(9377, 0, "44.01"), ("보류", None))

    def test_fail_closed_on_mistranscription(self):
        for field, value in (("reported_per", "15.24"), ("eps_krw", "2765"),
                             ("net_income_thousand_krw", "71148702000"), ("shares", "0")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                bad = [dict(self.data[0], **{field: value})] + self.data[1:]
                v.checked_sources(bad, self.means)
        with self.assertRaises(ValueError):
            v.checked_sources(self.data, [dict(self.means[0], reported_mean="25.84"), self.means[1]])


if __name__ == "__main__":
    unittest.main()
