import json
import subprocess
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from pricetopay import cli, config, goals, messages, models, reader, sec, watch
from pricetopay.sec import Fact
from pricetopay.invented import World

GOOD = {"verdict": "agree", "why": "", "old_steps": [], "new_steps": [], "goals": [], "alarms": [], "summary": "A normal year."}


def yes(answer=GOOD):
    return lambda readers, prompt: ("test reader", json.loads(json.dumps(answer)))


def nobody(readers, prompt):
    raise reader.NoReader("limit reached")


class Case(unittest.TestCase):
    def world(self, **kw):
        w = World(**kw)
        for name in ("listing", "figures"):
            p = mock.patch.object(sec, name, getattr(w, name))
            p.start()
            self.addCleanup(p.stop)
        return w

    def add(self, w, scale=None, **over):
        c = w.company(**over)
        watch.add_company(w.store, w.cfg, None, c, scale)
        return c

    def look(self, w, scale=None):
        return watch.look_for_reports(w.store, w.cfg, None, scale)

    def read(self, w, ask, scale=None):
        return reader.read_waiting(w.store, w.cfg, w, scale, ask=ask)

    def texts(self, w):
        return [m["text"] for m in w.store.all("SELECT text FROM message ORDER BY id")]


class Reports(Case):
    def test_twelve_months_are_the_sum_of_four_quarters(self):
        w = self.world()
        self.add(w)
        m = json.loads(w.store.one("SELECT body FROM price")["body"])
        b = watch.book(w.store, w.store.company("EXMP"))
        from datetime import date
        want = sum(w.q[d]["sales"] for d in (date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30))) * 1e6
        self.assertAlmostEqual(b.twelve("sales").value, want, delta=5)
        self.assertAlmostEqual(m["inputs"]["start"], 9.0)

    def test_new_report_moves_the_price_and_waits_for_a_reader(self):
        w = self.world()
        self.add(w)
        first = w.store.buy("EXMP")["new"]
        self.assertEqual(self.look(w)[0], 0)
        w.go("2027-02-25")
        self.assertEqual(self.look(w)[0], 1)
        b = w.store.buy("EXMP")
        self.assertEqual((b["state"], b["cause"], b["accession"]), ("provisional", "filing", w.filing("2026-12-31").accession))
        self.assertGreater(b["new"], first)
        self.assertEqual(w.store.one("SELECT count(*) n FROM job WHERE state='waiting'")["n"], 1)
        self.assertEqual(len(self.texts(w)), 1)
        self.look(w)                                   # looking again changes nothing
        self.assertEqual(w.store.one("SELECT count(*) n FROM price")["n"], 2)
        self.assertEqual(len(self.texts(w)), 1)

    def test_two_reports_at_once_go_in_order(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        self.assertEqual(self.look(w)[0], 2)
        ends = [json.loads(r["body"])["period_end"] for r in w.store.all("SELECT body FROM price WHERE body IS NOT NULL ORDER BY id")]
        self.assertEqual(ends, ["2026-09-30", "2026-12-31", "2027-03-31"])

    def test_leans_low_until_read(self):
        w = self.world()
        from datetime import date
        w.q[date(2026, 12, 31)]["cfo"] *= 1.2          # cash jumps, profit doesn't
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        p = json.loads(w.store.buy("EXMP")["body"])["inputs"]
        self.assertLess(p["start"], p["without_leaning_low"])
        low = w.store.buy("EXMP")["raw"]
        self.read(w, yes())
        self.assertGreater(w.store.buy("EXMP")["raw"], low)
        self.assertEqual(w.store.buy("EXMP")["state"], "confirmed")

    def test_strange_jump_is_held(self):
        w = self.world()
        from datetime import date
        w.q[date(2026, 12, 31)]["cfo"] *= .1
        self.add(w)
        first = w.store.buy("EXMP")["new"]
        w.go("2027-02-25")
        self.look(w)
        self.assertEqual(w.store.buy("EXMP")["new"], first)
        self.assertIsNotNone(w.store.held("EXMP"))
        self.assertIn("I don't trust the sum yet", self.texts(w)[0])

    def test_restated_year_is_held(self):
        w = self.world()
        acc = w.filing("2027-03-31").accession

        def change(facts):
            return [Fact(f.tag, f.start, f.end, f.value * 1.5 if f.tag.endswith("OperatingActivities") and f.end == "2026-03-31"
                         else f.value, f.unit) for f in facts]
        w.over[acc] = change
        self.add(w, period_end="2026-09-30")
        w.go("2027-02-25")
        self.look(w)
        w.go("2027-05-20")
        self.look(w)
        self.assertIn("changed last year's operating cash", w.store.held("EXMP")["note"])

    def test_missing_figure_is_held_not_guessed(self):
        w = self.world()
        w.over[w.filing("2026-12-31").accession] = lambda fs: [f for f in fs if "PropertyPlant" not in f.tag]
        self.add(w)
        first = w.store.buy("EXMP")["new"]
        w.go("2027-02-25")
        self.look(w)
        self.assertEqual(w.store.buy("EXMP")["new"], first)
        self.assertIn("missing or unclear", w.store.held("EXMP")["note"])

    def test_two_values_for_one_period_are_refused(self):
        w = self.world()
        w.over[w.filing("2026-12-31").accession] = lambda fs: fs + [
            Fact(f.tag, f.start, f.end, f.value * 1.2, f.unit) for f in fs if f.tag.endswith("OperatingActivities")]
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.assertIn("different values", w.store.held("EXMP")["note"])

    def test_one_off_leaves_the_twelve_months_by_itself(self):
        w = self.world(growth=0)
        self.add(w, review={**w.company()["review"], "start": 7.6, "adjustments": [
            {"name": "refund", "millions": -40, "kind": "one-off", "quarter_end": "2026-09-30"}]})
        starts = []
        for at in ("2027-02-25", "2027-05-20", "2027-08-20", "2027-11-20"):
            w.go(at)
            self.look(w)
            starts.append(json.loads(w.store.buy("EXMP")["body"])["inputs"].get("without_leaning_low")
                          or json.loads(w.store.buy("EXMP")["body"])["inputs"]["start"])
        self.assertAlmostEqual(starts[0], 7.6, 2)
        self.assertAlmostEqual(starts[2], 7.6, 2)
        self.assertAlmostEqual(starts[3], 8.0, 2)       # the September 2026 quarter is gone, and the step with it

    def test_sec_out_of_reach_loses_nothing(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        w.offline = True
        self.assertTrue(self.look(w)[1])
        w.offline = False
        self.assertEqual(self.look(w)[0], 1)

    def test_published_price_must_follow_from_its_inputs(self):
        w = self.world()
        with self.assertRaises(watch.Refused):
            self.add(w, published={"buy": 1, "date": "2026-11-20"})


class Killed(Case):
    def test_killed_at_any_write_ends_in_the_same_place(self):
        """Stop the program after each single write in turn, start it again, and compare with an undisturbed run."""
        for scale in (None, SCALE):
            self.everywhere(scale)

    def everywhere(self, scale):
        def run(stop_after):
            w = Goals.setup(self) if scale else self.world()
            if not scale:
                self.add(w)
            w.go("2027-05-20")
            n = [0]
            real = w.store.run

            def run_(sql, *a):
                n[0] += 1
                if stop_after and n[0] == stop_after:
                    raise KeyboardInterrupt
                return real(sql, *a)
            w.store.run = run_
            try:
                self.look(w, scale)
                self.read(w, yes(), scale)
            except KeyboardInterrupt:
                pass
            w.store.run = real
            w.at += timedelta(hours=1)
            self.look(w, scale)
            self.read(w, yes(), scale)
            prices = [(r["old"], r["new"], r["state"], r["cause"], r["accession"]) for r in w.store.all("SELECT * FROM price ORDER BY id")]
            return prices, self.texts(w), [r["state"] for r in w.store.all("SELECT state FROM job")], n[0]
        good = run(0)
        self.assertGreater(good[3], 12)
        for k in range(1, good[3] + 1):
            self.assertEqual(run(k)[:3], good[:3], f"killed at write {k}")


class Queue(Case):
    def test_no_reader_keeps_the_job_for_as_long_as_it_takes(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        for _ in range(60):
            self.read(w, nobody)
            w.at += timedelta(hours=12)
        job = w.store.one("SELECT * FROM job")
        self.assertEqual(job["state"], "waiting")
        self.assertGreater(job["tries"], 20)
        self.assertEqual(sum("waited over five days" in t for t in self.texts(w)), 1)
        self.read(w, yes())
        self.assertEqual(w.store.one("SELECT state FROM job")["state"], "done")
        self.assertEqual(w.store.buy("EXMP")["state"], "confirmed")

    def test_dead_worker_loses_the_job(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.assertIsNotNone(w.store.take_job("one"))
        self.assertIsNone(w.store.take_job("two"))
        w.at += timedelta(minutes=41)
        self.assertEqual(w.store.take_job("two")["tries"], 2)

    def test_reader_command_that_fails_is_nobody(self):
        r = [{"name": "a", "command": ["false"]}, {"name": "b", "command": ["not-a-program"]}]
        with self.assertRaises(reader.NoReader):
            reader.ask(r, "x")

    def test_second_reader_takes_over(self):
        out = subprocess.CompletedProcess([], 0, stdout="Sure!\n" + json.dumps(GOOD), stderr="")
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="usage limit reached")
        who, a = reader.ask([{"name": "a", "command": ["a"]}, {"name": "b", "command": ["b"]}], "x",
                            run=mock.Mock(side_effect=[bad, out]))
        self.assertEqual((who, a["verdict"]), ("b", "agree"))


class Answers(Case):
    def ready(self, **kw):
        w = self.world(**kw)
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        return w

    def test_step_with_a_real_quote_counts(self):
        w = self.ready()
        before = w.store.buy("EXMP")["raw"]
        self.read(w, yes({**GOOD, "new_steps": [{"name": "refund of duties", "millions": -40, "kind": "one-off", "quarter_end": "2026-12-31",
                                                 "quote": "a one-time refund of duties of $40 million"}]}))
        c = w.store.company("EXMP")
        self.assertEqual(c["review"]["adjustments"][0]["name"], "refund of duties")
        self.assertLess(w.store.buy("EXMP")["raw"], before)

    def test_invented_quote_is_dropped(self):
        w = self.ready()
        self.read(w, yes({**GOOD, "new_steps": [{"name": "windfall", "millions": 400, "kind": "every-year", "quote": "we will earn far more"}]}))
        self.assertEqual(w.store.company("EXMP")["review"]["adjustments"], [])
        for _ in range(4):                               # asked again twice, then it is the owner's
            w.at += timedelta(hours=1)
            self.read(w, yes({**GOOD, "new_steps": [{"name": "windfall", "millions": 400, "kind": "every-year", "quote": "we will earn far more"}]}))
        job = w.store.one("SELECT * FROM job")
        self.assertEqual((job["state"], w.store.buy("EXMP")["state"]), ("owner", "provisional"))
        self.assertIn("I can't find there word for word", self.texts(w)[-1])

    def test_too_large_a_step_goes_to_the_owner(self):
        w = self.ready()
        w.words = "In December the Company received a payment of $700 million for a patent."
        before = w.store.buy("EXMP")["new"]
        self.read(w, yes({**GOOD, "new_steps": [{"name": "refund", "millions": 700, "kind": "every-year",
                                                 "quote": "a payment of $700 million for a patent"}]}))
        self.assertEqual(w.store.buy("EXMP")["new"], before)
        self.assertIn("too big a step", self.texts(w)[-1])
        self.assertEqual(reader.accept(w.store, w.cfg, "EXMP", "the owner"), "firm")
        self.assertGreater(w.store.buy("EXMP")["new"], before * 1.5)
        self.assertEqual(reader.accept(w.store, w.cfg, "EXMP", "the owner"), "nothing waits for EXMP")

    def test_unsure_changes_nothing(self):
        w = self.ready()
        before = w.store.buy("EXMP")["new"]
        self.read(w, yes({**GOOD, "verdict": "unsure", "why": "A sale of a division is mixed in."}))
        self.assertEqual((w.store.buy("EXMP")["new"], w.store.buy("EXMP")["state"]), (before, "provisional"))

    def test_nonsense_answer_goes_back_in_the_queue(self):
        w = self.ready()
        self.read(w, yes({"verdict": "BUY NOW"}))
        self.assertEqual(w.store.one("SELECT state FROM job")["state"], "waiting")

    def test_firm_review_reproduces_its_own_price(self):
        w = self.ready()
        self.read(w, yes())
        b = w.store.buy("EXMP")
        c = w.store.company("EXMP")
        x, p, *_ = watch.work_out(w.store, w.cfg, c, b["accession"], floor=c["review"]["floor"], confirmed=True)
        self.assertEqual(p.buy, b["new"])
        self.assertAlmostEqual(p.raw, b["raw"], 2)

    def test_steps_do_not_count_twice_over_two_reports(self):
        w = self.world(growth=0)
        self.add(w, review={**w.company()["review"], "start": 8.0})
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes({**GOOD, "new_steps": [{"name": "refund", "millions": -40, "kind": "every-year",
                                                 "quote": "a one-time refund of duties of $40 million"}]}))
        self.assertAlmostEqual(w.store.company("EXMP")["review"]["start"], 7.6, 2)
        w.go("2027-05-20")
        self.look(w)
        self.read(w, yes())
        self.assertAlmostEqual(w.store.company("EXMP")["review"]["start"], 7.6, 2)


class Prices(Case):
    def quote(self, w, day, close):
        w.go(day)
        w.closes.setdefault("EXMP", {})[day] = close
        watch.look_at_prices(w.store, w.cfg, w.source())

    def test_reached_is_said_once_until_it_leaves(self):
        w = self.world()
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        for d, k in (("2026-11-23", 1.2), ("2026-11-24", .99), ("2026-11-25", .97), ("2026-11-26", 1.01), ("2026-11-27", .98)):
            self.quote(w, d, buy * k)
        self.assertEqual(len(self.texts(w)), 1)
        self.quote(w, "2026-11-30", buy * 1.05)
        self.quote(w, "2026-12-01", buy)
        self.assertEqual(len(self.texts(w)), 2)

    def test_dividend_the_price_leaves_out(self):
        w = self.world()
        self.add(w, events=[{"date": "2026-11-27", "kind": "dividend", "amount": 10}])
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy + 9)            # nine above, ten of it is the dividend
        self.assertEqual(len(self.texts(w)), 1)
        self.assertIn("dividend", self.texts(w)[0])

    def test_split(self):
        w = self.world()
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.5)
        w.split_list.append(("EXMP", "2026-11-25", 2.0))
        self.quote(w, "2026-11-25", buy * .75)
        self.assertEqual(w.store.buy("EXMP")["new"], buy / 2)
        self.assertEqual(len(self.texts(w)), 1)
        self.quote(w, "2026-11-26", buy * .75)
        self.assertEqual(len(self.texts(w)), 1)
        # the next report counts shares the new way, and the price stays in the same place
        w.shares = 200e6
        w.go("2027-02-25")
        self.look(w)
        self.assertIsNone(w.store.held("EXMP"))
        self.assertAlmostEqual(w.store.buy("EXMP")["new"], buy / 2 * 1.02, delta=1.5)

    def test_unknown_split_is_not_a_bargain(self):
        w = self.world()
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.5)
        self.quote(w, "2026-11-25", buy * .5)
        self.assertIn("I found no split on record", self.texts(w)[0])
        self.quote(w, "2026-11-26", buy * .49)
        self.assertEqual(len(self.texts(w)), 1)          # said once, with the warning
        w.split_list.append(("EXMP", "2026-11-25", 3.0))
        self.quote(w, "2026-11-27", buy * .5)
        self.assertAlmostEqual(w.store.buy("EXMP")["new"], buy / 3, 1)
        self.assertIn("split its shares", self.texts(w)[-1])

    def test_old_quote_is_not_a_price(self):
        w = self.world()
        self.add(w)
        w.closes["EXMP"] = {"2026-11-02": 1.0}
        watch.look_at_prices(w.store, w.cfg, w.source())
        self.assertEqual(self.texts(w), [])
        self.assertIn("EXMP", w.store.one("SELECT note FROM step WHERE name='prices'")["note"])


class Rates(Case):
    def test_small_moves_do_nothing_a_quarter_point_counts(self):
        w = self.world()
        self.add(w, cases={**w.company()["cases"], "low": {"g1": 0, "g2": 0, "forever": 0, "lost": .5}})
        self.assertEqual(json.loads(w.store.buy("EXMP")["body"])["set_by"], "low case")
        first = w.store.buy("EXMP")["new"]
        for pct, moves in ((4.6, 0), (4.9, 1)):
            w.at += timedelta(days=60)
            for i in range(40):
                w.store.run("INSERT OR REPLACE INTO rate VALUES('treasury_10y',?,?,'t')", (w.at.date() - timedelta(days=i)).isoformat(), pct)
            with mock.patch("pricetopay.rates.fetch", return_value=0):
                _, changed = watch.look_at_rates(w.store, w.cfg, None)
            self.assertEqual(len(changed), moves)
        self.assertLess(w.store.buy("EXMP")["new"], first)


SCALE = {"margin_by_points": [[0, .6], [40, .4], [80, .1], [100, 0]], "move_up": {"points": 80, "all_must": True, "reports_in_a_row": 2},
         "move_down": {"points": 60, "or_must_lost": True, "reports_in_a_row": 1}}


class Goals(Case):
    def setup(self):
        w = self.world(growth=.02)
        goal = {"id": "margin", "say": "Keep 60 cents of each sales dollar", "kind": "number", "metric": "gross_margin", "over": "quarter",
                "op": ">=", "value": .60, "times": 2, "must": True, "points": 45, "lost_when": {"op": "<", "value": .57, "times": 1}}
        from datetime import date
        for y, m, d in ((2026, 12, 31), (2027, 3, 31), (2027, 6, 30), (2027, 9, 30)):
            w.q[date(y, m, d)]["cost"] = w.q[date(y, m, d)]["sales"] * .38
        w.q[date(2027, 12, 31)]["cost"] = w.q[date(2027, 12, 31)]["sales"] * .50
        self.add(w, SCALE, status="becoming", margin={"rule": "scale"}, base_points=40, goals=[goal])
        return w

    def test_moves_up_and_back_by_itself(self):
        w = self.setup()
        seen = []
        for at in ("2027-02-25", "2027-05-20", "2027-08-20", "2027-11-20", "2028-02-25"):
            w.go(at)
            self.look(w, SCALE)
            self.read(w, yes(), SCALE)
            c = w.store.company("EXMP")
            seen.append((c["status"], goals.points(w.store, c), round(json.loads(w.store.buy("EXMP")["body"])["margin"], 2)))
        self.assertEqual([s[0] for s in seen], ["becoming", "becoming", "great", "great", "becoming"])
        self.assertEqual([s[1] for s in seen], [40, 85, 85, 85, 40])
        self.assertEqual(seen[0][2], .4)
        self.assertAlmostEqual(seen[1][2], .08, 1)
        said = "\n".join(self.texts(w))
        for x in ("Goal met", "now counts as a great business", "Goal lost again", "back among"):
            self.assertIn(x, said)

    def test_smaller_margin_waits_for_a_reader_a_bigger_one_does_not(self):
        w = self.setup()
        margins = []
        for at in ("2027-02-25", "2027-05-20", "2027-08-20", "2027-11-20", "2028-02-25"):
            w.go(at)
            self.look(w, SCALE)
            margins.append(round(json.loads(w.store.buy("EXMP")["body"])["margin"], 2))
            if at == "2027-11-20":
                self.read(w, yes(), SCALE)          # all four, oldest first
                self.assertEqual(w.store.one("SELECT count(*) n FROM job WHERE state='waiting'")["n"], 1)
                self.read(w, yes(), SCALE)
                self.assertAlmostEqual(json.loads(w.store.buy("EXMP")["body"])["margin"], .075, 3)
        self.assertEqual(margins, [.4, .4, .4, .4, .4])
        self.assertIn("The smaller margin counts once the report has been read", "\n".join(self.texts(w)))

    def test_goal_in_a_held_report_counts_after_reading(self):
        w = self.setup()
        from datetime import date
        w.q[date(2027, 3, 31)]["cfo"] *= .3
        for at in ("2027-02-25", "2027-05-20"):
            w.go(at)
            self.look(w, SCALE)
        self.assertIsNotNone(w.store.held("EXMP"))
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 40)
        for _ in range(2):
            self.read(w, yes(), SCALE)
        self.assertEqual(goals.points(w.store, w.store.company("EXMP")), 85)

    def test_metrics_against_hand_sums(self):
        w = self.world(growth=.02)
        self.add(w)
        b = watch.book(w.store, w.store.company("EXMP"))
        v = lambda m, o="ttm": goals.value_of(b, m, o)
        self.assertAlmostEqual(v("gross_margin"), .55, 6)
        self.assertAlmostEqual(v("gross_margin", "quarter"), .55, 6)
        self.assertAlmostEqual(v("operating_margin"), .25, 6)
        self.assertAlmostEqual(v("fcf_margin"), .20, 6)
        self.assertAlmostEqual(v("sales_growth"), 1.02 ** 4 - 1, 5)
        self.assertAlmostEqual(v("net_debt_to_fcf"), -200e6 / (b.twelve("sales").value * .2), 6)
        self.assertAlmostEqual(v("fcf_per_share_growth"), 1.02 ** 4 - 1, 5)
        self.assertAlmostEqual(v("return_on_capital"), b.twelve("operating_profit").value * .8 / 1.8e9, 5)

    def test_scale_line(self):
        self.assertAlmostEqual(models.on_scale(SCALE["margin_by_points"], 60), .25)
        self.assertEqual([models.on_scale(SCALE["margin_by_points"], p) for p in (-5, 0, 100, 140)], [.6, .6, 0, 0])


class Examples(Case):
    def test_example_company_and_scale_fit_the_program(self):
        w = self.world()
        here = Path(__file__).parent.parent / "examples"
        scale = json.loads((here / "scale.json").read_text())
        p = watch.add_company(w.store, w.cfg, None, json.loads((here / "companies/EXMP.json").read_text()), scale)
        self.assertGreater(p.buy, 0)
        (w.dir / "copy.toml").write_text((here / "config.toml").read_text())
        self.assertEqual(config.load(w.dir / "copy.toml")["prices"]["file"], str((w.dir / "prices.csv").resolve()))

    def test_older_file_does_not_undo_what_the_watch_learned(self):
        w = self.world()
        c = self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        with self.assertRaises(watch.Refused):
            watch.add_company(w.store, w.cfg, None, c)


class Backup(Case):
    def test_copies_and_private_git(self):
        w = self.world()
        self.add(w)
        far = w.dir / "far.git"

        def git(*a, at=None):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(at or w.dir), *a],
                                  check=True, capture_output=True, text=True).stdout
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(far)], check=True)
        git("init", "-q", "-b", "main")
        git("config", "user.name", "t")
        git("config", "user.email", "t@example.invalid")
        (w.dir / "config.toml").write_text("")
        git("add", "config.toml")
        git("commit", "-qm", "x")
        git("remote", "add", "origin", str(far))
        git("push", "-qu", "origin", "main")
        w.cfg["backup"] = {"git": True}
        self.assertEqual(cli.cmd_backup(w.cfg, w.store, None), 0)
        w.at += timedelta(days=1)
        self.assertEqual(cli.cmd_backup(w.cfg, w.store, None), 0)
        names = git("ls-tree", "-r", "--name-only", "main", at=far)
        self.assertIn("data/export/companies/EXMP.json", names)
        self.assertNotIn("watch", names)
        self.assertEqual(len(list((w.cfg["data"] / "copies").glob("*.db"))), 2)


class Messages(Case):
    def test_nothing_at_night_and_nothing_lost(self):
        w = self.world()
        w.store.say("a", "hello")
        w.at = w.at.replace(hour=22)
        self.assertEqual(messages.send_waiting(w.store, w.cfg, w.send), (0, 1))
        w.at = w.at.replace(hour=9) + timedelta(days=1)

        def broken(t):
            raise OSError
        self.assertEqual(messages.send_waiting(w.store, w.cfg, broken), (0, 1))
        self.assertEqual(messages.send_waiting(w.store, w.cfg, w.send), (1, 0))
        self.assertEqual(messages.send_waiting(w.store, w.cfg, w.send), (0, 0))
        self.assertEqual(w.said, ["hello\n\nA calculation, not advice."])
        self.assertFalse(w.store.say("a", "hello"))

    def test_health_speaks_once_and_says_when_it_is_well_again(self):
        w = self.world()
        w.cfg["messages"] = {"to": "print"}
        for n in ("prices", "reports", "rates"):
            w.store.tried(n, True)
        self.assertEqual(cli.health(w.cfg, w.store), [])
        w.at += timedelta(days=6)
        with mock.patch("pricetopay.messages.sender", return_value=w.send):
            for _ in range(3):
                cli.cmd_health(w.cfg, w.store, None)
            self.assertEqual(len(w.said), 1)
            for n in ("prices", "reports", "rates"):
                w.store.tried(n, True)
            cli.cmd_health(w.cfg, w.store, None)
        self.assertTrue(w.said[-1].startswith("The price watch works again."))


if __name__ == "__main__":
    unittest.main()
