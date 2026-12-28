"""Share prices. Every source needs terms you may use it under: bring your own account."""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import env_file


class Alpaca:
    """Daily bars from Alpaca's market data, free account, personal use, 15 minutes behind."""
    name = "alpaca"
    base = "https://data.alpaca.markets"

    def __init__(self, net, settings):
        env = env_file(settings["env"])
        self.net = net
        self.headers = {"APCA-API-KEY-ID": env["ALPACA_API_KEY"], "APCA-API-SECRET-KEY": env["ALPACA_SECRET_KEY"]}

    def closes(self, tickers, days=12, now=None):
        """{ticker: {day: close}}, unadjusted. The running day holds the latest price so far."""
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
                return out

    def splits(self, tickers, since, until):
        """[(ticker, day, ratio)]: 2.0 means one share became two."""
        out, token = [], ""
        while True:
            url = (f"{self.base}/v1/corporate-actions?symbols={','.join(tickers)}&types=forward_split,reverse_split"
                   f"&start={since}&end={until}&limit=1000" + (f"&page_token={token}" if token else ""))
            j = self.net.json(url, self.headers)
            for kind in (j.get("corporate_actions") or {}).values():
                for s in kind:
                    out.append((s["symbol"], s["ex_date"], float(s["new_rate"]) / float(s["old_rate"])))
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


SOURCES = {"alpaca": Alpaca, "file": File}


def source(net, settings):
    return SOURCES[settings["source"]](net, settings)
