"""What a second reviewer found after the first round of fixes."""
import json
import unittest
from datetime import date, timedelta
from unittest import mock

from pricetopay import cli, goals, reader, watch
from pricetopay.sec import Fact, Filing
from tests.test_faults import REFUND, Corrections
from tests.test_watch import GOOD, SCALE, Case, yes

UNSURE = {**GOOD, "verdict": "unsure", "why": "A sale is mixed in."}


class More(Case):
    correct = Corrections.correct

    def amend(self, w, period_end, filed):
        return self.correct(w, period_end, filed, lambda fs: [])

    def quote(self, w, day, close):
        w.go(day)
        w.closes.setdefault("EXMP", {})[day] = close
        watch.look_at_prices(w.store, w.cfg, w.source())

    def yield_(self, w, pct):
        for i in range(60):
            w.store.run("INSERT OR REPLACE INTO rate VALUES('treasury_10y',?,?,'t')", (w.at.date() - timedelta(days=i)).isoformat(), pct)
        with mock.patch("pricetopay.rates.fetch", return_value=0):
            watch.look_at_rates(w.store, w.cfg, None)

    def test_an_amendment_without_figures_confirms_nothing(self):
        w = self.world()
        w.q[date(2026, 12, 31)]["cfo"] *= 1.5
        self.add(w)
        first = w.store.buy("EXMP")["new"]
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes(UNSURE))
        self.amend(w, "2026-12-31", "2027-03-10")
        w.go("2027-03-11")
        self.look(w)
        self.read(w, yes())
        self.assertEqual((w.store.buy("EXMP")["new"], w.store.buy("EXMP")["state"]), (first, "confirmed"))
        self.assertIsNotNone(w.store.held("EXMP"))
        self.assertEqual(w.store.one("SELECT state FROM job ORDER BY id")["state"], "owner")

    def test_an_amendment_of_an_older_report_leaves_the_unread_one_unread(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        w.go("2027-05-20")
        self.look(w)
        self.correct(w, "2026-12-31", "2027-05-21", Corrections.less_cash)
        w.go("2027-05-22")
        self.look(w)
        job = w.store.one("SELECT * FROM job ORDER BY id DESC")
        self.assertEqual(reader.apply(w.store, w.cfg, job["id"], "me", {**GOOD}, []), "firm")      # the review moves to the corrected report, not to the unread one
        self.assertNotEqual(w.store.buy("EXMP")["state"], "confirmed")
        self.read(w, yes())
        self.assertEqual(w.store.buy("EXMP")["state"], "confirmed")
        self.assertIsNone(w.store.held("EXMP"))

    def test_old_file_added_again_after_a_split(self):
        w = self.world()
        c = w.company()
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.4)
        w.split_list.append(("EXMP", "2026-11-25", 2.0))
        self.quote(w, "2026-11-25", buy * .7)
        watch.add_company(w.store, w.cfg, None, c)
        self.assertAlmostEqual(w.store.buy("EXMP")["raw"], buy / 2, 0)

    def test_split_announced_in_the_file(self):
        w = self.world()
        self.add(w, events=[{"date": "2026-11-25", "kind": "split", "ratio": 2}])
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.4)
        self.quote(w, "2026-11-25", buy * .7)
        self.assertEqual(w.store.buy("EXMP")["new"], buy / 2)

    def test_rates_wait_for_a_report_on_its_way_in(self):
        w = self.world()
        w.q[date(2026, 12, 31)]["cfo"] *= 1.5
        self.add(w)
        first = w.store.buy("EXMP")["new"]
        w.go("2027-02-25")
        with mock.patch.object(watch, "process_filing", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.look(w)
        self.yield_(w, 4.9)
        self.assertEqual(w.store.buy("EXMP")["new"], first)

    def test_floor_is_filled_in(self):
        w = self.world()
        r = w.company()["review"]
        r.pop("floor")
        self.add(w, review=r, cases={**w.company()["cases"], "low": {"g1": 0, "g2": 0, "forever": 0, "lost": .5}})
        first = w.store.buy("EXMP")["new"]
        self.yield_(w, 7.5)
        self.assertLess(w.store.buy("EXMP")["new"], first * .75)

    def test_same_refund_in_two_reports_counts_once(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        self.look(w)
        self.read(w, yes({**GOOD, "new_steps": [REFUND]}))
        self.assertEqual(len(w.store.company("EXMP")["review"]["adjustments"]), 1)
        job = w.store.one("SELECT body FROM job ORDER BY id DESC")
        self.assertEqual(json.loads(job["body"])["earlier_review"]["steps"][0]["name"], "refund of duties")

    def test_accept_takes_the_newest_report(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        real, late = w.listing, w.filing("2026-12-31").accession
        with mock.patch("pricetopay.sec.listing", lambda *a, **k: [x for x in real(*a, **k) if x.accession != late]):
            self.look(w)
        self.look(w)
        self.assertEqual(reader.accept(w.store, w.cfg, "EXMP", "me"), "firm")
        b = w.store.buy("EXMP")
        self.assertEqual((b["state"], json.loads(b["body"])["period_end"], w.store.held("EXMP")), ("confirmed", "2027-03-31", None))

    def test_older_report_late_after_the_newest_was_read(self):
        w = self.world()
        self.add(w)
        w.go("2027-11-20")
        real, late = w.listing, w.filing("2027-06-30").accession
        with mock.patch("pricetopay.sec.listing", lambda *a, **k: [x for x in real(*a, **k) if x.accession != late]):
            self.look(w)
            self.assertEqual(reader.accept(w.store, w.cfg, "EXMP", "me"), "firm")
        self.look(w)
        self.read(w, yes())
        self.assertIsNone(w.store.held("EXMP"))
        self.assertEqual(w.store.one("SELECT count(*) n FROM job WHERE state!='done'")["n"], 0)

    def test_newest_report_lacks_a_figure_the_older_one_still_counts(self):
        w = self.world()
        w.over[w.filing("2027-03-31").accession] = lambda fs: [f for f in fs if "PropertyPlant" not in f.tag]
        self.add(w)
        w.go("2027-05-20")
        self.look(w)
        self.read(w, yes())
        b = w.store.buy("EXMP")
        self.assertEqual((b["state"], json.loads(b["body"])["period_end"]), ("confirmed", "2026-12-31"))
        self.assertIsNotNone(w.store.held("EXMP"))
        w.go("2027-05-21")
        self.assertEqual(cli.cmd_check(w.cfg, w.store, None), 0)

    def test_exported_file_can_move_to_a_newer_report(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        c = w.store.company("EXMP")
        w.go("2027-05-20")
        f = w.filing("2027-03-31")
        c["review"].update(date="2027-05-20", filing={"form": "10-Q", "accession": f.accession, "period_end": f.period_end})
        self.assertGreater(watch.add_company(w.store, w.cfg, None, c).buy, 0)

    def test_dates_are_no_amounts(self):
        for q in ("for the year ended December 31, 2026 the", "see Note 25 for more", "on 2026-12-25 it"):
            self.assertFalse(reader.fits(q, 25), q)
        self.assertTrue(reader.fits("a charge of $25 million on December 31, 2026", 25))

    def test_misspelt_and_odd_files_are_refused(self):
        w = self.world()
        good = w.company()
        g = {"id": "a", "say": "s", "kind": "number", "metric": "gross_margin", "op": ">=", "value": 1}
        for change, word in (({"margins": {"rule": "none"}}, "margins"), ({"market_multipel": 20}, "market_multipel"),
                             ({"cases": {**good["cases"], "low": {"g1": .2, "g2": .1, "forever": .03}}}, "low case"),
                             ({"review": {**good["review"], "date": "2030-01-01"}}, "future"),
                             ({"goals": [{**g, "lost_when": {"op": "<", "value": 1, "times": "2"}}]}, "lost_when.times")):
            with self.assertRaises(watch.Refused) as e:
                watch.add_company(w.store, w.cfg, None, {**w.company(), **change})
            self.assertIn(word, str(e.exception))


class Letters(Case):
    """A foreign company sends its half-year results as a letter: a cover page with the results attached."""

    def test_results_attached_to_a_letter(self):
        w = self.world()
        self.add(w, read_forms=["6-K"])
        w.go("2027-08-05")
        real = w.listing
        new = [Filing(9999999999, f"9999999999-27-90000{i}", "6-K", "2027-08-0" + str(i), "2027-08-0" + str(i), f"2027-08-0{i}T10:00:00Z", "cover.htm") for i in (3, 4)]
        pages = {"cover.htm": b"<p>Signed by the secretary</p>", "ex99.htm": b"<p>Free cash flow for the six months was $900 million, after equipment.</p>",
                 "ex98.htm": b"<p>The company bought back shares in the last quarter.</p>"}

        class Net:
            def json(self, url):
                return {"directory": {"item": [{"name": "cover.htm", "size": "900"}, {"name": "R2.htm", "size": "99999"},
                                               {"name": "ex99.htm" if "900003" in url else "ex98.htm", "size": "5000"}]}}

            def get(self, url):
                return pages[url.rsplit("/", 1)[1]]
        with mock.patch("pricetopay.sec.listing", lambda net, cik, forms=(), since=None: new + (real(net, cik, forms, since) if "6-K" not in forms else [])):
            self.assertEqual(watch.look_for_reports(w.store, w.cfg, Net()), (0, []))
        jobs = w.store.all("SELECT * FROM job")
        self.assertEqual(len(jobs), 1)
        self.assertTrue(json.loads(jobs[0]["body"])["report"]["url"].endswith("900003/ex99.htm"))
        self.assertEqual([r["state"] for r in w.store.all("SELECT state FROM filing WHERE accession LIKE '%-90000%' ORDER BY accession")], ["done", "skipped"])
        self.assertEqual(reader.accept(w.store, w.cfg, "EXMP", "me"), "noted")
        self.assertEqual(w.store.buy("EXMP")["state"], "confirmed")


class MoreGoals(Case):
    G = {"id": "x", "say": "x", "kind": "number", "metric": "gross_margin", "op": ">=", "value": 1, "times": 2}

    def rows(self, w, *v):
        for i, x in enumerate(v):
            w.store.run("INSERT INTO goal VALUES('EXMP','x',?,?,?,?,?)", f"a{len(w.store.all('SELECT * FROM goal'))}", f"2026-{len(w.store.all('SELECT * FROM goal')) + 1:02d}-01",
                        x, None if x is None else int(x >= 1), "no figure" if x is None else None)

    def test_not_measurable_then_met_again_is_not_lost(self):
        w = self.world()
        self.add(w)
        c = {"ticker": "EXMP"}
        self.rows(w, 2, 2)
        w.store.run("INSERT INTO goal_state VALUES('EXMP','x','met','',NULL)")
        self.rows(w, None)
        self.assertEqual(goals.state_of(w.store, c, self.G)[0], "met")
        self.rows(w, 2)
        self.assertEqual(goals.state_of(w.store, c, self.G)[0], "met")
        self.rows(w, 0)
        self.assertEqual(goals.state_of(w.store, c, self.G)[0], "lost")

    def test_unreadable_report_between_two_good_ones_breaks_the_row(self):
        w = self.world(growth=.02)
        for d in ((2026, 12, 31), (2027, 6, 30)):
            w.q[date(*d)]["cost"] = w.q[date(*d)]["sales"] * .3
        w.over[w.filing("2027-03-31").accession] = lambda fs: [f for f in fs if "PropertyPlant" not in f.tag]
        self.add(w, SCALE, status="becoming", margin={"rule": "scale"}, base_points=40, goals=[
            {**self.G, "over": "quarter", "value": .6, "points": 45}])
        for at in ("2027-02-25", "2027-05-20", "2027-08-20"):
            w.go(at)
            self.look(w, SCALE)
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 40)

    def test_goal_with_another_rule_starts_afresh(self):
        w = self.world()
        g = {**self.G, "value": .5, "times": 1, "points": 45, "lost_when": {"op": "<", "value": .4}}
        kw = dict(status="becoming", margin={"rule": "scale"}, base_points=40)
        self.add(w, SCALE, goals=[g], **kw)
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 85)
        self.add(w, SCALE, goals=[{**g, "value": .7}], **kw)
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 40)

    def test_changed_scale_changes_the_prices(self):
        w = self.world()
        g = {**self.G, "value": .5, "times": 1, "points": 45}
        scale = {**SCALE, "goals": [g]}
        self.add(w, scale, status="becoming", margin={"rule": "scale"}, base_points=40)
        first = w.store.buy("EXMP")["new"]
        self.assertEqual(goals.new_scale(w.store, w.cfg, scale), [])
        self.assertEqual(goals.new_scale(w.store, w.cfg, {**scale, "goals": [{**g, "points": 10}]}), ["EXMP"])
        self.assertLess(w.store.buy("EXMP")["new"], first)
        self.assertEqual(goals.new_scale(w.store, w.cfg, {**scale, "goals": [{**g, "value": .7}]}), ["EXMP"])

    def test_goal_news_comes_through_when_the_step_is_too_big(self):
        w = self.world(growth=.02)
        w.words = "In December the Company received a payment of $700 million for a patent."
        for d in ((2026, 9, 30), (2026, 12, 31)):
            w.q[date(*d)]["cost"] = w.q[date(*d)]["sales"] * (.3 if d[1] == 9 else .8)
        self.add(w, SCALE, status="becoming", margin={"rule": "scale"}, base_points=40, goals=[
            {**self.G, "over": "quarter", "value": .6, "times": 1, "points": 45}])
        w.q[date(2026, 12, 31)]["cfo"] *= .2
        w.go("2027-02-25")
        self.look(w, SCALE)
        self.read(w, yes({**GOOD, "new_steps": [{"name": "patent", "millions": 700, "kind": "every-year",
                                                 "quote": "a payment of $700 million for a patent"}]}), SCALE)
        self.assertIn("Goal lost again", "\n".join(self.texts(w)))


if __name__ == "__main__":
    unittest.main()
