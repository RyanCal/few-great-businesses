import contextlib
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path

from pricetopay import checks, cli, config
from pricetopay.net import Gone, Net, Offline


def server(*answers):
    seen = []

    class R(io.BytesIO):
        headers = {}

    def opener(req, timeout):
        a = answers[min(len(seen), len(answers) - 1)]
        seen.append(req.full_url)
        if isinstance(a, int):
            raise urllib.error.HTTPError(req.full_url, a, "", {}, None)
        if isinstance(a, Exception):
            raise a
        return R(a)
    return opener, seen


class TestNet(unittest.TestCase):
    def net(self, *answers):
        opener, seen = server(*answers)
        return Net("t", per_second=1e6, opener=opener, sleep=lambda s: None), seen

    def test_tries_again_after_trouble(self):
        n, seen = self.net(OSError("dns"), 503, b"ok")
        self.assertEqual(n.get("https://a.example/x"), b"ok")
        self.assertEqual(len(seen), 3)

    def test_not_there_is_not_trouble(self):
        n, _ = self.net(404)
        self.assertRaises(Gone, n.get, "https://a.example/x")

    def test_turned_away_means_stop_asking(self):
        n, seen = self.net(403, b"ok")
        self.assertRaises(Offline, n.get, "https://a.example/x")
        self.assertRaises(Offline, n.get, "https://a.example/y")
        self.assertEqual(len(seen), 1)
        self.assertEqual(n.get("https://b.example/y"), b"ok")

    def test_not_json(self):
        n, _ = self.net(b"<html>")
        self.assertRaises(Offline, n.json, "https://a.example/x")

    def test_contact_goes_to_the_sec_only(self):
        n = Net("me/1", contact="me@example.com")
        self.assertIn("me@example.com", n.agent_for("www.sec.gov"))
        for host in ("data.alpaca.markets", "home.treasury.gov", "notsec.gov", "sec.gov.example.com"):
            self.assertNotIn("me@example.com", n.agent_for(host))

    def test_nothing_is_asked_without_a_contact(self):
        with tempfile.TemporaryDirectory() as d:
            f, a = Path(d) / "config.toml", Path(d) / "contact"
            for text, ok in (("", False), ('contact = "somebody"', False), (f'contact = "{a}"', False)):
                f.write_text(text)
                with contextlib.redirect_stderr(io.StringIO()) as e:
                    self.assertEqual(cli.main(["--config", str(f), "run"]), 2, text)
                self.assertIn("contact", e.getvalue())
            a.write_text("me@example.com\n")
            f.write_text(f'contact = "{a}"')
            self.assertEqual(config.load(f)["contact"], "me@example.com")
            checks.can_ask(config.load(f))


if __name__ == "__main__":
    unittest.main()
