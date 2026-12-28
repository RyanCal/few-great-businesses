"""Faults that a reviewer found by attacking the first version. Each has its test here, so that none comes back."""
import json
import subprocess
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from pricetopay import checks, cli, config, goals, messages, models, quotes, reader, watch
from pricetopay.sec import Fact, Filing
from tests.test_watch import GOOD, Case, nobody, yes

REFUND = {"name": "refund of duties", "millions": -40, "kind": "one-off", "quarter_end": "2026-12-31", "quote": "a one-time refund of duties of $40 million"}


class Splits(Case):
    def quote(self, w, day, close):
        w.go(day)
        w.closes.setdefault("EXMP", {})[day] = close
        watch.look_at_prices(w.store, w.cfg, w.source())

    def test_split_on_the_day_the_report_was_read(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        buy = w.store.buy("EXMP")["new"]
        w.split_list.append(("EXMP", "2027-02-25", 2.0))
        self.quote(w, "2027-02-26", buy * .7)
        self.assertAlmostEqual(w.store.buy("EXMP")["new"], buy / 2)
        self.assertNotIn("at or below", "\n".join(self.texts(w)))

    def test_split_after_a_long_silence(self):
        w = self.world()
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.4)
        w.split_list.append(("EXMP", "2026-11-30", 2.0))
        self.quote(w, "2026-12-20", buy * .7)
        self.assertAlmostEqual(w.store.buy("EXMP")["new"], buy / 2)

    def test_split_the_file_already_knows(self):
        w = self.world()
        self.add(w)
        w.split_list.append(("EXMP", "2026-10-01", 2.0))
        buy = w.store.buy("EXMP")["new"]
        self.quote(w, "2026-11-24", buy * 1.4)
        self.assertEqual(w.store.buy("EXMP")["new"], buy)

    def test_held_stays_held_through_a_split(self):
        w = self.world()
        w.q[date(2026, 12, 31)]["cfo"] *= .1
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        w.split_list.append(("EXMP", "2027-02-26", 2.0))
        self.quote(w, "2027-02-26", 500)
        self.assertIsNotNone(w.store.held("EXMP"))

    def test_heavy_investor_and_broker_go_into_new_shares(self):
        c = {"review": {"start": 8.0, "net": 2.0}, "heavy": {"shares": 7.4, "market_base": 12.0}, "broker": {"required_capital": 6.0},
             "goals": [{"metric": "fcf_per_share", "value": 4.0, "lost_when": {"value": 3.0}}]}
        models.split_review(c, 4)
        self.assertEqual((c["review"]["start"], c["review"]["net"], c["heavy"]["shares"], c["heavy"]["market_base"], c["broker"]["required_capital"],
                          c["goals"][0]["value"], c["goals"][0]["lost_when"]["value"]), (2, .5, 29.6, 3, 1.5, 1, .75))

    def test_split_event_in_a_file_from_before_it(self):
        w = self.world()
        a = self.add(w)
        buy = w.store.buy("EXMP")["raw"]
        b = {**w.company(), "events": [{"date": "2026-11-10", "kind": "split", "ratio": 2}]}
        w2 = self.world()
        w2.shares = w.shares
        watch.add_company(w2.store, w2.cfg, None, b)
        self.assertAlmostEqual(w2.store.buy("EXMP")["raw"], buy / 2, 3)
        self.assertEqual(a["ticker"], "EXMP")


class Corrections(Case):
    def correct(self, w, period_end, filed, change):
        f = w.filing(period_end)
        g = Filing(f.cik, f.accession[:-6] + "999999", f.form + "/A", f.period_end, filed, filed + "T21:05:00.000Z", "a.htm")
        w.extra.append(g)
        w.over[g.accession] = change
        return g

    @staticmethod
    def less_cash(facts):
        return [Fact(f.tag, f.start, f.end, f.value * .92 if f.tag.endswith("OperatingActivities") and f.end == "2026-12-31" else f.value, f.unit)
                for f in facts]

    def test_treasury_move_keeps_the_corrected_figure(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        first = w.store.buy("EXMP")["raw"]
        self.correct(w, "2026-12-31", "2027-03-10", self.less_cash)
        w.go("2027-03-11")
        self.look(w)
        self.read(w, yes())
        fixed = w.store.buy("EXMP")
        self.assertLess(fixed["raw"], first * .95)
        for i in range(60):
            w.store.run("INSERT OR REPLACE INTO rate VALUES('treasury_10y',?,4.9,'t')", (w.at.date() - timedelta(days=i)).isoformat())
        with mock.patch("pricetopay.rates.fetch", return_value=0):
            watch.look_at_rates(w.store, w.cfg, None)
        self.assertAlmostEqual(w.store.buy("EXMP")["raw"], fixed["raw"], 1)

    def test_correction_of_an_older_report_reaches_the_newest_price(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        self.look(w)
        for _ in range(2):
            self.read(w, yes())
        before = w.store.buy("EXMP")
        self.correct(w, "2026-12-31", "2027-06-01", lambda fs: [Fact(f.tag, f.start, f.end, f.value * .9 if f.tag.endswith("OperatingActivities")
                                                                     and f.end == "2026-12-31" else f.value, f.unit) for f in fs])
        w.go("2027-06-02")
        self.look(w)
        held = w.store.held("EXMP")
        self.assertIn("corrected its report", held["note"])
        self.assertEqual(w.store.buy("EXMP")["new"], before["new"])
        self.read(w, yes())
        after = w.store.buy("EXMP")
        self.assertEqual(after["state"], "confirmed")
        self.assertAlmostEqual(after["raw"] / before["raw"], .89, 1)
        self.assertLess(after["raw"], before["raw"] * .93)
        w.go("2027-08-20")                               # and the next report doesn't count the correction twice
        self.look(w)
        self.assertAlmostEqual(w.store.buy("EXMP")["raw"] / after["raw"], 1.02, 1)

    def test_own_review_of_a_newer_report_is_not_undone(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)                                     # the 10-K waits for a reader
        w.go("2027-05-20")
        self.look(w)
        mine = w.company("2027-03-31", review={**w.company("2027-03-31")["review"], "start": 7.0, "date": "2027-05-21"})
        w.go("2027-05-21")
        watch.add_company(w.store, w.cfg, None, mine)
        price = w.store.buy("EXMP")["new"]
        self.assertEqual(w.store.one("SELECT count(*) n FROM job WHERE state!='done'")["n"], 0)
        self.read(w, yes({**GOOD, "new_steps": [REFUND]}))
        self.assertEqual((w.store.buy("EXMP")["new"], w.store.company("EXMP")["review"]["start"]), (price, 7.0))

    def test_going_back_to_an_older_file_brings_the_newer_reports_back(self):
        w = self.world()
        c = w.company()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        watch.add_company(w.store, w.cfg, None, c, back=True)
        self.look(w)
        self.assertEqual(json.loads(w.store.buy("EXMP")["body"])["period_end"], "2026-12-31")
        self.assertEqual(w.store.one("SELECT count(*) n FROM job WHERE state='waiting'")["n"], 1)

    def test_late_listed_report_is_not_filed_away(self):
        w = self.world()
        self.add(w)
        w.go("2027-05-20")
        f = w.filing("2026-12-31")
        real = w.listing
        with mock.patch("pricetopay.sec.listing", lambda *a, **k: [x for x in real(*a, **k) if x.accession != f.accession]):
            self.look(w)
        self.look(w)
        self.assertIsNotNone(w.store.one("SELECT 1 FROM job WHERE key=?", "read:" + f.accession))
        self.assertIn("came in late", "\n".join(self.texts(w)))


class Once(Case):
    def ready(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        return w

    def test_an_answer_counts_once(self):
        w = self.ready()
        job = w.store.one("SELECT * FROM job")
        a, _ = reader.check_answer({**GOOD, "new_steps": [REFUND]}, w.words, json.loads(job["body"]))
        self.assertEqual(reader.apply(w.store, w.cfg, job["id"], "me", a, []), "firm")
        price = w.store.buy("EXMP")["raw"]
        for _ in range(2):
            self.assertEqual(reader.apply(w.store, w.cfg, job["id"], "me", a, []), "settled before")
        self.assertEqual(w.store.buy("EXMP")["raw"], price)

    def test_a_person_answers_while_the_ai_reads(self):
        w = self.ready()
        job = w.store.one("SELECT * FROM job")
        a, _ = reader.check_answer({**GOOD, "new_steps": [REFUND]}, w.words, json.loads(job["body"]))

        def slow(readers, prompt):
            reader.apply(w.store, w.cfg, job["id"], "me", a, [])
            return "ai", {**GOOD, "new_steps": [REFUND]}
        self.read(w, slow)
        self.assertEqual(len(w.store.company("EXMP")["review"]["adjustments"]), 1)

    def test_answers_nobody_can_use_do_not_block_the_queue(self):
        w = self.ready()
        w.go("2027-05-20")
        self.look(w)
        asked = []
        first = w.store.one("SELECT ticker,body FROM job ORDER BY id LIMIT 1")
        bad = [{"quarter_end": "2026-06-31"}, {"millions": float("inf")}, {"millions": 1e300}, {"millions": "40"}]

        def ask(readers, prompt):
            asked.append(prompt)
            if json.loads(first["body"])["report"]["accession"] in prompt:
                return "ai", {**GOOD, "new_steps": [{**REFUND, **bad[len(asked) % len(bad)]}]}
            return "ai", GOOD
        for _ in range(60):
            self.read(w, ask)
            w.at += timedelta(hours=1)
        self.assertEqual([r["state"] for r in w.store.all("SELECT state FROM job ORDER BY id")], ["owner", "done"])
        self.assertLess(len(asked), 10)

    def test_broken_characters_do_no_harm(self):
        w = self.ready()
        self.read(w, yes({**GOOD, "summary": "fine \ud83d", "new_steps": [{**REFUND, "name": "refund \ud83d"}]}))
        self.assertEqual(w.store.one("SELECT state FROM job")["state"], "done")
        messages.send_waiting(w.store, w.cfg, w.send)

    def test_run_and_read_at_the_same_moment(self):
        """The reader's change is in before the report's: the report has to build on it."""
        w = self.ready()
        w.go("2027-05-20")
        real, hit = watch.process_filing, []

        def between(store, cfg, accession, scale=None):
            if not hit:
                hit.append(1)
                self.read(w, yes({**GOOD, "new_steps": [REFUND]}))
            return real(store, cfg, accession, scale)
        with mock.patch.object(watch, "process_filing", between):
            self.look(w)
        self.assertEqual(w.store.company("EXMP")["review"]["adjustments"][0]["name"], "refund of duties")
        self.assertIn("refund of duties", w.store.buy("EXMP")["body"])


class Vanished(Case):
    def held_after(self, change, before=None):
        w = self.world()
        if before:
            before(w)
        w.over[w.filing("2026-12-31").accession] = change
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        h = w.store.held("EXMP")
        return h["note"] if h else ""

    def test_debt_under_another_name(self):
        def owes(w):
            w.debt = 2000e6
        self.assertIn("debt long was 2,000 million", self.held_after(lambda fs: [f for f in fs if "LongTermDebt" not in f.tag], owes))

    def test_profit_gone(self):
        self.assertIn("profit isn't in the new report", self.held_after(
            lambda fs: [f for f in fs if "OperatingIncomeLoss" not in f.tag and "BeforeIncomeTaxes" not in f.tag]))

    def test_other_money(self):
        self.assertIn("missing or unclear", self.held_after(
            lambda fs: [Fact(f.tag, f.start, f.end, f.value, "EUR" if f.unit == "USD" else f.unit) for f in fs]))


class Reader(Case):
    def test_warning_without_a_quote_reaches_the_owner(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        for _ in range(3):
            self.read(w, yes({**GOOD, "alarms": [{"say": "The auditor resigned.", "quote": "the auditor has resigned in protest"}]}))
            w.at += timedelta(hours=2)
        self.assertEqual(w.store.buy("EXMP")["state"], "provisional")
        self.assertIn("The auditor resigned", self.texts(w)[-1])

    def test_quote_has_to_hold_the_amount(self):
        for quote, millions, ok in (("a one-time refund of duties of $40 million", -40, 1), ("a one-time refund of duties of $40 million", -31, 1),
                                    ("a one-time refund of duties of $40 million", -90, 0), ("Nothing else was unusual", -90, 0),
                                    ("in fiscal 2026 the Company", 2026, 0), ("(1,234) (980)", 1.234, 1), ("$2.1 billion", 2100, 1)):
            self.assertEqual(reader.fits(quote, millions), bool(ok), (quote, millions))

    def test_changing_an_old_step_needs_a_quote(self):
        body = {"earlier_review": {"steps": [{"name": "a"}]}, "questions": []}
        for s in ({"name": "a", "do": "drop"}, {"name": "a", "do": "change", "millions": 5}, {"name": "b", "do": "keep"}):
            self.assertTrue(reader.check_answer({**GOOD, "old_steps": [s]}, "words", body)[1], s)

    def test_what_a_reader_prints_stays_on_the_machine(self):
        w = self.world()
        self.add(w)
        w.go("2027-02-25")
        self.look(w)
        with mock.patch.object(reader, "ask", side_effect=reader.NoReader("a: exit 1 key=SECRET-123")):
            reader.read_waiting(w.store, w.cfg, w, None, ask=reader.ask)
        cli.export(w.cfg, w.store)
        for p in (w.cfg["data"] / "export").rglob("*.*"):
            self.assertNotIn("SECRET-123", p.read_text(), p)

    def test_insurer_keeps_its_own_funds_steps(self):
        c = {"review": {"filing": {}, "adjustments": []}}
        s = reader._steps_after({**c, "review": {"adjustments": [{"name": "x", "millions": -10, "kind": "every-year"},
                                                                 {"name": "y", "millions": 5, "kind": "until-next-report"}]}},
                                {"old_steps": [], "new_steps": []}, {}, 1.1)
        self.assertEqual([(x["name"], x["millions"]) for x in s], [("x", -11.0)])


class Alone(Case):
    def test_one_company_in_trouble_stays_alone(self):
        w = self.world()
        self.add(w)
        w.store.save_company({**w.company(), "ticker": "AAA", "cik": 5})
        real = w.listing

        def listing(net, cik, *a, **k):
            if cik == 5:
                raise ZeroDivisionError("odd")
            return real(net, cik, *a, **k)
        w.go("2027-02-25")
        with mock.patch("pricetopay.sec.listing", listing):
            n, trouble = self.look(w)
        self.assertEqual((n, len(trouble)), (1, 1))
        w.at += timedelta(days=3)
        with mock.patch("pricetopay.sec.listing", listing):
            self.look(w)
        self.assertTrue(any("AAA" in t and "EXMP" not in t for t in cli.health(w.cfg, w.store)))

    def test_missing_ticker_does_not_hide_a_full_stop(self):
        w = self.world()
        self.add(w)
        w.store.save_company({**w.company(), "ticker": "AAA"})
        w.closes["EXMP"] = {"2026-11-20": 500.0}
        watch.look_at_prices(w.store, w.cfg, w.source())
        self.assertTrue(any(t.startswith("share prices for AAA") for t in cli.health(w.cfg, w.store)))
        w.at += timedelta(days=6)
        self.assertTrue(any(t.startswith("share prices: nothing") for t in cli.health(w.cfg, w.store)))


class Sending(Case):
    def test_one_sender_at_a_time(self):
        w = self.world()
        w.store.say("a", "hello")
        inner = []

        def send(text):
            inner.append(messages.send_waiting(w.store, w.cfg, w.send))
            w.send(text)
        messages.send_waiting(w.store, w.cfg, send)
        self.assertEqual((len(w.said), inner), (1, [(0, 1)]))

    def test_refused_message_does_not_block_the_next(self):
        w = self.world()
        w.store.say("a", "bad")
        w.store.say("b", "good")

        def send(text):
            if "bad" in text:
                e = OSError("refused")
                e.code = 400
                raise e
            w.send(text)
        self.assertEqual(messages.send_waiting(w.store, w.cfg, send), (1, 1))


class Goals(Case):
    def test_a_report_and_its_correction_are_one_period(self):
        w = self.world()
        self.add(w)
        g = {"id": "x", "kind": "number", "op": ">=", "value": 1, "times": 2}
        c = {"ticker": "EXMP"}
        for acc, end, v, note in (("a", "2026-12-31", 2, None), ("b", "2026-12-31", 2, None)):
            w.store.run("INSERT INTO goal VALUES('EXMP','x',?,?,?,1,?)", acc, end, v, note)
        self.assertEqual(goals.state_of(w.store, c, g)[0], "open")
        w.store.run("INSERT INTO goal VALUES('EXMP','x','c','2027-03-31',0,0,'waits for a reader')")
        w.store.run("INSERT INTO goal VALUES('EXMP','x','d','2027-06-30',2,1,NULL)")
        self.assertEqual(goals.state_of(w.store, c, g)[0], "open")          # one held in between breaks the row

    def test_three_years_are_three_years(self):
        w = self.world(at="2026-11-20")
        self.add(w, goals=[{"id": "g", "say": "s", "kind": "number", "metric": "sales_growth_3y", "op": ">=", "value": .5}])
        b = watch.book(w.store, w.store.company("EXMP"))
        self.assertAlmostEqual(goals.value_of(b, "sales_growth_3y"), 1.02 ** 4 - 1, 5)


class Files(Case):
    def test_mistakes_are_named(self):
        w = self.world()
        good = w.company()
        for change, word in (({"status": "Great"}, "status"), ({"cik": "5"}, "cik"), ({"round_to": 0}, "round_to"),
                             ({"cases": {**good["cases"], "low": {"g1": 7, "g2": 0, "forever": 0}}}, "7% is 0.07"),
                             ({"goals": [{"id": "a", "say": "s", "kind": "number", "metric": "gros_margin", "op": ">=", "value": 1}]}, "gros_margin"),
                             ({"margin": {"rule": "scale"}}, "scale.json"), ({"events": [{"kind": "divdend"}]}, "event")):
            with self.assertRaises(watch.Refused) as e:
                watch.add_company(w.store, w.cfg, None, {**w.company(), **change})
            self.assertIn(word, str(e.exception))

    def test_settings_mistakes_are_named(self):
        w = self.world()
        for text, word in (('[limits]\nstart = 15', "15% is 0.15"), ('[messages]\nto = "Telegram"', "telegram"), ('quite = ["1", "2"]', "quite"),
                           ('[prices]\nsorce = "file"', "prices.sorce"), ('timezone = "Berlin"', "Europe/Berlin")):
            (w.dir / "c.toml").write_text(text)
            with self.assertRaises(checks.Mistake) as e:
                config.load(w.dir / "c.toml")
            self.assertIn(word, str(e.exception))

    def test_exported_file_can_come_back(self):
        w = self.world()
        self.add(w, published={"buy": w_buy(w), "date": "2026-11-20"})
        w.go("2027-02-25")
        self.look(w)
        self.read(w, yes())
        buy = w.store.buy("EXMP")["new"]
        cli.export(w.cfg, w.store)
        c = json.loads((w.cfg["data"] / "export/companies/EXMP.json").read_text())
        self.assertEqual(watch.add_company(w.store, w.cfg, None, c).buy, buy)

    def test_timer_files_survive_a_space_in_the_path(self):
        w = self.world()
        home, odd = w.dir / "ho me", w.dir / "my folder"
        (home / "bin").mkdir(parents=True)
        odd.mkdir()
        (odd / "config.toml").write_text("")
        for tool in ("systemctl", "loginctl"):
            (home / "bin" / tool).write_text("#!/bin/sh\nexit 0\n")
            (home / "bin" / tool).chmod(0o755)
        here = Path(__file__).parent.parent
        r = subprocess.run(["bash", str(here / "ops/install.sh"), str(odd / "config.toml")], capture_output=True, text=True,
                           env={"HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        unit = (home / ".config/systemd/user/price-to-pay-run.service").read_text()
        self.assertIn(f'"{odd}/config.toml"', unit)


def w_buy(w):
    c = w.company()
    from pricetopay.worth import price
    return price({"start": c["review"]["start"], "net": c["review"]["net"]}, c["cases"], rate=.09, floor=c["review"]["floor"], step=1).buy


class Keys(unittest.TestCase):
    def test_keys_do_not_follow_a_redirect_elsewhere(self):
        import http.server
        import threading

        from pricetopay.net import Net, Offline
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.server.server_port, dict(self.headers)))
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{b.server_port}/x")
                self.end_headers()

            def log_message(self, *a):
                pass
        a, b = (http.server.HTTPServer(("127.0.0.1", 0), H) for _ in range(2))
        for s in (a, b):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        with mock.patch.dict("os.environ", {"no_proxy": "*"}):
            self.assertRaises(Offline, Net("t", tries=1).get, f"http://127.0.0.1:{a.server_port}/", {"APCA-API-SECRET-KEY": "x"})
        self.assertEqual({p for p, _ in seen}, {a.server_port})
        a.shutdown()
        b.shutdown()


if __name__ == "__main__":
    unittest.main()
