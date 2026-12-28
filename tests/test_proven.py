import json
import random
import unittest
from datetime import date
from unittest import mock

from pricetopay import goals, watch
from pricetopay.proven import nine_tests
from pricetopay.sec import Fact
from tests.test_watch import Case, yes

SCALE = {"margin_by_points": [[0, .6], [50, .4], [90, .1], [100, 0]], "move_on": "year",
         "move_up": {"points": 90, "reports_in_a_row": 1}, "move_down": {"points": 75, "reports_in_a_row": 1},
         "goals": [{"id": f"t{i}", "say": f"Test {i}", "kind": "number", "metric": f"proven_test_{i}", "over": "year", "op": ">=", "value": 1,
                    "points": 10} for i in range(1, 10)]
         + [{"id": "all2", "say": "All nine, two yearly reports in a row", "kind": "number", "metric": "proven_tests_met", "over": "year",
             "op": ">=", "value": 9, "times": 2, "points": 5}]}


class Proven(Case):
    def company(self, **kw):
        w = self.world(at="2027-05-20", growth=.02, **kw)
        self.add(w, SCALE, period_end="2027-03-31", status="becoming", margin={"rule": "scale"}, base_points=0)
        return w

    def truth(self, w, last, n=6):
        out = []
        for y in range(last - n + 1, last + 1):
            s = {k: sum(v[k] for d, v in w.q.items() if d.year == y) * 1e6 for k in ("sales", "op", "pre", "tax", "cfo", "capex", "sbc", "da")}
            out.append(dict(sales=s["sales"], operating_income=s["op"], pretax_income=s["pre"], tax=s["tax"], interest=0, operating_cash=s["cfo"],
                            equipment=s["capex"], software=0, share_pay=s["sbc"], depreciation=s["da"], deals=0, equity=w.equity,
                            long_debt=w.debt, short_debt=0, cash=w.cash, short_investments=0, long_investments=0))
        return out

    def test_counts_the_same_as_by_hand(self):
        w = self.company()
        b = watch.book(w.store, w.store.company("EXMP"), years=True)
        years = goals.business_years(b)
        self.assertEqual([y["end"][:4] for y in years], ["2021", "2022", "2023", "2024", "2025", "2026"])
        mine, hand = nine_tests(years), nine_tests(self.truth(w, 2026))
        self.assertEqual(mine["met"], hand["met"])
        for a, h in zip(mine["tests"], hand["tests"]):
            self.assertAlmostEqual(a[2], h[2], 5, a[0])
        self.assertEqual(goals.value_of(b, "proven_tests_met", "year"), hand["met"])
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 10 * hand["met"] + (5 if hand["met"] == 9 else 0))

    def renamed(self, w, *ends, value=None):
        """The company reports its money on hand under another name in these reports, with last year's figure beside it."""
        usual, other = "us-gaap:CashAndCashEquivalentsAtCarryingValue", "us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"
        for end in ends:
            def change(facts, end=date.fromisoformat(end)):
                v = value or next(f.value for f in facts if f.tag == usual)
                return [f for f in facts if f.tag != usual] + [Fact(other, None, end.replace(year=end.year - k).isoformat(), v, "USD") for k in (0, 1, 2)]
            w.over[w.filing(end).accession] = change

    def test_money_on_hand_under_another_name(self):
        w = self.world(at="2027-05-20", growth=.02)
        self.renamed(w, "2024-12-31", "2026-12-31", value=9e9)
        self.add(w, SCALE, period_end="2027-03-31", status="becoming", margin={"rule": "scale"}, base_points=0)
        years = {y["end"][:4]: y["cash"] for y in goals.business_years(watch.book(w.store, w.store.company("EXMP"), years=True))}
        self.assertEqual(years, {"2021": w.cash, "2022": w.cash, "2023": w.cash, "2024": 9e9, "2025": w.cash, "2026": 9e9})   # the usual name first, from any report

    def test_a_young_companys_first_report_brings_the_year_before_along(self):
        """Its first yearly report shows two years. The older one counts, and only when its balance sheet is there too."""
        for whole in (True, False):
            w = self.world(at="2027-05-20", growth=.02)
            every = w.filings
            w.filings = lambda every=every: [f for f in every() if f.period_end >= "2022-12-31"]
            first = w.filing("2022-12-31").accession

            def older(facts, whole=whole):
                return facts + [Fact("us-gaap:" + t, None, "2021-12-31", v, "USD") for t, v in (
                    ("CashAndCashEquivalentsAtCarryingValue", 5e8), ("StockholdersEquity", 3e9)) if whole or t.startswith("Cash")]
            w.over[first] = older
            self.add(w, SCALE, period_end="2027-03-31", status="becoming", margin={"rule": "scale"}, base_points=0)
            years = goals.business_years(watch.book(w.store, w.store.company("EXMP"), years=True))
            self.assertEqual([y["end"][:4] for y in years], (["2021"] if whole else []) + ["2022", "2023", "2024", "2025", "2026"])
            if whole:
                self.assertEqual((years[0]["cash"], years[0]["equity"]), (5e8, 3e9))

    def test_a_misspelt_figure_name_is_refused(self):
        w = self.world(at="2026-11-20")
        with self.assertRaisesRegex(watch.Refused, "don't know the field `capex`"):
            self.add(w, tags={"capex": ["us-gaap:PaymentsToAcquireProductiveAssets"]})

    def test_a_price_on_money_under_another_name_waits_for_a_reader(self):
        w = self.world(at="2026-11-20")
        self.add(w)
        self.renamed(w, "2026-12-31")
        w.go("2027-02-25")
        self.look(w)
        held = w.store.held("EXMP")
        self.assertIsNotNone(held)
        self.assertIn("cash stands under another name than before", held["note"])

    def test_only_yearly_reports_move_it_and_an_early_reading_is_only_shown(self):
        w = self.company()
        self.assertEqual(w.store.company("EXMP")["status"], "becoming")
        for m, d in ((6, 30), (9, 30), (12, 31)):
            w.q[date(2027, m, d)]["cfo"] = 1.0
        w.go("2027-08-20")
        self.look(w, SCALE)
        self.assertEqual(w.store.company("EXMP")["status"], "becoming")
        w.go("2027-11-20")
        self.look(w, SCALE)
        self.assertRegex(w.store.mark("early:EXMP"), r"^\d of 9 proven tests, early, to 2027-09-30")
        self.assertEqual(w.store.company("EXMP")["status"], "becoming")

    def test_moves_up_on_a_yearly_report(self):
        w = self.company()
        w.go("2028-02-25")
        self.look(w, SCALE)
        for _ in range(3):
            self.read(w, yes(), SCALE)
        self.assertEqual(w.store.company("EXMP")["status"], "great")

    def test_missing_figure_is_neither_failed_nor_a_way_down(self):
        w = self.company()
        before = goals.points(w.store, w.store.company("EXMP"))
        acc = w.filing("2027-12-31").accession
        w.over[acc] = lambda fs: [f for f in fs if not f.tag.endswith("StockholdersEquity")]
        w.go("2028-02-25")
        self.look(w, SCALE)
        c = w.store.company("EXMP")
        self.assertEqual(goals.points(w.store, c), before)
        self.assertIn("can't be checked in this report", "\n".join(self.texts(w)))
        self.assertEqual(w.store.one("SELECT count(*) n FROM goal WHERE accession=? AND value IS NULL AND ok IS NULL", acc)["n"], 10)

    def test_too_few_years(self):
        self.assertIsNone(nine_tests([{"sales": 1}] * 3))


if __name__ == "__main__":
    unittest.main()
