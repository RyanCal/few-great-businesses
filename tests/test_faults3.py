"""What a third reviewer found: mostly files put in again, and two reports waiting at once."""
import json
import unittest
from datetime import date, timedelta
from unittest import mock

from pricetopay import goals, reader, watch
from pricetopay.sec import Filing
from tests import test_faults2 as two
from tests.test_faults import REFUND
from tests.test_watch import GOOD, SCALE, Case, yes

KEEPS = {"id": "margin", "say": "Keep 50 cents of each sales dollar", "kind": "number", "metric": "gross_margin", "over": "quarter",
         "op": ">=", "value": .50, "times": 1, "must": True, "points": 45, "lost_when": {"op": "<", "value": .47, "times": 1}}
ON_SCALE = dict(status="great", margin={"rule": "scale"}, base_points=40)


class Third(Case):
    correct, quote, yield_ = two.More.correct, two.More.quote, two.More.yield_

    def b(self, w):
        return w.store.buy("EXMP")

    def margin(self, w):
        return json.loads(self.b(w)["body"])["margin"]

    def mine(self, w, period_end, day, start, **over):
        """An own file on the export, for a newer report."""
        c, f = {**w.store.company("EXMP"), **over}, w.filing(period_end)
        c["review"] = {"date": day, "by": "me", "start": start, "net": 2.0, "adjustments": [],
                       "filing": {"form": f.form, "accession": f.accession, "period_end": f.period_end}}
        return c

    def bad_quarters(self, w, *ends):
        for d in ends:
            w.q[d]["cost"] = w.q[d]["sales"] * .7
            w.q[d]["cfo"] *= .35

    def test_own_file_for_a_held_report_takes_its_goal_along(self):
        w = self.world()
        self.bad_quarters(w, date(2026, 12, 31))
        self.add(w, SCALE, goals=[KEEPS], **ON_SCALE)
        w.go("2027-02-25")
        self.look(w, SCALE)
        self.assertIsNotNone(w.store.held("EXMP"))
        watch.add_company(w.store, w.cfg, None, self.mine(w, "2026-12-31", "2027-02-25", 8.0), SCALE)
        self.assertEqual(w.store.one("SELECT state FROM goal_state")["state"], "lost")
        self.assertAlmostEqual(self.margin(w), .4)

    def test_own_goal_under_the_name_of_a_shared_one(self):
        w = self.world()
        scale = {**SCALE, "goals": [{**KEEPS}]}
        self.add(w, scale, **ON_SCALE)
        self.assertLess(self.margin(w), .1)
        self.add(w, scale, goals=[{**KEEPS, "value": .7}], **ON_SCALE)
        self.assertAlmostEqual(self.margin(w), .4)

    def test_first_of_two_waiting_reports_is_read(self):
        w = self.world()
        self.bad_quarters(w, date(2026, 12, 31), date(2027, 3, 31))
        self.add(w, SCALE, goals=[KEEPS], **ON_SCALE)
        first = self.b(w)["new"]
        w.go("2027-05-20")
        self.look(w, SCALE)
        n = len(self.texts(w))
        reader.read_waiting(w.store, w.cfg, w, SCALE, 1, ask=yes())
        self.assertLess(self.b(w)["new"], first)
        self.assertEqual((self.b(w)["state"], json.loads(self.b(w)["body"])["period_end"]), ("confirmed", "2026-12-31"))
        self.assertIsNotNone(w.store.held("EXMP"))
        self.assertIn("still waits", self.texts(w)[n])

    def test_export_again_while_reports_are_unread(self):
        w = self.world(growth=.02)
        for d in (date(2026, 12, 31), date(2027, 3, 31)):
            w.q[d]["cost"] = w.q[d]["sales"] * .2
        self.add(w, SCALE, goals=[{**KEEPS, "value": .7}], **ON_SCALE)
        first = self.margin(w)
        w.go("2027-05-20")
        self.look(w, SCALE)
        self.assertEqual(self.margin(w), first)
        watch.add_company(w.store, w.cfg, None, w.store.company("EXMP"), SCALE)
        self.assertEqual(self.margin(w), first)
        self.look(w, SCALE)
        self.assertEqual((self.b(w)["state"], self.margin(w)), ("provisional", first))

    def test_split_during_a_long_silence(self):
        w = self.world()
        self.add(w)
        self.quote(w, "2026-11-20", 300)
        w.split_list.append(("EXMP", "2026-11-27", 2.0))
        self.quote(w, "2027-01-20", 150)
        self.assertEqual(self.b(w)["new"], 95)

    def test_split_counts_once_after_the_export_is_added_again(self):
        w = self.world()
        self.add(w, events=[{"date": "2026-11-24", "kind": "split", "ratio": 2}, {"date": "2026-12-20", "kind": "dividend", "amount": 4}])
        self.quote(w, "2026-11-23", 300)
        w.split_list.append(("EXMP", "2026-11-25", 2.0))
        self.quote(w, "2026-11-25", 150)
        c = w.store.company("EXMP")
        self.assertEqual([e["amount"] for e in c["events"]], [2])       # and the dividend is in the new shares
        watch.add_company(w.store, w.cfg, None, c)
        self.assertEqual(self.b(w)["new"], 95)

    def test_announced_split_waits_until_the_price_shows_it(self):
        w = self.world()
        self.add(w, events=[{"date": "2026-11-23", "kind": "split", "ratio": 2}])
        self.quote(w, "2026-11-20", 300)
        self.quote(w, "2026-11-24", 299)
        self.assertEqual(self.b(w)["new"], 190)
        self.quote(w, "2026-12-01", 151)
        w.split_list.append(("EXMP", "2026-12-01", 2.0))
        self.quote(w, "2026-12-02", 151)
        self.assertEqual(self.b(w)["new"], 95)
        self.assertEqual([t for t in self.texts(w) if "no split on" in t], [])

    def test_announced_split_that_never_came(self):
        w = self.world()
        self.add(w, events=[{"date": "2026-11-23", "kind": "split", "ratio": 2}])
        for day in ("2026-11-20", "2026-11-24", "2027-01-15"):
            self.quote(w, day, 300)
        self.assertEqual((self.b(w)["new"], w.store.company("EXMP")["events"]), (190, []))
        self.assertIn("never showed", "\n".join(self.texts(w)))

    def test_stricter_scale_while_a_report_is_held(self):
        w = self.world()
        w.q[date(2026, 12, 31)]["cfo"] *= .2
        self.add(w, SCALE, status="becoming", margin={"rule": "scale"}, base_points=60)
        first = self.b(w)["new"]
        w.go("2027-02-25")
        self.look(w, SCALE)
        self.assertEqual(goals.new_scale(w.store, w.cfg, {**SCALE, "margin_by_points": [[0, .6], [60, .5], [100, 0]]}), ["EXMP"])
        self.assertLess(self.b(w)["new"], first)
        self.assertIsNotNone(w.store.held("EXMP"))

    def test_corrected_year_checks_the_later_quarter_again(self):
        w = self.world()
        g = {"id": "fcf", "say": "Free cash flow margin", "kind": "number", "metric": "fcf_margin", "op": ">=", "value": .19, "points": 45,
             "lost_when": {"op": "<", "value": .19}}
        self.add(w, SCALE, goals=[g], **ON_SCALE)
        w.go("2027-05-20")
        self.look(w, SCALE)
        self.read(w, yes(), SCALE)
        self.assertLess(self.margin(w), .1)
        self.correct(w, "2026-12-31", "2027-05-25", lambda fs: [f if "NetCashProvided" not in f.tag else type(f)(f.tag, f.start, f.end, f.value * .85, f.unit) for f in fs])
        w.go("2027-05-26")
        self.look(w, SCALE)
        reader.accept(w.store, w.cfg, "EXMP", "me", SCALE)
        self.assertEqual(w.store.one("SELECT state FROM goal_state")["state"], "lost")
        self.assertAlmostEqual(self.margin(w), .4)

    def test_export_added_again_keeps_todays_yield(self):
        w = self.world()
        self.add(w, cases={**w.company()["cases"], "low": {"g1": 0, "g2": 0, "forever": 0, "lost": .5}})
        self.yield_(w, 6.5)
        low = self.b(w)["new"]
        watch.add_company(w.store, w.cfg, None, w.store.company("EXMP"))
        self.assertEqual(self.b(w)["new"], low)

    def test_exchange_rate_stays_when_the_scale_changes(self):
        w = self.world()

        def euro(v):
            for i in range(40):
                w.store.run("INSERT OR REPLACE INTO rate VALUES('EURUSD',?,?,'t')", (w.at.date() - timedelta(days=i)).isoformat(), v)
        euro(1.0)
        real = w.figures
        w.figures = lambda net, f: ([type(x)(x.tag, x.start, x.end, x.value, "EUR" if x.unit == "USD" else x.unit) for x in real(net, f)[0]], real(net, f)[1])
        with mock.patch("pricetopay.sec.figures", w.figures):
            self.add(w, SCALE, status="becoming", margin={"rule": "scale"}, base_points=60, report_currency="EUR")
        euro(.85)
        self.yield_(w, 4.5)
        low = self.b(w)["new"]
        goals.new_scale(w.store, w.cfg, {**SCALE, "margin_by_points": [[0, .6], [60, .28], [100, 0]]})
        self.assertLess(self.b(w)["new"], low)

    def test_job_that_is_settled_stays_settled(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)

        def owner_first(readers, prompt):
            reader.accept(w.store, w.cfg, "EXMP", "me")
            raise reader.NoReader("limit reached")
        reader.read_waiting(w.store, w.cfg, w, ask=owner_first)
        self.assertEqual(w.store.one("SELECT state FROM job")["state"], "done")

    def test_steps_with_one_name(self):
        w = self.world()
        self.add(w)
        step = {**REFUND, "millions": -40}
        w.words = "In December a refund of $40 million came in, corrected to $37 million. In March another refund of $30 million came in."
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes({**GOOD, "new_steps": [{**step, "quote": "a refund of $40 million came in"}]}))
        w.go("2027-05-20")
        self.look(w)
        self.read(w, yes({**GOOD, "new_steps": [{**step, "millions": -37, "quote": "corrected to $37 million"},
                                                {**step, "millions": -30, "quarter_end": "2027-03-31", "quote": "another refund of $30 million"}]}))
        self.assertEqual([(s["name"], s["millions"]) for s in w.store.company("EXMP")["review"]["adjustments"]],
                         [("refund of duties", -37), ("refund of duties (2027-03-31)", -30)])

    def test_step_outside_the_twelve_months_is_turned_away(self):
        body = {"earlier_review": {"steps": []}, "questions": [], "report": {"period_end": "2026-12-31"}}
        words = "It had a one-time refund of duties of $40 million."
        a, dropped = reader.check_answer({**GOOD, "new_steps": [{**REFUND, "quarter_end": "2025-12-31"}]}, words, body)
        self.assertEqual(a["new_steps"], [])
        self.assertIn("outside the twelve months", dropped[0])

    def test_data_file_that_comes_an_hour_late(self):
        w = self.world()
        self.add(w)
        real = w.figures
        w.go("2027-02-20")
        with mock.patch("pricetopay.sec.figures", side_effect=LookupError("no data file")):
            self.look(w)
        self.assertEqual(w.store.one("SELECT count(*) n FROM job")["n"], 0)
        with mock.patch("pricetopay.sec.figures", real):
            self.look(w)
        self.assertEqual(self.b(w)["state"], "provisional")

    def test_unreadable_data_file_does_not_block_the_next_report(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        real, broken = w.figures, w.filing("2026-12-31").accession

        def figures(net, f):
            if f.accession == broken:
                raise ValueError("not well-formed")
            return real(net, f)
        with mock.patch("pricetopay.sec.figures", figures):
            self.assertEqual(self.look(w)[1], [])
        self.assertEqual(w.store.one("SELECT count(*) n FROM filing WHERE state='new'")["n"], 0)
        self.assertIn("without figures that I can read", "\n".join(self.texts(w)))

    def test_file_written_after_a_correction_of_its_report(self):
        w = self.world()
        g = self.correct(w, "2026-09-30", "2026-11-10", lambda fs: fs)
        w.go("2026-11-20")
        c = w.company()
        c["review"]["date"] = "2026-11-20"
        watch.add_company(w.store, w.cfg, None, c)
        self.assertEqual(w.store.company("EXMP")["review"]["filing"]["accession"], g.accession)
        w.go("2027-02-25")
        self.look(w)
        self.assertIsNone(w.store.held("EXMP"))
        self.assertEqual(self.b(w)["state"], "provisional")

    def test_new_ticker(self):
        w = self.world()
        self.add(w, SCALE, goals=[KEEPS], **ON_SCALE)
        c = w.store.company("EXMP")
        watch.add_company(w.store, w.cfg, None, {**c, "ticker": "NEWT"}, SCALE)
        self.assertIsNone(w.store.company("EXMP"))
        self.assertEqual(w.store.buy("NEWT")["new"], 176)
        w.go("2027-02-25")
        self.look(w, SCALE)
        self.assertEqual(w.store.buy("NEWT")["state"], "provisional")

    def test_insurer_steps_are_asked_for_before_tax(self):
        f = Filing(1, "a", "10-K", "2026-12-31", "2027-02-20", "2027-02-20T21:00:00.000Z", "x.htm")
        w = self.world()
        c = w.company()
        self.assertIn("After tax,", reader.job_for(c, f, None, [])["rules"])
        self.assertIn("Before tax,", reader.job_for({**c, "model": "insurer"}, f, None, [])["rules"])

    def test_first_read_unsure_then_owner(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        self.look(w)
        self.read(w, yes(two.UNSURE))
        self.assertEqual([r["state"] for r in w.store.all("SELECT state FROM job")], ["owner", "owner"])


class NoPrice(Case):
    """The scale can say: below so much confidence, or without this goal, there is no buy price."""
    DEBT = {"id": "margin", "say": "Keeps 50 cents of each sales dollar", "kind": "number", "metric": "gross_margin", "over": "quarter", "op": ">=", "value": .5}

    def play(self, scale, **kw):
        w = self.world(growth=.02)
        for d in (date(2026, 12, 31), date(2027, 3, 31)):
            w.q[d]["cost"] = w.q[d]["sales"] * .6
        self.add(w, scale, status="becoming", margin={"rule": "scale"}, **kw)
        seen = [w.store.buy("EXMP")["new"]]
        for day in ("2027-02-25", "2027-08-20"):
            w.go(day)
            self.look(w, scale)
            seen.append(w.store.buy("EXMP")["new"])
            reader.read_waiting(w.store, w.cfg, w, scale, 5, ask=yes())
            seen.append(w.store.buy("EXMP")["new"])
        self.assertEqual([r["state"] for r in w.store.all("SELECT state FROM job")], ["done"] * 3)
        self.assertIsNone(w.store.held("EXMP"))
        return w, seen

    def test_failed_goal_takes_the_price_away_and_brings_it_back(self):
        w, (first, bad, read, unread, back) = self.play({**SCALE, "no_price_if_failed": ["margin"]}, base_points=60, goals=[self.DEBT])
        self.assertGreater(first, 100)
        self.assertEqual((bad, read, unread), (None, None, None))       # away at once, back only when somebody has read the report
        self.assertGreater(back, 100)
        said = "\n".join(self.texts(w))
        self.assertIn("It gets no buy price now: it fails a goal it can't do without: Keeps 50 cents", said)
        self.assertIn(f"none → ${back:.0f}", said)

    def test_too_little_confidence(self):
        w, (first, bad, read, unread, back) = self.play({**SCALE, "no_price_below": 60}, base_points=40, goals=[{**self.DEBT, "points": 30}])
        self.assertGreater(first, 100)
        self.assertEqual((bad, read), (None, None))
        self.assertGreater(back, 100)

    def test_company_that_starts_without_a_price(self):
        w = self.world()
        self.add(w, {**SCALE, "no_price_below": 60}, status="becoming", margin={"rule": "scale"}, base_points=40, published={"buy": None})
        self.assertIsNone(w.store.buy("EXMP")["new"])
        w.go("2026-11-24")
        w.closes["EXMP"] = {"2026-11-24": 5}
        watch.look_at_prices(w.store, w.cfg, w.source())
        self.assertEqual(self.texts(w), [])


class NewInTheWatch(Case):
    def test_company_just_taken_in_is_not_called_silent(self):
        from pricetopay import cli
        w = self.world()
        self.add(w)
        w.store.tried("rates", True)
        self.assertEqual(cli.health(w.cfg, w.store), [])
        w.at += timedelta(days=6)
        self.assertIn("share prices", " ".join(cli.health(w.cfg, w.store)))
        self.assertIn("new reports", " ".join(cli.health(w.cfg, w.store)))


class DebtTwice(unittest.TestCase):
    def test_net_debt_without_a_word_on_interest_gets_a_hint(self):
        from pricetopay.checks import debt_twice
        c = {"model": "free-cash-flow", "review": {"start": 5, "net": -3, "adjustments": [{"name": "tariff refund", "millions": -3}]}}
        self.assertIn("counts twice", debt_twice(c))
        c["review"]["adjustments"].append({"name": "interest paid, after tax", "millions": 10})
        self.assertIsNone(debt_twice(c))
        self.assertIsNone(debt_twice({"model": "free-cash-flow", "review": {"start": 5, "net": 3}}))
        self.assertIsNone(debt_twice({"model": "insurer", "review": {"start": 5, "net": -3}}))


if __name__ == "__main__":
    unittest.main()
