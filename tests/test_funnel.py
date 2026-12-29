"""The funnel, against an invented SEC that answers at the real addresses in the real forms."""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from pricetopay import checks, cli, config, demo, funnel, market, reader, research, screen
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
        old, short, none, gap = figures(last=2023), figures(years=3), {**figures(), "years": {}}, figures()
        for e in list(gap["years"])[3:6]:
            del gap["years"][e]
        silent = figures(operating_income=None, pretax_income=None)
        for y, words in ((old, "last yearly report"), (short, "has reported 3 full years"), (none, "no yearly sales"), (gap, "gaps"), (silent, "neither an operating profit")):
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
        self.assertIn("waiting for the readers", why(w, "BRIN"))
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
        self.assertEqual([f.forms for f in w.firms if any(str(f.cik) in u for u in w.sec.asked if "companyfacts" in u)], ["none", "none"])      # waited for, six days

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
        self.assertEqual((at(w, "OSTR"), len(w.market.waiting())), ("near", 2))
        behind[0] = False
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
                         ["great", "becoming", "no limits", "good", "good", "no", "good", "good"])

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
        self.assertEqual(order, [["first reader", "other"], ["other", "first reader"], ["first reader", "other"]])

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
