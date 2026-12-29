"""The funnel, against an invented SEC that answers at the real addresses in the real forms."""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from pricetopay import checks, cli, config, demo, funnel, market, quotes, reader, research, screen, watch
from pricetopay.invented_sec import SEC, Firm, Prices
from pricetopay.net import Gone, Net, Offline
from pricetopay.store import Store

TODAY = "2026-12-01"


def world(*tickers, at=TODAY, extra=()):
    L = [f for f in demo.firms() if not tickers or f.ticker in tickers]
    return demo.Play(at=at, market_of=L + list(extra))


def begin(w):
    funnel.start(w.store, w.cfg, w.market, w.sec, lambda x: None)
    return w


def at(w, ticker):
    r = w.store.one("SELECT * FROM place WHERE ticker=?", ticker)
    return r["place"] if r else None


def why(w, ticker):
    return w.store.one("SELECT reason FROM place WHERE ticker=?", ticker)["reason"]


def figures(years=11, last=2025, ttm=None, latest=None, **over):
    """A plain good company, in dollars; what is given replaces every year's figure (a number, or a function of the year's place)."""
    y = {}
    for i in range(years):
        s = 1000e6 * 1.08 ** i
        a = {"sales": s, "operating_income": .2 * s, "pretax_income": .2 * s, "tax": .042 * s, "interest": 0, "net_profit": .158 * s, "operating_cash": .2 * s,
             "equipment": .04 * s, "share_pay": .01 * s, "depreciation": .03 * s, "equity": 500e6 + 60e6 * i, "long_debt": 100e6, "cash": 100e6, "shares": 100e6}
        for k, v in over.items():
            a[k] = v(i, s) if callable(v) else v
        y[f"{last - years + 1 + i}-12-31"] = {k: v for k, v in a.items() if v is not None}
    return {"name": "X", "currency": "USD", "years": y, "ttm": ttm or {}, "ttm_end": None, "latest": latest or {"long_debt": ("2026-09-30", 100e6), "cash": ("2026-09-30", 100e6)}}


class Screen(unittest.TestCase):
    def ask(self, y, door=0):
        return screen.ask(screen.DOORS[door], y, TODAY)

    def test_a_good_company_passes_both_doors(self):
        self.assertEqual([self.ask(figures(), d)["result"] for d in (0, 1)], ["passed", "passed"])

    def test_every_test_can_fail_by_itself(self):
        cases = {"bad-years": {"operating_cash": lambda i, s: 0 if i in (3, 4) else .2 * s}, "return-middle": {"equity": lambda i, s: 1.4 * s},
                 "return-worst": {"operating_income": lambda i, s: .02 * s if i in (3, 4, 5) else .2 * s}, "debt": {},
                 "margin": {"operating_income": lambda i, s: .07 * s, "equity": 100e6}, "margin-held": {"operating_income": lambda i, s: .15 * s if i == 10 else .2 * s},
                 "new-money": {"deals": lambda i, s: .5 * s}, "sales-growth": {}, "fcf-growth": {"equipment": lambda i, s: (.02 + .009 * i) * s}}
        for name, over in cases.items():
            y = figures(**over)
            if name == "debt":
                y["latest"]["long_debt"] = ("2026-09-30", 5000e6)
            if name == "sales-growth":
                for i, a in enumerate(y["years"].values()):
                    a["sales"] = 1000e6 * 1.03 ** i
            missed = [t["id"] for t in self.ask(y)["tests"] if not t["held"]]
            self.assertIn(name, missed, name)
            self.assertNotEqual(self.ask(y)["result"], "passed", name)

    def test_one_test_short_is_near_and_two_are_not(self):
        y = figures(deals=lambda i, s: .5 * s)
        self.assertEqual(self.ask(y)["result"], "missed by one")
        y["latest"]["long_debt"] = ("2026-09-30", 5000e6)
        self.assertEqual(self.ask(y)["result"], "failed")
        self.assertIn("return on new money", self.ask(y)["reason"])

    def test_too_much_debt_closes_the_second_door_however_much_else_holds(self):
        y = figures(long_debt=5000e6, equity=lambda i, s: -4000e6)
        a = self.ask(y, 1)
        self.assertEqual(a["held"], 8)
        self.assertEqual(a["result"], "missed by one")
        self.assertIn("net debt", a["reason"])

    def test_what_cannot_be_told_is_not_a_failure(self):
        old, short, none, gap = figures(last=2023, latest={"cash": ("2023-12-31", 100e6)}), figures(years=3), {**figures(), "years": {}}, figures()
        for e in list(gap["years"])[3:6]:
            del gap["years"][e]
        silent = figures(operating_income=None, pretax_income=None)
        for y, words in ((old, "last yearly report"), (figures(last=2023), "a name this program doesn't know"), (short, "has reported 3 full years"), (none, "no yearly sales"), (gap, "a year is missing"), (silent, "neither an operating profit")):
            a = self.ask(y)
            self.assertEqual((a["result"], words in a["reason"]), ("can't be checked", True), a["reason"])

    def test_missing_depreciation_is_not_counted_against_it(self):
        y = figures(depreciation=lambda i, s: None if i == 4 else .03 * s, equipment=lambda i, s: .14 * s)
        a = self.ask(y)
        self.assertEqual([t["id"] for t in a["tests"] if not t["held"]], ["new-money"])
        self.assertEqual(a["result"], "can't be checked")

    def test_small_companies_stay_outside_the_second_door_only(self):
        y = figures()
        for a in y["years"].values():
            for k in a:
                if k != "shares":
                    a[k] /= 100
        y["latest"] = {}
        self.assertEqual([self.ask(y, d)["result"] for d in (0, 1)], ["passed", "can't be checked"])

    def test_doors_of_your_own_are_checked(self):
        d = Path(tempfile.mkdtemp())
        self.assertIs(screen.doors(d), screen.DOORS)
        (d / "screen.json").write_text(json.dumps([{**screen.DOORS[0], "need": 8}]))
        self.assertEqual(screen.doors(d)[0]["need"], 8)
        for bad in ([], [{"id": "x"}], [{**screen.DOORS[0], "need": 12}], [{**screen.DOORS[0], "tests": [{"id": "luck", "say": "x", "op": ">=", "value": 1}]}], [{**screen.DOORS[0], "must": ["luck"]}]):
            (d / "screen.json").write_text(json.dumps(bad))
            with self.assertRaises(checks.Mistake):
                screen.doors(d)


class Figures(unittest.TestCase):
    def fact(self, start, end, val, form="10-K", filed="2026-02-20", accn="1"):
        return {**({"start": start} if start else {}), "end": end, "val": val, "form": form, "filed": filed, "accn": accn}

    def file(self, **tags):
        return {"entityName": "X", "facts": {"us-gaap": {t: {"units": {"shares" if "Shares" in t else "USD": L}} for t, L in tags.items()}}}

    def test_twelve_months_a_correction_and_the_largest_sales_name(self):
        y = market.yearly(self.file(
            Revenues=[self.fact("2025-01-01", "2025-12-31", 90)],
            RevenueFromContractWithCustomerExcludingAssessedTax=[
                self.fact("2025-01-01", "2025-12-31", 100), self.fact("2025-01-01", "2025-12-31", 104, "10-K/A", "2026-04-01"),
                self.fact("2025-01-01", "2025-09-30", 70, "10-Q", "2025-11-01"), self.fact("2026-01-01", "2026-09-30", 80, "10-Q", "2026-11-01"),
                self.fact("2025-01-01", "2025-09-30", 71, "10-Q", "2026-11-01")],
            NetCashProvidedByUsedInOperatingActivities=[self.fact("2025-01-01", "2025-12-31", 20)]))
        self.assertEqual(y["years"]["2025-12-31"]["sales"], 104)
        self.assertEqual((y["ttm"]["sales"], y["ttm_end"]), (104 + 80 - 71, "2026-09-30"))

    def test_money_set_aside_counts_only_without_another_name(self):
        flows = dict(Revenues=[self.fact("2025-01-01", "2025-12-31", 100)], NetCashProvidedByUsedInOperatingActivities=[self.fact("2025-01-01", "2025-12-31", 20)])
        rest = [self.fact(None, "2025-12-31", 9)]
        a = market.yearly(self.file(**flows, CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents=rest))
        b = market.yearly(self.file(**flows, CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents=rest, CashAndCashEquivalentsAtCarryingValue=[self.fact(None, "2025-12-31", 7)]))
        self.assertEqual([x["years"]["2025-12-31"]["cash"] for x in (a, b)], [9, 7])
        self.assertEqual([x["latest"]["cash"][1] for x in (a, b)], [9, 7])

    def test_a_list_of_filings(self):
        text = "Description\n\nCIK|Company Name|Form Type|Date Filed|File Name\n-----\n20|K \"TRON|10-K|20260220|edgar/data/20/0000000020-26-000007.txt\n21|X|8-K|20260220|edgar/data/21/a.txt\n"
        self.assertEqual(market.filers(text), [(20, "0000000020-26-000007", "10-K", "2026-02-20")])


class Whole(unittest.TestCase):
    def test_every_company_gets_a_place_and_a_reason(self):
        w = begin(world())
        n = funnel.counts(w.store)
        self.assertEqual(sum(n.values()), 30)
        self.assertEqual((n["judge"], n["unknown"], n["near"], n["failed"]), (6, 5, 6, 13))
        self.assertFalse(w.store.all("SELECT 1 FROM place WHERE reason='' OR reason IS NULL"))
        self.assertEqual(w.store.one("SELECT count(*) n FROM move")["n"], 30)

    def test_from_the_list_of_the_sec_to_a_price(self):
        w = begin(world("QFEN", "MDYK", "TSLY", "FENB"))
        w.read()
        self.assertEqual({t: at(w, t) for t in ("QFEN", "MDYK", "TSLY", "FENB")}, {"QFEN": "list", "MDYK": "no", "TSLY": "no", "FENB": "other"})
        c, b = w.store.company("QFEN"), w.store.buy("QFEN")
        self.assertEqual((c["status"], b["state"], json.loads(b["body"])["margin"]), ("great", "confirmed", 0))
        self.assertGreater(b["new"], 20)
        self.assertIn("moat", why(w, "MDYK"))
        self.assertIn("shareholders are suing", why(w, "TSLY"))
        self.assertIn("a bank", why(w, "FENB"))
        self.assertEqual({r["state"] for r in w.store.all("SELECT state FROM job")}, {"done"})
        m = [x for x in w.messages() if "new on the list" in x]
        self.assertEqual(len(m), 1)
        self.assertIn(f"${b['new']:.0f}", m[0])

    def test_the_company_file_it_writes_is_one_you_could_have_written(self):
        w = begin(world("QFEN"))
        w.read()
        c = w.store.company("QFEN")
        f = {k: v for k, v in c.items() if k not in ("splits", "taken_in")}
        checks.company_file(f, w.scale)
        self.assertEqual(cli.cmd_check(w.cfg, w.store, None), 0)

    def test_nobody_is_told_the_price_of_the_share(self):
        w, asked = begin(world("QFEN")), []
        ask = w._answer

        def listen(readers, q):
            asked.append(q)
            return ask(readers, q)
        w._answer = listen
        w.read()
        self.assertEqual(len(asked), 3)
        close = w.prices.closes(["QFEN"], 12, w.at)["QFEN"]
        m = json.loads(w.store.one("SELECT body FROM job WHERE kind='price'")["body"])["sums"]["multiple"]
        self.assertGreater(m, 10)
        for q in asked:
            self.assertNotIn(f"{list(close.values())[-1]:.2f}", q)
            self.assertNotIn('"multiple"', q)

    def test_without_a_reader_everything_waits(self):
        w = begin(world("QFEN", "BRIN"))
        w.left = 0
        for _ in range(40):
            w.read()
            w.at += timedelta(hours=9)
        self.assertEqual((at(w, "QFEN"), at(w, "BRIN")), ("judge", "judge"))
        w.left = 99
        w.at += timedelta(hours=9)
        w.read()
        self.assertEqual((at(w, "QFEN"), at(w, "BRIN")), ("list", "list"))

    def test_only_so_many_first_readings_a_day_and_what_has_begun_comes_first(self):
        w = begin(world("QFEN", "MDYK", "TSLY", "WICK"))
        w.cfg["market"]["a_day"] = 1
        w.read()
        self.assertEqual(funnel.counts(w.store)["judge"], 3)
        w.at += timedelta(hours=25)
        w.read()
        self.assertEqual(funnel.counts(w.store)["judge"], 2)
        v = begin(world("QFEN", "WICK"))
        v.left = 1
        v.read()
        v.at += timedelta(hours=4)
        self.assertEqual(funnel.next_job(v.store, v.cfg)["kind"], "challenge")

    def test_the_file_of_a_company_you_added_yourself_is_left_alone(self):
        w = world("QFEN")
        begin(w)
        w.read()
        mine = {k: v for k, v in w.store.company("QFEN").items() if k not in ("splits", "taken_in")}
        mine.update(margin={"rule": "fixed", "value": .3}, notes="mine", base_points=10)
        v = world("QFEN")
        from pricetopay import watch
        watch.add_company(v.store, v.cfg, v.sec, mine, v.scale)
        before = v.store.company("QFEN")
        begin(v)
        self.assertEqual(at(v, "QFEN"), "list")
        self.assertEqual(v.store.company("QFEN"), before)
        self.assertFalse(v.store.all("SELECT 1 FROM job"))


class Loop(unittest.TestCase):
    def test_who_left_stays_left_until_the_next_yearly_report(self):
        w = begin(world("QFEN", "BRIN"))
        w.read()
        w.go("2027-02-24")
        w.run()
        w.go("2028-02-24")
        w.run()
        self.assertEqual(at(w, "BRIN"), "left")
        said = why(w, "BRIN")
        funnel.screen_one(w.store, w.cfg, w.market, funnel.screen.DOORS, 9900000002)      # the same figures once more
        self.assertEqual((at(w, "BRIN"), why(w, "BRIN")), ("left", said))

    def test_the_market_never_stands_without_a_day_to_go_on_from(self):
        w = begin(world("QFEN"))
        w.market.db.execute("DELETE FROM mark WHERE name='last day'")
        w.go("2027-02-24")
        w.market.new_days(w.sec)
        self.assertIsNotNone(w.market.mark("last day"))

    def test_a_year_of_reports_brings_one_in_and_sends_others_back(self):
        w = begin(world())
        w.left = 9
        w.read()
        self.assertEqual((at(w, "OSTR"), at(w, "BRIN"), at(w, "WICK")), ("near", "judge", "list"))
        w.left = 0
        w.go("2027-02-24")
        w.run()
        self.assertEqual((at(w, "OSTR"), at(w, "BRIN"), at(w, "WICK")), ("judge", "failed", "list"))
        self.assertIn("waiting to be read", why(w, "BRIN"))
        self.assertFalse(w.store.all("SELECT 1 FROM job WHERE ticker='BRIN' AND state!='done'"))
        w.left = 99
        w.at += timedelta(days=1)
        w.run()
        self.assertEqual(at(w, "OSTR"), "list")
        w.go("2028-02-24")
        w.run()
        self.assertEqual(at(w, "WICK"), "left")
        self.assertEqual(w.store.company("WICK")["status"], "out")
        self.assertIsNone(w.store.buy("WICK")["new"])
        self.assertTrue(any("leaves the list" in m for m in w.messages()))

    def test_only_who_has_filed_is_fetched_again(self):
        w = begin(world())
        w.go("2026-12-15")
        w.sec.asked.clear()
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertFalse([u for u in w.sec.asked if "companyfacts" in u])
        w.go("2027-02-24")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(len([u for u in w.sec.asked if "companyfacts" in u]), 30)
        w.sec.asked.clear()
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual([f.forms for f in w.firms if any(str(f.cik) in u for u in w.sec.asked if "companyfacts" in u)], [])      # what is waited for is asked again after some hours
        w.at += timedelta(hours=3)
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual([f.forms for f in w.firms if any(str(f.cik) in u for u in w.sec.asked if "companyfacts" in u)], ["none", "none"])

    def test_a_report_that_the_figures_do_not_hold_yet_is_waited_for(self):
        w = begin(world("QFEN", "OSTR"))
        w.go("2027-02-24")
        real, behind = w.sec.companyfacts, [True]

        def old(firm):
            j = real(firm)
            if behind[0]:
                for t in j["facts"]["us-gaap"].values():
                    for u in t["units"]:
                        t["units"][u] = [f for f in t["units"][u] if f["filed"] < "2027"]
            return j
        w.sec.companyfacts = old
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "OSTR"), len(w.market.waiting()), len(w.market.all("SELECT DISTINCT cik FROM todo"))), ("near", 0, 2))      # not asked again at once
        w.go("2027-03-08")                      # and nine days late is late, not lost
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        behind[0] = False
        w.go("2027-03-10")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "OSTR"), len(w.market.waiting())), ("judge", 0))

    def test_weeks_without_a_network_are_caught_up(self):
        w = begin(world("QFEN", "OSTR"))
        w.sec.closed = True
        for day in ("2027-01-10", "2027-02-24", "2027-04-02"):
            w.go(day)
            with self.assertRaises(Offline):
                funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        w.sec.closed = False
        w.go("2027-06-01")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(at(w, "OSTR"), "judge")
        self.assertEqual(w.market.figures(w.firms[0].cik)[0]["ttm_end"], "2027-03-31")

    def test_a_new_company_comes_in_and_a_missing_one_goes_after_two_weeks(self):
        w = begin(world("QFEN", "MDYK"))
        w.read()
        new = next(f for f in demo.firms() if f.ticker == "TSLY")
        gone = w.firms[0]
        w.sec.firms[new.cik] = new
        del w.sec.firms[gone.cik]
        w.go("2026-12-10")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "TSLY"), at(w, "QFEN")), ("judge", "list"))
        w.go("2026-12-18")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(at(w, "QFEN"), "list")
        w.go("2026-12-26")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")["status"]), ("gone", "out"))

    def test_a_new_yearly_report_while_waiting_starts_the_reading_over(self):
        w = begin(world("QFEN"))
        w.left = 1
        w.read()
        self.assertEqual(at(w, "QFEN"), "challenge")
        w.left = 0
        w.go("2027-02-24")
        w.run()
        self.assertEqual(at(w, "QFEN"), "judge")
        self.assertEqual([r["key"].split(":")[2] for r in w.store.all("SELECT key FROM job WHERE state!='done'")], ["2026-12-31"])

    def test_a_turned_down_company_is_read_again_only_when_its_time_has_come(self):
        w = begin(world("MDYK"))
        w.read()
        w.go("2027-05-10")
        w.left = 0
        w.cfg["market"]["look_again"]["good"] = 2
        w.run()
        self.assertEqual(at(w, "MDYK"), "no")
        w.go("2028-02-24")
        w.run()
        self.assertEqual(at(w, "MDYK"), "judge")

    def test_other_doors_send_everybody_through_again(self):
        w = begin(world())
        (w.cfg["data"] / "screen.json").write_text(json.dumps([{**screen.DOORS[0], "need": 1}]))
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(funnel.counts(w.store)["failed"], 0)

    def test_when_ten_years_of_proof_no_longer_hold_the_margin_follows(self):
        w = begin(world("WICK"))
        w.read()
        self.assertEqual(w.store.company("WICK")["base_points"], research.PROVEN_POINTS)
        w.go("2027-02-24")
        w.run()
        self.assertEqual(w.store.company("WICK")["base_points"], 0)


class Killed(unittest.TestCase):
    """Stop the program at a write, start it again, and compare with a run nobody disturbed. EVERY_WRITE=1 stops at each of them, and takes half an hour."""

    def story(self, stop, where):
        w = world("QFEN", "TSLY", "BRIN", "OSTR", "WICK", "INV14")
        n, at_ = [0], w.at

        def counted(fn):
            def run(*a, **k):
                n[0] += 1
                if stop and n[0] == stop:
                    raise KeyboardInterrupt
                return fn(*a, **k)
            return run
        if where == "watch":
            w.store.run = counted(w.store.run)
        else:
            for name in ("save", "mark", "seen", "refresh", "new_days"):
                setattr(w.market, name, counted(getattr(w.market, name)))

        def go():
            for _ in range(2):
                try:
                    if not w.store.mark("screened"):
                        begin(w)
                    return w.run()
                except KeyboardInterrupt:
                    w.store._depth = 0
                    w.at += timedelta(hours=1)              # whoever died loses its job after a while
        for day in (str(at_.date()), "2027-02-24", "2028-02-24"):
            w.go(day)
            go()
            w.at += timedelta(hours=3)
            go()
        places = [tuple(r) for r in w.store.all("SELECT ticker,place,reason,year_end FROM place ORDER BY ticker")]
        prices = [(r["ticker"], r["new"], r["state"], r["accession"]) for r in w.store.all("SELECT * FROM price WHERE id IN (SELECT max(id) FROM price GROUP BY ticker) ORDER BY ticker")]
        moves = [tuple(r) for r in w.store.all("SELECT ticker,was,now FROM move ORDER BY cik,id")]
        jobs = sorted((r["key"], r["state"]) for r in w.store.all("SELECT * FROM job"))
        said = sorted(r["key"] for r in w.store.all("SELECT key FROM message"))
        return (places, prices, moves, jobs, said), n[0]

    def everywhere(self, where, step):
        good, n = self.story(0, where)
        self.assertGreater(n, 40)
        for k in range(1, n + 1, step):
            self.assertEqual(self.story(k, where)[0], good, f"killed at write {k} of {where}.db")

    def test_killed_while_writing_what_it_decided(self):
        self.everywhere("watch", 1 if os.environ.get("EVERY_WRITE") else 149)

    def test_killed_while_writing_figures(self):
        self.everywhere("market", 1 if os.environ.get("EVERY_WRITE") else 29)


class Review(unittest.TestCase):
    """The twenty faults a fresh reviewer found in the funnel, each with what it did wrong."""

    def judge(self, w, change, kind="You judge one business", times=99):
        """A reader that answers like the usual one, but `change` spoils its answers to one kind of question."""
        ask, left = w._answer, [times]

        def spoilt(readers, q):
            who, a = ask(readers, q)
            if q.startswith(kind) and left[0]:
                left[0] -= 1
                a = json.loads(json.dumps(a))
                change(a)
            return who, a
        w._answer = spoilt

    def test_1_a_split_after_the_newest_report(self):
        w = world("QFEN")
        w.prices.splits = lambda t, since, until: [("QFEN", "2026-11-20", 10.0)] if since < "2026-11-20" <= until else []
        begin(w).read()
        c = w.store.company("QFEN")
        plain = begin(world("QFEN"))
        plain.read()
        self.assertAlmostEqual(c["review"]["start"] * 10, plain.store.company("QFEN")["review"]["start"], 2)
        self.assertAlmostEqual(w.store.buy("QFEN")["raw"] * 10, plain.store.buy("QFEN")["raw"], 0)
        watch.look_at_prices(w.store, w.cfg, w.prices)              # and the watch doesn't count it once more
        self.assertAlmostEqual(w.store.buy("QFEN")["raw"] * 10, plain.store.buy("QFEN")["raw"], 0)

    def test_2_an_honesty_nobody_could_show_is_no_yes(self):
        def no_place(a):
            a["answers"]["honest"] = {"ok": False, "say": "a class action is open", "quote": "words that stand nowhere"}
        w = begin(world("QFEN"))
        self.judge(w, no_place)
        w.read()
        self.assertEqual(at(w, "QFEN"), "no")
        self.assertIn("honest", why(w, "QFEN"))
        for falls in ([], [{"question": "honest", "say": "they are sued", "quote": "words that stand nowhere"}]):
            w = begin(world("QFEN"))
            self.judge(w, lambda a: a.update(verdict="falls", falls=falls), "A first reader has called")
            w.read()
            self.assertEqual(at(w, "QFEN"), "yours")

    def test_two_readers_who_disagree_and_the_owner(self):
        w = begin(world("QFEN"))
        self.judge(w, lambda a: a.update(verdict="falls", falls=[{"question": "management", "say": "they borrow to buy shares", "quote": w.firms[0].says["moat"].split(". ")[0]}]), "A first reader has called")
        w.read()
        self.assertEqual(at(w, "QFEN"), "no")
        self.assertTrue([m for m in w.messages() if "`overrule QFEN`" in m and "they borrow" in m])
        self.assertIn("waits for its price", funnel.overrule(w.store, "QFEN"))
        w.read()
        self.assertEqual(at(w, "QFEN"), "list")
        self.assertIn("overruled by you", w.store.company("QFEN")["review"]["by"])
        self.assertIn("nothing to overrule", funnel.overrule(w.store, "QFEN"))
        w = begin(world("TSLY"))                # a suit over its accounts
        w.read()
        self.assertIn("honesty", funnel.overrule(w.store, "TSLY"))
        self.assertEqual(at(w, "TSLY"), "no")

    def test_3_amounts_in_the_wrong_unit(self):
        for part in ("steps", "debt"):
            w = begin(world("QFEN"))
            said = "we were refunded $40 million of duties"
            w.firms[0].says["goes-on"] = lambda y, f=w.firms[0].says["goes-on"]: (f(y) if callable(f) else f) + " In September we were refunded $40 million of duties."
            self.judge(w, lambda a: a[part].append({"name": "duties", "millions": 40000, "kind": "every-year", "quote": said}), "Two readers have found")
            w.read()
            self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")), ("yours", None), part)       # not dropped without a word either
            self.assertIn("duties", why(w, "QFEN"))
        words = research.Words({"annual": "(in millions) (in millions) A long table with 40 and 50 and more. " + "x y z " * 200})
        self.assertFalse("A long table with 40 and 50 and more. " + "x y z " * 100 in words)

    def test_3b_steps_too_big_to_take_unseen(self):
        w = begin(world("QFEN"))
        w.firms[0].says["goes-on"] = "Growth goes on. We lost $300 million to a fire in our plant."
        self.judge(w, lambda a: a["steps"].append({"name": "fire", "millions": 300, "kind": "every-year", "quote": "We lost $300 million to a fire in our plant."}), "Two readers have found")
        w.read()
        self.assertEqual(at(w, "QFEN"), "yours")
        self.assertIn("second look", why(w, "QFEN"))

    def test_4_no_share_prices_for_a_moment(self):
        w, real = begin(world("QFEN")), None
        real, down = w.prices.closes, [True]

        def closes(*a, **k):
            if down[0]:
                raise Offline("timeout")
            return real(*a, **k)
        w.prices.closes = closes
        w.read()
        self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")), ("price", None))
        down[0] = False
        w.at += timedelta(days=2)
        w.read()
        self.assertEqual(at(w, "QFEN"), "list")
        self.assertIsNotNone(w.store.company("QFEN")["market_multiple"])

    def test_5_a_company_that_reports_in_euros(self):
        prices = {}
        for fx in (1.0, 1.25):
            w = begin(world("QFEN"))
            w.store.run("INSERT INTO rate VALUES('EURUSD','2026-11-30',?,'x')", fx)
            real = w.market.figures
            w.market.figures = lambda cik: ({**real(cik)[0], "currency": "EUR"}, "")
            facts = w.firms[0].facts
            w.firms[0].money = "EUR"
            w.firms[0].facts = lambda f, facts=facts: [(t, a, b, v, u.replace("USD", "EUR")) for t, a, b, v, u in facts(f)]
            w.read()
            prices[fx] = w.store.buy("QFEN")["raw"]
        self.assertAlmostEqual(prices[1.25] / prices[1.0], 1.25, 1)
        w = begin(world("QFEN"))
        real = w.market.figures
        w.market.figures = lambda cik: ({**real(cik)[0], "currency": "TWD"}, "")
        funnel.rates.fetch, keep = lambda *a: 0, funnel.rates.fetch
        try:
            w.read()
        finally:
            funnel.rates.fetch = keep
        self.assertEqual(at(w, "QFEN"), "other")
        self.assertIn("TWD", why(w, "QFEN"))

    def test_6_a_file_of_your_own_is_never_overwritten(self):
        done = begin(world("QFEN"))
        done.read()
        mine = {**done.store.company("QFEN"), "notes": "mine", "why": "I know them"}
        w = begin(world("QFEN"))
        watch.add_company(w.store, w.cfg, w.sec, json.loads(json.dumps(mine)), w.scale)
        funnel.added(w.store, mine)
        w.read()
        self.assertEqual((w.store.company("QFEN")["notes"], at(w, "QFEN")), ("mine", "list"))
        self.assertFalse(w.store.all("SELECT 1 FROM job WHERE kind='judge' AND state!='done'"))

    def test_7_a_settled_question_is_not_asked_again(self):
        w = begin(world("QFEN"))
        done = begin(world("QFEN"))
        done.read()
        watch.add_company(w.store, w.cfg, w.sec, {**done.store.company("QFEN"), "notes": "mine"}, w.scale)      # past the funnel
        for _ in range(3):
            w.read()
            w.at += timedelta(days=2)
        self.assertLessEqual(10 ** 9 - w.left, 3)
        self.assertEqual(w.store.company("QFEN")["notes"], "mine")

    def test_8_one_broken_entry_stops_nobody_else(self):
        w = begin(world("QFEN", "OSTR", "WICK"))
        w.go("2027-02-24")
        real = w.sec.companyfacts

        def broken(firm):
            j = real(firm)
            if firm.ticker == "QFEN":
                j["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0].pop("end")
            return j
        w.sec.companyfacts = broken
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "QFEN"), at(w, "OSTR")), ("unknown", "judge"))
        self.assertIn("can't be read", why(w, "QFEN"))

        get = w.sec.get

        def gone(url, *a, **k):
            if "9900000005" in url:
                raise Offline("HTTP 500")
            return get(url, *a, **k)
        w.sec.get = gone
        w.go("2028-02-24")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual({r["cik"] for r in w.market.all("SELECT cik FROM todo")}, {9900000005})
        self.assertIn("HTTP 500", w.store.one("SELECT note FROM step WHERE name='market'")["note"])

    def test_8b_health_knows_the_market_and_its_readers(self):
        w = begin(world("QFEN"))
        w.run()
        for r in w.store.all("SELECT name FROM step"):
            pass
        w.cfg["readers"] = [{"name": "a", "command": ["false"]}]
        w.at += timedelta(days=9)
        w.store.run("UPDATE step SET last_ok=? WHERE name NOT IN ('market','research')", w.store.stamp)
        self.assertTrue(any("whole market" in t for t in cli.health(w.cfg, w.store)))

    def test_9_an_answer_that_comes_too_late(self):
        w = begin(world("QFEN"))
        ask = w._answer

        def slow(readers, q):
            if q.startswith("Two readers have found"):
                p = funnel.place(w.store, 9900000001)
                funnel.move(w.store, 9900000001, "QFEN", p["name"], "failed", "its new report")
            return ask(readers, q)
        w._answer = slow
        w.read()
        self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")), ("failed", None))
        self.assertFalse(w.store.all("SELECT 1 FROM job WHERE state!='done'"))

    def test_10_what_is_left_to_you_can_be_answered(self):
        w = begin(world("QFEN"))
        self.judge(w, lambda a: a.update(verdict="unsure", unsure_because="a deal has just closed"), "Two readers have found", 1)
        w.read()
        self.assertEqual(at(w, "QFEN"), "yours")
        job = w.store.one("SELECT * FROM job WHERE state='owner'")
        body, words, q = funnel.prepare(w.store, w.cfg, w.market, w.sec, job, w.prices)
        self.assertEqual(funnel.take(w.store, w.cfg, w.sec, job, body, words, w._answer([], q)[1], "me", w.scale), "on the list")
        self.assertEqual(at(w, "QFEN"), "list")

    def test_11_back_in_the_same_year_it_is_read_again(self):
        w = begin(world("QFEN"))
        w.left = 1
        w.read()
        self.assertEqual(at(w, "QFEN"), "challenge")
        who = w.market.one("SELECT * FROM company WHERE ticker='QFEN'")
        y, _ = w.market.figures(who["cik"])
        w.market.save(who["cik"], {**y, "years": dict(list(y["years"].items())[-3:])})
        funnel.screen_one(w.store, w.cfg, w.market, funnel.screen.DOORS, who["cik"])
        self.assertEqual(at(w, "QFEN"), "unknown")
        w.market.save(who["cik"], y)
        funnel.screen_one(w.store, w.cfg, w.market, funnel.screen.DOORS, who["cik"])
        self.assertEqual(at(w, "QFEN"), "judge")
        w.left = 99
        w.at += timedelta(days=2)
        w.read()
        self.assertEqual(at(w, "QFEN"), "list")

    def test_12_who_stops_reporting_leaves(self):
        w = begin(world("QFEN"))
        w.read()
        w.sec._out = lambda firm, real=w.sec._out: [f for f in real(firm) if str(f["filed"]) < "2026-12"]
        for day in ("2027-06-01", "2027-09-01", "2028-09-01"):
            w.go(day)
            funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")["status"], w.store.buy("QFEN")["new"]), ("left", "out", None))
        self.assertIn("none has come since", why(w, "QFEN"))

    def test_13_the_end_of_a_long_paper_is_read(self):
        page = "Our competitors compete on price and the market share moves. " * 7000
        words = page + "\n Item 9A. We found a material weakness in how we close our books. \n" + "The end. " * 20
        for room in (30000, 105000):
            cut = research.parts(words, room, research.LOOK["annual"], 24000 if room > 50000 else 0)
            self.assertIn("material weakness in how we close", cut)
            self.assertLess(len(cut), room * 1.1)

    def test_14_a_checked_answer_survives_a_dead_network(self):
        w = begin(world("QFEN"))
        real, down = watch.add_company, [True]

        def add(*a, **k):
            if down[0]:
                raise Offline("timeout")
            return real(*a, **k)
        watch.add_company = add
        try:
            for _ in range(8):
                w.read()
                w.at += timedelta(days=2)
            self.assertEqual((at(w, "QFEN"), 10 ** 9 - w.left), ("price", 4))       # judge, challenge, price, and once more after a week, with new papers
            down[0] = False
            w.read()
        finally:
            watch.add_company = real
        self.assertEqual(at(w, "QFEN"), "list")

    def test_14b_a_paper_that_is_gone_is_told(self):
        w = begin(world("QFEN"))
        real = w.sec.get
        w.sec.get = lambda url, *a, **k: (_ for _ in ()).throw(Gone(url)) if "Archives/edgar/data" in url and url.endswith(".htm") else real(url, *a, **k)
        for _ in range(12):
            w.read()
            w.at += timedelta(days=2)
        self.assertEqual(at(w, "QFEN"), "yours")
        self.assertIn("papers could not be made ready", why(w, "QFEN"))
        self.assertEqual(w.left, 10 ** 9)

    def test_14c_days_without_a_reader_are_not_its_fault(self):
        w = begin(world("QFEN"))
        w.left = 0
        for _ in range(20):
            w.read()
            w.at += timedelta(days=1)
        w.left = 99
        self.judge(w, lambda a: a.pop("answers"), times=1)
        w.read()
        w.at += timedelta(days=2)
        w.read()
        self.assertEqual(at(w, "QFEN"), "list")

    def test_15_what_the_screen_moves_costs_nobody_a_turn(self):
        w = begin(world("QFEN", "MORR", "TSLY", "WICK"))
        w.cfg["market"]["a_day"] = 2
        for cik in (9900000003, 9900000004):
            p = funnel.place(w.store, cik)
            if p and p["place"] == "judge":
                funnel.move(w.store, cik, p["ticker"], p["name"], "failed", "its new report")
                funnel._close_jobs(w.store, cik, "x")
        self.assertIsNotNone(funnel.next_job(w.store, w.cfg))

    def test_16_a_company_that_was_away_for_a_week(self):
        w = begin(world("QFEN", "OSTR"))
        real = w.sec.get
        w.sec.get = lambda url, *a, **k: json.dumps({"0": {"cik_str": 9900000001, "ticker": "QFEN", "title": "Quillfen Valves"}}).encode() if url.endswith("company_tickers.json") else real(url, *a, **k)
        w.go("2027-02-24")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        w.sec.get = real
        w.go("2027-03-05")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(at(w, "OSTR"), "judge")
        w.store.run("DELETE FROM place WHERE ticker='OSTR'")        # fetched, and the program died before its screen
        w.at += timedelta(hours=4)
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        self.assertEqual(at(w, "OSTR"), "judge")

    def test_18_a_key_in_an_answer(self):
        class Out:
            returncode, stderr = 0, ""
            stdout = '{"verdict": "agree", "why": "PKSECRETKEY12345"}'
        with self.assertRaises(reader.NoReader) as e:
            reader.ask([{"name": "x", "command": ["x"]}], "?", run=lambda *a, **k: Out, secret={"PKSECRETKEY12345"})
        self.assertNotIn("PKSECRET", str(e.exception))
        f = Path(tempfile.mkdtemp()) / "k.env"
        f.write_text("ALPACA_API_KEY=PKSECRETKEY12345\nSHORT=1\n")
        self.assertEqual(reader.secrets({"prices": {"env": str(f)}, "messages": {}}), {"PKSECRETKEY12345"})

    def test_19_missing_and_old_figures(self):
        no_funds = screen.ask(screen.DOORS[0], figures(equity=None), TODAY)
        self.assertEqual((no_funds["result"], "own funds" in no_funds["reason"]), ("can't be checked", True))
        y = figures(latest={"long_debt": ("2017-12-31", 9e12), "cash": ("2026-09-30", 100e6)})
        self.assertEqual(screen.ask(screen.DOORS[0], y, TODAY)["result"], "passed")
        gap = figures()
        del gap["years"]["2020-12-31"]
        self.assertIn("a year is missing", screen.ask(screen.DOORS[0], gap, TODAY)["reason"])

        def fact(v, unit, end="2025-12-31"):
            return {"units": {unit: [{"start": f"{int(end[:4])}-01-01", "end": end, "val": v, "accn": "a", "form": "20-F", "filed": f"{int(end[:4]) + 1}-03-01"}]}}
        sales = {"units": {"CNY": fact(700, "CNY", "2024-12-31")["units"]["CNY"] + fact(710, "CNY")["units"]["CNY"], "USD": fact(100, "USD")["units"]["USD"]}}
        j = {"entityName": "x", "facts": {"us-gaap": {"Revenues": sales, "NetCashProvidedByUsedInOperatingActivities": fact(70, "CNY"), "PaymentsToAcquirePropertyPlantAndEquipment": fact(7, "CNY")}}}
        got = market.yearly(j)
        self.assertEqual((got["currency"], got["years"]["2025-12-31"]["sales"], got["years"]["2025-12-31"]["equipment"]), ("CNY", 710, 7))

    def test_20_a_question_that_waited_is_made_anew(self):
        w = begin(world("QFEN", at="2026-03-10"))
        w.left = 0
        w.read()
        w.go("2026-11-20")
        w.left = 99
        seen, ask = [], w._answer
        w._answer = lambda r, q: seen.append(q) or ask(r, q)
        w.read()
        self.assertIn("2026-09-30", seen[0].split("THE YEARLY REPORT")[0])

    def test_shares_behind_certificates_are_set_aside(self):
        class W:
            by_paper = {"annual": "Title of each class: American Depositary Shares, each representing five ordinary shares"}
        body = {"about": {"sic": 3490}, "papers": [{"paper": "annual", "form": "20-F"}]}
        self.assertIn("certificates", research.aside(body, W))
        self.assertEqual(research.aside({**body, "papers": [{"paper": "annual", "form": "10-K"}]}, W), "")

    def test_alpaca_writes_names_with_a_dot(self):
        asked = []

        class Net:
            def json(self, url, headers=None):
                s = url.split("symbols=")[1].split("&")[0]
                asked.append(s)
                if "BAD" in s:
                    raise Offline("data.alpaca.markets: HTTP 400")
                return {"bars": {x: [{"t": "2026-12-01T05:00:00Z", "c": 5}] for x in s.split(",")}}
        f = Path(tempfile.mkdtemp()) / "k.env"
        f.write_text("ALPACA_API_KEY=a\nALPACA_SECRET_KEY=b\n")
        a = quotes.Alpaca(Net(), {"env": str(f)})
        self.assertEqual(a.closes(["OLDN-B", "QFEN"]), {"OLDN-B": {"2026-12-01": 5.0}, "QFEN": {"2026-12-01": 5.0}})
        self.assertEqual(sorted(a.closes(["OLDN-B", "BAD"])), ["OLDN-B"])
        self.assertIn("OLDN.B,QFEN", asked)


class SecondReview(unittest.TestCase):
    """Ten faults a second reviewer found in the mending of the first twenty, and three rarer ones."""
    judge = Review.judge
    JUDGES, CHECKS, PRICES = "You judge one business", "A first reader has called", "Two readers have found"

    def test_1_a_split_while_the_price_question_waits(self):
        w, plain = begin(world("QFEN")), begin(world("QFEN"))
        plain.read()
        w.prices.splits = lambda t, since, until: [("QFEN", "2026-12-02", 10.0)] if since < "2026-12-02" <= until else []
        w.left = 2                                  # the reader's limit is reached before the price
        w.read()
        w.left = 99
        w.at += timedelta(days=3)
        w.read()
        self.assertEqual(w.store.company("QFEN")["review"]["date"], "2026-12-01")
        watch.look_at_prices(w.store, w.cfg, w.prices)
        self.assertAlmostEqual(w.store.buy("QFEN")["raw"] * 10, plain.store.buy("QFEN")["raw"], 0)

    def test_1b_two_sources_date_a_split_three_days_apart(self):
        w, plain = world("QFEN"), begin(world("QFEN"))
        plain.read()
        w.prices.splits = lambda t, since, until: [x for x in (("QFEN", "2026-11-20", 10.0), ("QFEN", "2026-11-23", 10.0)) if since < x[1] <= until]
        begin(w).read()
        self.assertAlmostEqual(w.store.buy("QFEN")["raw"] * 10, plain.store.buy("QFEN")["raw"], 0)

    def test_2_a_no_in_the_wrong_word_is_no_yes(self):
        def fraud(a):
            a.clear()
            a.update(verdict="fails", reason="This is a fraud", falls=[])
        for change, kind in ((fraud, self.CHECKS), (lambda a: a.update(verdict="disagree", unsure_because="a finance arm blurs it"), self.PRICES)):
            w = begin(world("QFEN"))
            self.judge(w, change, kind)
            w.read()
            self.assertEqual(at(w, "QFEN"), "yours")
            self.assertRegex(why(w, "QFEN"), "fraud|finance arm")

    def test_3_a_price_source_that_cannot_be_opened(self):
        w = begin(world("QFEN"))
        there = w.prices
        w.prices = cli._source(None, {"prices": {"source": "alpaca", "env": "/nowhere/keys.env"}})
        w.read()
        self.assertEqual(at(w, "QFEN"), "price")
        w.prices = there
        w.at += timedelta(days=2)
        w.read()
        self.assertIsNotNone(w.store.company("QFEN")["market_multiple"])

    def test_4_sales_under_another_name_and_silence(self):
        done = begin(world("QFEN"))
        done.read()
        for mine in (True, False):
            w = begin(world("QFEN"))
            if mine:
                c = {**json.loads(json.dumps(done.store.company("QFEN"))), "notes": "mine"}
                watch.add_company(w.store, w.cfg, w.sec, c, w.scale)
                funnel.added(w.store, c)
            else:
                w.read()
            y = w.market.figures(9900000001)[0]
            old = {**y, "years": {e: a for e, a in y["years"].items() if e < "2025"}}
            w.at = w.at.replace(year=2027, month=2)
            for latest, stays in ((y["latest"], True), ({k: ("2024-12-31", v[1]) for k, v in y["latest"].items()}, mine)):
                w.market.save(9900000001, {**old, "latest": latest})
                funnel.screen_one(w.store, w.cfg, w.market, screen.DOORS, 9900000001)
                self.assertEqual(at(w, "QFEN"), "list" if stays else "left")
                self.assertEqual(w.store.buy("QFEN")["new"] is not None, stays)
            self.assertEqual(sum("none has come since" in m for m in w.messages()), 1)

    def test_5_dollars_in_a_report_that_counts_in_millions(self):
        words = research.Words({"annual": "(in millions) (in millions) We owe $300,000,000 to our banks. We owe others $40,000 of it."})
        self.assertTrue(words.hold("We owe $300,000,000 to our banks", -300))
        self.assertFalse(words.hold("We owe others $40,000 of it", -40))

    def test_6_one_question_nobody_can_answer(self):
        w = begin(world("QFEN", "MDYK"))
        w.cfg["readers"], asked = [{"name": "ai", "command": ["ai"]}], []

        def ai(cmd, input=None, **k):
            name = json.JSONDecoder().raw_decode(input[input.index("WHAT THE CODE HAS\n") + 18:])[0]["company"]
            asked.append(name)
            text = "I can't help with that." if name.startswith("Quillfen") else json.dumps(w._answer([], input)[1])
            return type("Out", (), {"returncode": 0, "stdout": text, "stderr": ""})
        for _ in range(12):
            funnel.work(w.store, w.cfg, w.market, w.sec, w.scale, 9, ask=lambda r, q: reader.ask(r, q, run=ai), src=w.prices)
            w.at += timedelta(days=2)
        self.assertEqual((at(w, "QFEN"), at(w, "MDYK") == "judge"), ("yours", False))
        self.assertEqual(len([a for a in asked if a.startswith("Quillfen")]), reader.GIVE_UP)
        self.assertRaises(reader.NoUse, reader.ask, w.cfg["readers"], "x" + "WHAT THE CODE HAS\n" + json.dumps({"company": "Quillfen"}), ai)

    def test_7_something_that_can_never_be_fetched(self):
        w = begin(world("QFEN"))

        def closes(*a, **k):
            raise Offline("data.example: HTTP 400")
        w.prices.closes = closes
        for _ in range(40):
            w.read()
            w.at += timedelta(days=1)
        self.assertEqual(at(w, "QFEN"), "price")
        self.assertEqual(sum("can't be fetched" in m and "HTTP 400" in m for m in w.messages()), 1)

    def test_8_overrule_never_goes_past_honesty(self):
        w = begin(world("QFEN"))
        q = w.firms[0].says["moat"].split(". ")[0]
        self.judge(w, lambda a: a.update(verdict="falls", falls=[{"question": "management", "say": "they borrow to buy shares", "quote": q},
                                                                {"question": "honest", "say": "the SEC has a case", "quote": "words that stand nowhere"}]), self.CHECKS)
        w.read()
        self.assertFalse([m for m in w.messages() if "overrule" in m])
        self.assertIn("honesty", funnel.overrule(w.store, "QFEN"))
        self.assertEqual(at(w, "QFEN"), "no")
        w = begin(world("QFEN"))                    # out and back in one year, and now the first reader says no
        w.left = 2
        w.read()
        self.out_and_in(w)
        w.left = 99
        self.judge(w, lambda a: a["answers"].update(honest={"ok": False, "say": "a suit by its own investors is open", "quote": q}), self.JUDGES)
        w.read()
        self.assertIn("nothing to overrule", funnel.overrule(w.store, "QFEN"))
        self.assertEqual(at(w, "QFEN"), "no")

    def out_and_in(self, w, cik=9900000001):
        y = w.market.figures(cik)[0]
        w.market.save(cik, {**y, "years": dict(list(y["years"].items())[-3:])})
        funnel.screen_one(w.store, w.cfg, w.market, screen.DOORS, cik)
        self.assertEqual(at(w, "QFEN"), "unknown")
        w.market.save(cik, y)
        funnel.screen_one(w.store, w.cfg, w.market, screen.DOORS, cik)

    def test_9_a_year_that_is_all_the_reader_s(self):
        w, real = begin(world("QFEN")), research.sums
        w.firms[0].says["goes-on"] = "Growth goes on. We put $300 million into stock."
        self.judge(w, lambda a: a["steps"].append({"name": "stock", "millions": 300, "kind": "every-year", "quote": "We put $300 million into stock."}), self.PRICES)
        research.sums = lambda *a, **k: {**real(*a, **k), "free_cash_flow": -5.0}
        try:
            w.read()
        finally:
            research.sums = real
        self.assertEqual(at(w, "QFEN"), "yours")

    def test_10_the_same_thing_twice_in_a_year_is_said_twice(self):
        w = begin(world("QFEN"))
        self.judge(w, lambda a: a.update(verdict="unsure", unsure_because="a deal has just closed"), self.PRICES)
        w.read()
        w.at += timedelta(days=20)
        self.out_and_in(w)
        w.read()
        self.assertEqual(sum("a deal has just closed" in m for m in w.messages()), 2)

    def test_11_rarer_a_file_of_your_own_in_the_same_second(self):
        done = begin(world("QFEN"))
        done.read()
        w, real = begin(world("QFEN")), research.company_file

        def meanwhile(*a, **k):
            mine = {**json.loads(json.dumps(done.store.company("QFEN"))), "notes": "mine"}
            watch.add_company(w.store, w.cfg, w.sec, mine, w.scale)
            funnel.added(w.store, mine)
            return real(*a, **k)
        research.company_file = meanwhile
        try:
            w.read()
        finally:
            research.company_file = real
        self.assertEqual((w.store.company("QFEN")["notes"], w.store.company("QFEN")["status"], at(w, "QFEN")), ("mine", "great", "list"))

    def test_12_rarer_a_figure_that_is_empty(self):
        w, real = world("QFEN", "OSTR"), None
        real = w.sec.companyfacts

        def empty(firm):
            j = real(firm)
            for f in j["facts"]["us-gaap"]["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"]:
                if firm.ticker == "QFEN" and f["end"] == "2020-12-31":
                    f["val"] = None
            return j
        w.sec.companyfacts = empty
        begin(w)
        self.assertIsNotNone(at(w, "OSTR"))

    def test_13_rarer_a_new_ticker_while_it_waits(self):
        w = begin(world("QFEN"))
        w.left = 2
        w.read()
        w.firms[0].ticker, w.left = "QVAL", 99
        w.prices = Prices(w.firms)
        w.go("2026-12-20")
        funnel.look_at_market(w.store, w.cfg, w.market, w.sec)
        w.read()
        self.assertIsNone(w.store.company("QFEN"))
        self.assertIsNotNone(w.store.company("QVAL")["market_multiple"])


class Answers(unittest.TestCase):
    words = research.Words({"annual": "Our customers renewed 97% of their contracts in the year. A refund of duties of $40 million came in. Senior notes of $250 million are due."})
    quote = "customers renewed 97% of their contracts"

    def judge(self, **over):
        a = {q: {"ok": True, "say": "yes", "quote": self.quote} for q in research.QUESTIONS}
        for q, v in over.items():
            a[q.replace("_", "-")] = v
        return {"verdict": "great", "reason": "r", "what": "w", "answers": a}

    def test_a_yes_without_its_place_is_turned_away(self):
        a, faults = research.check_judge(self.judge(moat={"ok": True, "say": "x", "quote": "everybody loves this company"}), self.words)
        self.assertEqual((a["answers"]["moat"]["ok"], len(faults)), (None, 1))
        a, faults = research.check_judge(self.judge(honest={"ok": False, "say": "a suit"}), self.words)
        self.assertIsNone(a["answers"]["honest"]["ok"])
        self.assertFalse(research.check_judge(self.judge(honest={"ok": True}, moat={"ok": False, "say": "none"}), self.words)[1])

    def test_the_verdict_follows_from_the_answers(self):
        def v(proven=True, **no):
            a = {q: {"ok": no.get(q.replace("-", "_"), True)} for q in research.QUESTIONS}
            return research.verdict(a, proven)[0]
        self.assertEqual([v(), v(False), v(limits=False), v(honest=False), v(moat=False), v(moat=False, goes_on=False), v(moat=None), v(moat=False, limits=False)],
                         ["great", "becoming", "no limits", "good", "good", "no", "good", "no"])
        self.assertEqual([v(honest=None), v(honest=False, limits=False)], ["good", "no"])

    def test_a_second_reader_needs_a_place_too(self):
        a, faults = research.check_challenge({"verdict": "falls", "falls": [{"question": "moat", "say": "x", "quote": "nowhere to be found"}, {"question": "limits", "say": "y", "quote": self.quote}]}, self.words)
        self.assertEqual(([f["question"] for f in a["falls"]], len(faults)), (["limits"], 1))

    def price(self, **over):
        j = {"verdict": "agree", "why": "they renew", "steps": [], "debt": [], "growth": {"g1": .06, "g2": .05, "say": "", "quote": ""}, "worst": {"lost": .3, "growth": .02, "say": "x"}}
        j.update(over)
        return research.check_price(j, self.words, {"sums": {"period_end": "2026-09-30", "growth": (.06, .05)}})

    def test_the_inputs_of_a_price_stay_within_bounds(self):
        self.assertFalse(self.price()[1])
        a, f = self.price(growth={"g1": .12, "g2": .10, "quote": self.quote})
        self.assertEqual((a["growth"]["g1"], a["growth"]["g2"], len(f)), (.08, .07, 1))
        a, f = self.price(growth={"g1": .08, "g2": .05, "quote": "because I say so"})
        self.assertEqual((a["growth"]["g1"], len(f)), (.06, 1))
        self.assertEqual(self.price(worst={"lost": .05, "growth": .2, "say": "x"})[0]["worst"], {"lost": .2, "growth": .04, "say": "x"})
        self.assertNotIn("worst", self.price(worst={"lost": 30, "growth": .02, "say": "x"})[0])

    def test_a_step_has_to_stand_in_the_papers_with_its_amount(self):
        good = {"name": "refund", "millions": -31, "kind": "one-off", "quarter_end": "2026-06-30", "quote": "A refund of duties of $40 million came in"}
        self.assertEqual(len(self.price(steps=[good])[0]["steps"]), 1)
        for bad in ({"millions": -90}, {"quarter_end": "2024-06-30"}, {"quote": "A refund of $31 million came in"}, {"kind": "until-next-report"}, {"millions": "31"}):
            self.assertEqual(self.price(steps=[{**good, **bad}])[0]["steps"], [], bad)
        debt = {"name": "notes", "millions": -250, "quote": "Senior notes of $250 million are due"}
        self.assertEqual(len(self.price(debt=[debt])[0]["debt"]), 1)
        self.assertEqual(self.price(debt=[{**debt, "millions": -900}])[0]["debt"], [])

    def test_asked_again_twice_and_then_what_was_not_shown_counts_as_not_shown(self):
        w = begin(world("QFEN"))
        asked = []

        def liar(readers, q):
            asked.append(q)
            return "a reader", self.judge()
        funnel.work(w.store, w.cfg, w.market, w.sec, w.scale, 9, ask=liar, src=w.prices)
        self.assertEqual(len(asked), 3)
        self.assertIn("turned_away", asked[1][len(research.JUDGE):])
        self.assertEqual(at(w, "QFEN"), "no")
        self.assertIn("not shown in the papers", why(w, "QFEN") + str(funnel.body_of(funnel.place(w.store, w.firms[0].cik))))

    def test_an_answer_nobody_can_use_ends_with_you(self):
        w = begin(world("QFEN"))
        for _ in range(12):
            funnel.work(w.store, w.cfg, w.market, w.sec, w.scale, 1, ask=lambda r, q: ("a reader", {"verdict": "great", "answers": "none"} if 0 else ["nonsense"]), src=w.prices)
            w.at += timedelta(days=2)
        self.assertEqual(at(w, "QFEN"), "yours")

    def test_a_reader_who_does_not_trust_the_figures_leaves_the_price_to_you(self):
        w = begin(world("QFEN"))
        ask = w._answer

        def unsure(readers, q):
            who, a = ask(readers, q)
            return who, {**a, "verdict": "unsure", "unsure_because": "customers' money is in it"} if "worst" in a else a
        w._answer = unsure
        w.read()
        self.assertEqual((at(w, "QFEN"), w.store.company("QFEN")), ("yours", None))
        self.assertIn("customers' money", why(w, "QFEN"))

    def test_the_second_reader_is_somebody_else_where_there_is_one(self):
        w = begin(world("QFEN"))
        w.cfg["readers"] = [{"name": "first reader", "command": ["x"]}, {"name": "other", "command": ["y"]}]
        order = []
        ask = w._answer

        def listen(readers, q):
            order.append([r["name"] for r in readers])
            return ask(readers, q)
        w._answer = listen
        w.read()
        self.assertEqual(order, [["first reader", "other"], ["other"], ["first reader", "other"]])       # nobody checks its own case

    def test_a_long_paper_is_cut_to_what_the_questions_need(self):
        filler = "Nothing of note happened in this part of the year. " * 4000
        words = "\nItem 1. Business\nItem 1A. Risk factors\n" + "\nItem 1. Business\nWe make valves. " + filler + "\nItem 1A. Risk factors\n" + filler + "A putative class action was filed against us. " + filler
        got = research.parts(words, 40000, research.LOOK["annual"], 10000)
        self.assertLess(len(got), 47000)
        self.assertIn("We make valves", got)
        self.assertIn("putative class action", got)


class Sums(unittest.TestCase):
    def test_growth_fades_from_the_record_and_has_ends(self):
        def g(rate, years=11):
            return research.growth_from_record({"years": {f"{2015 + i}-12-31": {"sales": 100 * (1 + rate) ** i} for i in range(years)}})
        self.assertEqual([g(.10), g(.0), g(.40), g(-.10), g(.10, 1)], [(.07, .05), (.04, .04), (.12, .08), (.04, .04), (.04, .03)])

    def test_the_multiple_counts_splits_once(self):
        y = {"years": {f"{2014 + i}-12-31": {"operating_cash": 100e6, "shares": 10e6 if 2014 + i < 2022 else 40e6, "shares_filed": f"{2015 + i}-02-20"} for i in range(12)}}
        days = {}
        for m in range(120):
            d = f"{2017 + m // 12}-{m % 12 + 1:02d}-15"
            days[d] = 200.0 if d < "2022-06-10" else 50.0
        self.assertEqual(research.multiple(y, days, [("X", "2022-06-10", 4.0)], "2026-12-15"), 20)
        self.assertIsNone(research.multiple(y, dict(list(days.items())[:50]), [], "2026-12-15"))
        y["years"]["2011-12-31"] = {"operating_cash": 90e6, "shares": 1e6, "shares_filed": "2012-02-20"}       # in shares from before a split nobody asked about
        self.assertEqual(research.multiple(y, days, [("X", "2022-06-10", 4.0)], "2026-12-15"), 20)

    def test_figures_under_a_rarer_name_are_found(self):
        class Named(Firm):
            def facts(self, f):
                other = {"PaymentsToAcquirePropertyPlantAndEquipment": "PaymentsForSoftware", "ShareBasedCompensation": "StockOptionPlanExpense"}
                return [(other.get(tag, tag), *rest) for tag, *rest in super().facts(f)]
        w = begin(world(extra=[Named(98, "SOFT", "Soft Name", {}, says=demo.firms()[0].says), Firm(99, "HARD", "Hard Name", {}, says=demo.firms()[0].says)]))
        w.read()
        c = w.store.company("SOFT")
        self.assertIn("us-gaap:PaymentsForSoftware", c["tags"]["equipment"])
        self.assertEqual((c["tags"]["software"], c["review"]["start"]), ([], w.store.company("HARD")["review"]["start"]))

    def test_debt_and_spare_money_count_once(self):
        says = demo.firms()[0].says
        w = begin(world(extra=[Firm(99, "DEBT", "Debt Works", {2014: {"debt": 600}}, says=says), Firm(98, "RICH", "Rich Works", {2014: {"debt": 0, "cash": 900}}, says=says)]))
        w.read()
        for t, sign in (("DEBT", 1), ("RICH", -1)):
            r = w.store.company(t)["review"]
            step = next(s["millions"] for s in r["adjustments"] if "counted by themselves" in s["name"])
            self.assertGreater(sign * step, 5, t)               # interest goes back in; what the money earns comes out
            self.assertGreater(-sign * r["net"], 0, t)


class Fetching(unittest.TestCase):
    def test_a_large_file_goes_on_where_it_was_cut(self):
        data, calls = bytes(range(256)) * 9000, []

        class R:
            def __init__(self, body, status, size):
                self.body, self.status, self.headers = body, status, {"ETag": '"v1"', "Content-Length": str(size)}

            def read(self, n):
                b, self.body = self.body[:n], self.body[n:]
                return b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

        def opener(req, timeout):
            calls.append(req.get_header("Range"))
            a = int(calls[-1][6:-1]) if calls[-1] else 0
            left = data[a:]
            return R(left[:1_500_000] if len(calls) == 1 else left, 206 if a else 200, len(left))
        p = Path(tempfile.mkdtemp()) / "big.zip"
        Net("x", per_second=1000, sleep=lambda s: None, opener=opener).download("https://www.sec.gov/x.zip", p)
        self.assertEqual(p.read_bytes(), data)
        self.assertEqual(calls, [None, "bytes=1500000-"])
        self.assertEqual([x.name for x in p.parent.iterdir()], ["big.zip"])


class Commands(unittest.TestCase):
    def test_the_whole_market_is_off_until_you_turn_it_on(self):
        self.assertFalse(config.DEFAULT["market"]["on"])
        w = world("QFEN")
        w.cfg["market"]["on"] = False
        self.assertEqual(cli.cmd_start(w.cfg, w.store, None), 2)
        self.assertFalse(w.store.all("SELECT 1 FROM place"))

    def test_what_the_commands_show(self):
        import contextlib
        import io
        w = begin(world())
        w.read()

        class A:
            ticker = "TSLY"
        for fn, words in ((cli.cmd_funnel, ("At the SEC", "On the list", "Quillfen", "read and turned down")), (cli.cmd_why, ("Tessaly Pumps", "shareholders are suing", "the second reader says no", "“A putative"))):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(fn(w.cfg, w.store, A), 0)
            for x in words:
                if x != "Quillfen":
                    self.assertIn(x, out.getvalue())
        cli.export(w.cfg, w.store)
        self.assertIn("TSLY", (w.cfg["data"] / "export" / "funnel.csv").read_text())


if __name__ == "__main__":
    unittest.main()
