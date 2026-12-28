"""An invented company with invented reports and a clock that can be moved: for the demo and for the tests.
Nothing in here is a real business, a real price or a real report."""
import json
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import config, sec
from .sec import Fact, Filing
from .store import Store

CIK = 9999999999          # no company has it
G = "us-gaap:"


def day(d):
    return d.isoformat()


class World:
    """Example Tools Inc.: a calendar-year company. Its figures follow from a few numbers per quarter."""

    def __init__(self, at="2026-11-20", growth=0.02, readers=()):
        self.at = datetime.fromisoformat(at + "T15:00:00+00:00")
        self.q = {}                    # quarter end -> figures of that quarter
        self.over = {}                 # accession -> function that changes the facts of a report
        self.extra = []
        v = 1000.0
        for y in range(2021, 2029):
            for m, d in ((3, 31), (6, 30), (9, 30), (12, 31)):
                self.q[date(y, m, d)] = dict(sales=v, cost=v * .45, op=v * .25, tax=v * .05, pre=v * .25, ni=v * .2,
                                             cfo=v * .24, capex=v * .03, sbc=v * .01, da=v * .02)
                v *= 1 + growth
        self.shares = 100e6
        self.cash, self.debt, self.equity = 500e6, 300e6, 2000e6
        self.dir = Path(tempfile.mkdtemp())
        self.cfg = config.load(self.dir / "config.toml")
        self.cfg["readers"] = list(readers)
        self.store = Store(self.cfg["data"] / "watch.db", clock=self.clock)
        self.store.run("PRAGMA synchronous=OFF")      # an invented world has nothing to lose
        self.said = []
        self.closes = {}
        self.split_list = []
        self.offline = False
        self.words = "The Company received a one-time refund of duties of $40 million in the quarter. Nothing else was unusual."
        for i in range(1500):
            d = (self.at.date() + timedelta(days=700 - i)).isoformat()
            self.store.run("INSERT OR REPLACE INTO rate VALUES('treasury_10y',?,4.5,'test')", d)

    def clock(self):
        return self.at

    def go(self, to):
        self.at = datetime.fromisoformat(to + "T15:00:00+00:00")

    # -- the SEC, as far as this world has one
    def filings(self):
        out = []
        for end in self.q:
            annual = end.month == 12
            filed = end + timedelta(days=50 if annual else 35)
            acc = f"{CIK:010d}-{filed.year % 100:02d}-{(filed - date(filed.year, 1, 1)).days:06d}"
            out.append(Filing(CIK, acc, "10-K" if annual else "10-Q", day(end), day(filed), day(filed) + "T21:05:00.000Z", "x.htm"))
        return out + self.extra

    def listing(self, net, cik, forms=sec.FORMS, since=None):
        if self.offline:
            from .net import Offline
            raise Offline("data.sec.gov: timeout")
        now = self.at.strftime("%Y-%m-%dT%H:%M:%S")
        L = [f for f in self.filings() if f.accepted <= now and f.form in forms and (not since or f.filed >= since)]
        return sorted(L, key=lambda f: (f.accepted, f.accession), reverse=True)

    def figures(self, net, f):
        end = date.fromisoformat(f.period_end)
        facts = []

        def flow(tag, key, sign=1):
            for back in (0, 1):
                e = end.replace(year=end.year - back)
                qs = [q for q in sorted(self.q) if q.year == e.year and q <= e]
                if not qs:
                    continue
                start = date(e.year, 1, 1)
                facts.append(Fact(G + tag, day(start), day(e), round(sign * sum(self.q[q][key] for q in qs) * 1e6), "USD"))
                if f.form.startswith("10-Q") and len(qs) > 1 and tag not in ("NetCashProvidedByUsedInOperatingActivities",
                                                                             "PaymentsToAcquirePropertyPlantAndEquipment", "ShareBasedCompensation"):
                    s = qs[-2] + timedelta(days=1)
                    facts.append(Fact(G + tag, day(s), day(e), round(sign * self.q[qs[-1]][key] * 1e6), "USD"))
        for tag, key in (("RevenueFromContractWithCustomerExcludingAssessedTax", "sales"), ("CostOfRevenue", "cost"),
                         ("OperatingIncomeLoss", "op"), ("IncomeTaxExpenseBenefit", "tax"), ("NetIncomeLoss", "ni"),
                         ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "pre"),
                         ("NetCashProvidedByUsedInOperatingActivities", "cfo"), ("PaymentsToAcquirePropertyPlantAndEquipment", "capex"),
                         ("ShareBasedCompensation", "sbc"), ("DepreciationDepletionAndAmortization", "da")):
            flow(tag, key)
        shares = self.shares(end) if callable(self.shares) else self.shares
        s = date(end.year, 1, 1) if f.form == "10-K" else date(end.year, end.month - 2, 1)
        facts.append(Fact(G + "WeightedAverageNumberOfDilutedSharesOutstanding", day(s), day(end), shares, "shares"))
        for tag, v in (("CashAndCashEquivalentsAtCarryingValue", self.cash), ("LongTermDebtNoncurrent", self.debt),
                       ("StockholdersEquity", self.equity)):
            facts.append(Fact(G + tag, None, day(end), v, "USD"))
        facts += [Fact(f"{G}Filler{i}", None, day(end), 1.0, "USD") for i in range(40)]
        if f.accession in self.over:
            facts = self.over[f.accession](facts)
        return facts, {"DocumentPeriodEndDate": day(end), "DocumentType": f.form}

    # -- the rest of the world
    def get(self, url, headers=None):
        return f"<html><body><p>{self.words}</p></body></html>".encode()

    def source(self):
        w = self

        class S:
            name = "test"

            def closes(self, tickers, days=12, now=None):
                return {t: dict(v) for t, v in w.closes.items() if t in tickers}

            def splits(self, tickers, since, until):
                return [x for x in w.split_list if since <= x[1] <= until]
        return S()

    def send(self, text):
        self.said.append(text)

    def filing(self, period_end):
        return next(f for f in self.filings() if f.period_end == period_end)

    def company(self, period_end="2026-09-30", **over):
        f = self.filing(period_end)
        c = {"format": 1, "ticker": "EXMP", "name": "Example Tools", "cik": CIK, "status": "great", "model": "free-cash-flow",
             "report_currency": "USD", "price_currency": "USD", "round_to": 1, "why": "An invented company.",
             "review": {"date": f.filed, "by": "test", "floor": 0.045, "start": 9.0, "net": 2.0,
                        "filing": {"form": f.form, "accession": f.accession, "period_end": f.period_end}, "adjustments": []},
             "cases": {"low": {"g1": .03, "g2": .03, "forever": .025, "lost": .25},
                       "middle": {"g1": .06, "g2": .05, "forever": .03, "lost": 0},
                       "high": {"g1": .09, "g2": .07, "forever": .035, "lost": 0}},
             "market_multiple": None, "margin": {"rule": "none"}, "goals": [], "events": [], "tags": {}}
        c.update(over)
        return json.loads(json.dumps(c))
