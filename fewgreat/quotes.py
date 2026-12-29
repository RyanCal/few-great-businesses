"""Share prices. Every source needs terms you may use it under: bring your own account."""
import csv
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import env_file
from .net import Offline


class Alpaca:
    """Daily bars from Alpaca's market data, free account, personal use, 15 minutes behind."""
    name = "alpaca"
    base = "https://data.alpaca.markets"

    def __init__(self, net, settings):
        env = env_file(settings["env"]) if settings.get("env") else os.environ
        if not env.get("ALPACA_API_KEY") or not env.get("ALPACA_SECRET_KEY"):
            raise Offline("Alpaca needs ALPACA_API_KEY and ALPACA_SECRET_KEY, in the file that `env` names or in the environment")
        self.net = net
        self.headers = {"APCA-API-KEY-ID": env["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": env["ALPACA_SECRET_KEY"]}

    def _asked(self, tickers, fetch):
        """The SEC writes OLDN-B, Alpaca OLDN.B. One name that Alpaca doesn't know spoils the whole question: then each is asked by itself."""
        name = {t.replace("-", "."): t for t in tickers}
        try:
            return [(name.get(s, s), x) for s, x in fetch(list(name))]
        except Offline as e:
            if "HTTP 400" not in str(e) or len(name) == 1:
                raise
        out = []
        for s in name:
            try:
                out += [(name.get(a, a), x) for a, x in fetch([s])]
            except Offline as e:
                if "HTTP 400" not in str(e):
                    raise
        return out

    def closes(self, tickers, days=12, now=None):
        """{ticker: {day: close}}, unadjusted. The running day holds the latest price so far."""
        out = {}
        for t, bars in self._asked(tickers, lambda names: self._bars(names, days, now)):
            out.setdefault(t, {}).update(bars)
        return out

    def splits(self, tickers, since, until):
        """[(ticker, day, ratio)]: 2.0 means one share became two."""
        return [(t, day, ratio) for t, (day, ratio) in self._asked(tickers, lambda names: self._splits(names, since, until))]

    def _bars(self, tickers, days, now):
        now = now or datetime.now(timezone.utc)
        end = (now - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
        start = (now - timedelta(days=days)).strftime("%Y-%m-%d")
        out, token = {}, ""
        while True:
            url = (f"{self.base}/v2/stocks/bars?symbols={','.join(tickers)}&timeframe=1Day&adjustment=raw&feed=sip"
                   f"&limit=10000&start={start}&end={end}" + (f"&page_token={token}" if token else ""))
            j = self.net.json(url, self.headers)
            for t, bars in (j.get("bars") or {}).items():
                for b in bars:
                    out.setdefault(t, {})[b["t"][:10]] = float(b["c"])
            token = j.get("next_page_token")
            if not token:
                return out.items()

    def _splits(self, tickers, since, until):
        out, token = [], ""
        while True:
            url = (f"{self.base}/v1/corporate-actions?symbols={','.join(tickers)}&types=forward_split,reverse_split"
                   f"&start={since}&end={until}&limit=1000" + (f"&page_token={token}" if token else ""))
            j = self.net.json(url, self.headers)
            for kind in (j.get("corporate_actions") or {}).values():
                for s in kind:
                    out.append((s["symbol"], (s["ex_date"], float(s["new_rate"]) / float(s["old_rate"]))))
            token = j.get("next_page_token")
            if not token:
                return out


class File:
    """Prices from a CSV you fill yourself: ticker,day,close. For trying things out, or for any other source."""
    name = "file"

    def __init__(self, net, settings):
        self.path = Path(settings["file"]).expanduser()

    def closes(self, tickers, days=12, now=None):
        out = {}
        with open(self.path, newline="") as f:
            for row in csv.DictReader(f):
                if row["ticker"] in tickers:
                    out.setdefault(row["ticker"], {})[row["day"]] = float(row["close"])
        return out

    def splits(self, tickers, since, until):
        p = self.path.with_name("splits.json")
        rows = json.loads(p.read_text()) if p.exists() else []
        return [tuple(r) for r in rows if r[0] in tickers and since <= r[1] <= until]


class Command:
    """Prices from a program of your own, for a broker or a key store this one doesn't know. It gets one JSON object on its input,
    {"closes": ["QFEN", "OSTR"], "days": 12} or {"splits": ["QFEN"], "since": "2026-01-01", "until": "2026-12-31"}, and prints one:
    {"closes": {"QFEN": {"2026-12-24": 547.41}}} or {"splits": [["OSTR", "2026-06-10", 10]]}. Prices are unadjusted."""

    def __init__(self, net, settings):
        self.command = [os.path.expanduser(str(x)) for x in settings["command"]]
        self.name = settings.get("name") or Path(self.command[0]).name

    def _ask(self, want):
        try:
            r = subprocess.run(self.command, input=json.dumps(want), capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Offline(f"{self.name}: {type(e).__name__}") from None
        if r.returncode:           # what it printed may hold a key, so it isn't kept
            raise Offline(f"{self.name}: its program ended with {r.returncode}")
        try:
            got = json.loads(r.stdout)
            return got if isinstance(got, dict) else {}
        except ValueError:
            raise Offline(f"{self.name}: its answer is no JSON") from None

    def closes(self, tickers, days=12, now=None):
        out, latest = {}, ((now or datetime.now(timezone.utc)) + timedelta(days=1)).date().isoformat()
        got = self._ask({"closes": sorted(tickers), "days": days}).get("closes")
        for t, L in (got if isinstance(got, dict) else {}).items():
            for day, v in (L if isinstance(L, dict) else {}).items():
                if t in tickers and re.fullmatch(r"\d{4}-\d\d-\d\d", day) and day <= latest and type(v) in (int, float) and 0 < v < 1e7:
                    out.setdefault(t, {})[day] = float(v)
        return out

    def splits(self, tickers, since, until):
        got = self._ask({"splits": sorted(tickers), "since": since, "until": until}).get("splits")
        return [(t, day, float(ratio)) for t, day, ratio in got or [] if t in tickers and since <= day <= until]


class Closed:
    """A source that can't be opened. Whoever asks it hears why, and waits."""

    def __init__(self, why):
        self.why = why

    def closes(self, *a, **k):
        raise Offline(f"no share prices: {self.why}")
    splits = closes


class Two:
    """Two sources, each holding the other to account. A price counts when both say about the same, or when only one has it.
    Where they differ, neither counts until they agree again: no message can come from one wrong price."""

    def __init__(self, first, second, agree):
        self.first, self.second, self.agree = first, second, agree
        self.name, self.odd, self.took, self.state = first.name, {}, {}, {}

    def _each(self, what, *args, **kw):
        out = []
        for src in (self.first, self.second):
            try:
                out.append(getattr(src, what)(*args, **kw))
                self.state.setdefault(src.name, "")
            except Exception as e:
                out.append(None)
                self.state[src.name] = f"{type(e).__name__}: {e}"[:200]
        if out[0] is None and out[1] is None:
            raise Offline("; ".join(x for x in self.state.values() if x))
        return out

    def closes(self, tickers, days=12, now=None):
        A, B = (x or {} for x in self._each("closes", tickers, days=days, now=now))
        out = {}
        for src, got in ((self.first, A), (self.second, B)):
            if not got and not self.state.get(src.name):
                self.state[src.name] = "it had no price at all"
        for t in tickers:
            a, b = A.get(t) or {}, B.get(t) or {}
            if a and b and max(a) == max(b):
                x, y = a[max(a)], b[max(b)]
                if abs(x / y - 1) > self.agree:
                    self.odd[t] = f"{self.first.name} says {x:g} and {self.second.name} {y:g} for {max(a)}"
                    continue
            if not a and not b:
                continue
            fresh_b = b and (not a or max(b) > max(a))
            out[t] = {**a, **b} if fresh_b else {**b, **a}
            self.took[t] = self.second.name if fresh_b else self.first.name
        return out

    def splits(self, tickers, since, until):
        A, B = self._each("splits", tickers, since, until)
        return sorted(set((A or []) + (B or [])))


SOURCES = {"alpaca": Alpaca, "file": File, "command": Command}


def source(net, settings):
    first = SOURCES[settings["source"]](net, settings)
    if not settings.get("second"):
        return first
    return Two(first, SOURCES[settings["second"]["source"]](net, settings["second"]), settings["agree"])


def main():
    """Alpaca as a program: for keys that come out of a key store into the environment. See Command for what goes in and out."""
    import sys
    from .net import Net
    want, src = json.load(sys.stdin), Alpaca(Net("few-great-businesses"), {})
    if "splits" in want:
        print(json.dumps({"splits": src.splits(want["splits"], want["since"], want["until"])}))
    else:
        print(json.dumps({"closes": src.closes(want["closes"], want.get("days", 12))}))


if __name__ == "__main__":
    main()
