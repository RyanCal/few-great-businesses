import unittest

from pricetopay.worth import heavy_value, present_value, price, round_to

CASES = {"low": {"g1": .03, "g2": .03, "forever": .025, "lost": .25}, "middle": {"g1": .07, "g2": .05, "forever": .03},
         "high": {"g1": .09, "g2": .07, "forever": .035}}


class Worth(unittest.TestCase):
    def test_flat_flow_is_worth_flow_over_rate(self):
        self.assertAlmostEqual(present_value(10, {"g1": 0, "g2": 0, "forever": 0}, .10), 100, 6)

    def test_growth_forever_matches_the_textbook(self):
        self.assertAlmostEqual(present_value(10, {"g1": .03, "g2": .03, "forever": .03}, .09), 10 * 1.03 / .06, 6)

    def test_lost_share_is_gone_after_three_years(self):
        a = present_value(10, {"g1": 0, "g2": 0, "forever": 0, "lost": .5}, .10)
        self.assertTrue(50 < a < 62)

    def test_return_at_the_cash_route_is_the_rate_asked_for(self):
        p = price({"start": 32.5, "net": -40.7}, CASES, rate=.09, floor=.05, step=.01)
        self.assertAlmostEqual(p.returns["middle"], .09, 4)

    def test_lower_route_wins(self):
        p = price({"start": 10, "net": 0}, CASES, rate=.09, floor=.03, multiple=12, step=1)
        self.assertEqual((p.set_by, p.buy), ("market route", 120))

    def test_low_case_caps_the_price(self):
        bad = {**CASES, "low": {"g1": 0, "g2": 0, "forever": 0, "lost": .6}}
        p = price({"start": 10, "net": 0}, bad, rate=.09, floor=.05, step=1)
        self.assertEqual(p.set_by, "low case")
        self.assertGreaterEqual(p.returns["low"], .0495)

    def test_a_very_low_yield_never_turns_the_limit_negative(self):
        p = price({"start": 10, "net": 0}, CASES, rate=.09, floor=.006, step=1)
        self.assertEqual(p.set_by, "cash route")

    def test_nothing_left_gives_no_price(self):
        self.assertIsNone(price({"start": 1, "net": -500}, CASES, rate=.09, floor=.05).buy)

    def test_margin(self):
        a = price({"start": 10, "net": 0}, CASES, rate=.09, floor=.01, step=.01)
        b = price({"start": 10, "net": 0}, CASES, rate=.09, floor=.01, step=.01, margin=.4)
        self.assertAlmostEqual(b.raw, a.raw * .6, 6)

    def test_heavy_without_growth_is_the_plain_sum(self):
        case = {"g1": 0, "g2": 0, "forever": 0, "earns": .2, "short": 1, "life": 5, "long": 25, "return_after": .1,
                "growth_spending": [0] * 10}
        x = dict(operating=20, upkeep=0, upkeep_short=0, growth=0, net=0, shares=1)
        self.assertAlmostEqual(heavy_value(x, case, .10), 200, 6)

    def test_rounding(self):
        self.assertEqual([round_to(v, s) for v, s in ((341.2, 5), (43.7, 1), (0.126, .01))], [340, 44, .13])
