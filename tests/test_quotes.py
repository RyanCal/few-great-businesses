"""Two sources for share prices, and a source that is a program of its own."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pricetopay import checks, cli, config, quotes, watch
from pricetopay.net import Offline
from tests.test_watch import Case

NOW = datetime(2026, 12, 28, 16, tzinfo=timezone.utc)


class Fake:
    def __init__(self, name, closes, splits=()):
        self.name, self.c, self.s = name, closes, splits

    def closes(self, tickers, days=12, now=None):
        if isinstance(self.c, Exception):
            raise self.c
        return {t: dict(v) for t, v in self.c.items() if t in tickers}

    def splits(self, tickers, since, until):
        if isinstance(self.s, Exception):
            raise self.s
        return list(self.s)


def two(a, b, sa=(), sb=()):
    return quotes.Two(Fake("One", a, sa), Fake("Other", b, sb), .03)


class TwoSources(Case):
    def test_both_say_the_same(self):
        s = two({"QFEN": {"2026-12-28": 547.9}}, {"QFEN": {"2026-12-24": 547.41, "2026-12-28": 548.2}})
        self.assertEqual(s.closes(["QFEN"]), {"QFEN": {"2026-12-24": 547.41, "2026-12-28": 547.9}})
        self.assertEqual((s.took, s.odd), ({"QFEN": "One"}, {}))

    def test_they_differ(self):
        s = two({"QFEN": {"2026-12-28": 54.79}, "OSTR": {"2026-12-28": 685}}, {"QFEN": {"2026-12-28": 548.2}, "OSTR": {"2026-12-28": 686}})
        self.assertEqual(s.closes(["QFEN", "OSTR"]), {"OSTR": {"2026-12-28": 685}})
        self.assertEqual(s.odd, {"QFEN": "One says 54.79 and Other 548.2 for 2026-12-28"})

    def test_one_is_silent_old_or_without_the_share(self):
        s = two(Offline("no answer"), {"QFEN": {"2026-12-28": 548.2}})
        self.assertEqual(s.closes(["QFEN"]), {"QFEN": {"2026-12-28": 548.2}})
        self.assertEqual((s.took["QFEN"], s.state), ("Other", {"One": "Offline: no answer", "Other": ""}))
        s = two({"QFEN": {"2026-12-21": 430}}, {"QFEN": {"2026-12-28": 548.2}, "OSTR": {"2026-12-28": 686}})
        got = s.closes(["QFEN", "OSTR"])
        self.assertEqual((max(got["QFEN"]), got["QFEN"]["2026-12-28"], s.took), ("2026-12-28", 548.2, {"QFEN": "Other", "OSTR": "Other"}))
        s = two({"QFEN": {"2026-12-28": 547.9}}, {})
        self.assertEqual((s.closes(["QFEN"])["QFEN"]["2026-12-28"], s.state["Other"]), (547.9, "it had no price at all"))
        with self.assertRaises(Offline):
            two(Offline("a"), Offline("b")).closes(["QFEN"])

    def test_splits_from_either(self):
        s = two({}, {}, sa=[], sb=[("QFEN", "2026-12-20", 4.0)])
        self.assertEqual(s.splits(["QFEN"], "2026-01-01", "2026-12-31"), [("QFEN", "2026-12-20", 4.0)])
        self.assertEqual(two({}, {}, sa=Offline("x"), sb=[("QFEN", "2026-12-20", 4.0)]).splits(["QFEN"], "a", "b"), [("QFEN", "2026-12-20", 4.0)])

    def test_a_wrong_price_from_one_source_sends_no_message(self):
        w = self.world(at="2026-11-20")
        self.add(w)
        buy = w.store.buy("EXMP")["new"]
        day = "2026-11-20"
        watch.look_at_prices(w.store, w.cfg, two({"EXMP": {day: buy * .1}}, {"EXMP": {day: buy * 1.5}}))
        self.assertEqual(w.store.all("SELECT * FROM quote"), [])
        self.assertEqual(w.store.all("SELECT * FROM message WHERE key LIKE 'reached%'"), [])
        self.assertIn("One says", w.store.one("SELECT note FROM step WHERE name='prices EXMP'")["note"])
        watch.look_at_prices(w.store, w.cfg, two({"EXMP": {day: buy * .99}}, {"EXMP": {day: buy * .98}}))
        self.assertEqual(len(w.store.all("SELECT * FROM message WHERE key LIKE 'reached%'")), 1)
        self.assertEqual(w.store.one("SELECT source FROM quote")["source"], "One")

    def test_a_source_that_stays_silent_is_told(self):
        w = self.world(at="2026-11-20")
        self.add(w)
        both = {"EXMP": {"2026-11-20": 500.0}}
        watch.look_at_prices(w.store, w.cfg, two(both, both))
        w.go("2026-11-27")
        for x in ("rates", "backup", "reports EXMP"):
            w.store.tried(x, True)
        self.assertNotIn("One", " ".join(cli.health(w.cfg, w.store)))
        watch.look_at_prices(w.store, w.cfg, two(Offline("HTTP 401"), {"EXMP": {"2026-11-27": 500.0}}))
        said = " ".join(cli.health(w.cfg, w.store))
        self.assertIn("One, one of the two sources for share prices, has given nothing since 2026-11-20 (Offline: HTTP 401)", said)
        self.assertNotIn("Other,", said)


class Program(unittest.TestCase):
    def run_(self, code, **kw):
        f = Path(tempfile.mkdtemp()) / "p.py"
        f.write_text("import json,sys\nwant=json.load(sys.stdin)\n" + code)
        return quotes.Command(None, {"command": [sys.executable, str(f)], "name": "mine", **kw})

    def test_prices_and_splits(self):
        s = self.run_("print(json.dumps({'closes': {t: {'2026-12-24': 1.5, '2026-12-28': 2} for t in want['closes']+['XX']}} if 'closes' in want "
                      "else {'splits': [['QFEN', '2026-12-20', 4], ['QFEN', '2020-01-01', 2]]}))")
        self.assertEqual(s.closes(["QFEN"], now=NOW), {"QFEN": {"2026-12-24": 1.5, "2026-12-28": 2.0}})
        self.assertEqual(s.splits(["QFEN"], "2026-01-01", "2026-12-28"), [("QFEN", "2026-12-20", 4.0)])

    def test_nonsense_is_left_out(self):
        s = self.run_("print(json.dumps({'closes': {'QFEN': {'2026-12-28': '2', 'today': 3, '2027-05-01': 4, '2026-12-23': -1, '2026-12-22': True, '2026-12-21': 5}, 'OSTR': 7}}))")
        self.assertEqual(s.closes(["QFEN", "OSTR"], now=NOW), {"QFEN": {"2026-12-21": 5.0}})

    def test_failures_say_nothing_the_program_printed(self):
        for code in ("print('key=abc');sys.stderr.write('key=abc');sys.exit(3)", "print('key=abc')"):
            with self.assertRaises(Offline) as e:
                self.run_(code).closes(["QFEN"])
            self.assertNotIn("abc", str(e.exception))
            self.assertIn("mine", str(e.exception))
        with self.assertRaises(Offline):
            quotes.Command(None, {"command": ["/no/such/program"]}).closes(["QFEN"])

    def test_settings(self):
        def load(text):
            f = Path(tempfile.mkdtemp()) / "c.toml"
            f.write_text(text)
            return config.load(f)
        c = load('[prices]\nsource="command"\nname="A"\ncommand=["a"]\n[prices.second]\nsource="file"\nfile="p.csv"\n')
        self.assertIsInstance(quotes.source(None, c["prices"]), quotes.Two)
        self.assertTrue(c["prices"]["second"]["file"].startswith("/"))
        for text, word in (('source="command"', "prices.command"), ('source="file"\n[prices.second]\nsource="x"', "prices.second.source"),
                           ('source="alpaca"\n[prices.second]\nsource="alpaca"', "different names"), ('source="alpaca"\nagree=3', "prices.agree"),
                           ('source="alpaca"\n[prices.second]\nsource="alpaca"\nnme="x"', "prices.second.nme")):
            with self.assertRaisesRegex(checks.Mistake, word):
                load("[prices]\n" + text)

    def test_alpaca_without_keys_says_so(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, clear=True), self.assertRaisesRegex(Offline, "ALPACA_API_KEY"):
            quotes.Alpaca(None, {})


if __name__ == "__main__":
    unittest.main()
