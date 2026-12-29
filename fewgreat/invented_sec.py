"""An invented SEC with invented companies, for the demo and the tests of the funnel. It answers at the same addresses and in
the same forms as the real one, so everything between the download and the price is the program's own code.
Nothing in here is a real business, a real price or a real report."""
import json
import zipfile
from datetime import date, datetime, timedelta

from . import market
from .net import Gone

G = "us-gaap"


class Firm:
    """One invented company. `years` says what each business year brought, in millions; missing years go on as before."""

    def __init__(self, n, ticker, name, years, *, sic=3490, first=2014, says=None, answers=None, falls=(), worst=(.30, .02), shares=100.0, forms="us"):
        self.cik, self.ticker, self.name, self.sic, self.first = 9_900_000_000 + n, ticker, name, sic, first
        self.says, self.answers, self.falls, self.worst, self.shares, self.forms = says or {}, answers or {}, falls, worst, shares, forms
        base = dict(sales=1000.0, growth=.08, margin=.20, gross=.50, equipment=.04, wear=.03, share_pay=.01, debt=100.0, cash=150.0, equity=500.0, deals=0.0)
        self.y, now = {}, dict(base)
        for y in range(first, 2030):
            now.update(years.get(y, {}))
            if "sales" not in years.get(y, {}) and y > first:
                now["sales"] *= 1 + now["growth"]
            self.y[y] = dict(now)

    def quarter(self, y, q):
        """The flows of one quarter, in dollars."""
        a = self.y[y]
        s = a["sales"] / 4 * 1e6
        op = s * a["margin"]
        interest = a["debt"] * .05 / 4 * 1e6
        tax = max(0.0, (op - interest) * .21)
        ni = op - interest - tax
        return {"Revenues": s, "GrossProfit": s * a["gross"], "OperatingIncomeLoss": op, "InterestExpense": interest, "IncomeTaxExpenseBenefit": tax,
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": op - interest, "NetIncomeLoss": ni,
                "NetCashProvidedByUsedInOperatingActivities": ni + s * (a["wear"] + a["share_pay"]), "PaymentsToAcquirePropertyPlantAndEquipment": s * a["equipment"],
                "ShareBasedCompensation": s * a["share_pay"], "DepreciationDepletionAndAmortization": s * a["wear"],
                "PaymentsToAcquireBusinessesNetOfCashAcquired": a["deals"] / 4 * 1e6}

    def balance(self, y):
        a = self.y[y]
        return {"StockholdersEquity": a["equity"] * 1e6, "LongTermDebtNoncurrent": a["debt"] * 1e6, "CashAndCashEquivalentsAtCarryingValue": a["cash"] * 1e6}

    # -- what it files

    def filings(self):
        ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
        for y in range(self.first, 2029):
            for q, (m, d) in ends.items():
                end = date(y, m, d)
                yield self._filing("10-K" if q == 4 else "10-Q", end, end + timedelta(days=50 if q == 4 else 35))
            yield self._filing("DEF 14A", date(y + 1, 5, 20), date(y + 1, 4, 8))

    def _filing(self, form, end, filed):
        kind = {"10-K": 1, "10-Q": 2, "DEF 14A": 3}[form]
        return {"form": form, "end": end, "filed": filed, "accession": f"{self.cik % 10**10:010d}-{filed.year % 100:02d}-{kind}{(filed - date(filed.year, 1, 1)).days:05d}"}

    def facts(self, f):
        """[(tag, start or None, end, value, unit)] of one report."""
        out, end = [], f["end"]
        if f["form"] == "DEF 14A":
            return out
        q, back = (end.month + 2) // 3, 3 if f["form"] == "10-K" else 2
        for y in range(end.year, end.year - back, -1):
            if y < self.first:
                continue
            parts, stop = [self.quarter(y, k) for k in range(1, q + 1)], end.replace(year=y)
            for tag in parts[0]:
                out.append((tag, date(y, 1, 1), stop, round(sum(p[tag] for p in parts)), "USD"))
            out.append(("WeightedAverageNumberOfDilutedSharesOutstanding", date(y, 1, 1) if q == 4 else date(y, end.month - 2, 1), stop, round(self.shares * 1e6), "shares"))
            if y > end.year - 2:
                out += [(tag, None, stop, round(v), "USD") for tag, v in self.balance(y).items()]
        return out

    def page(self, f):
        """The words of a report, in plain sentences."""
        a, y = self.y[min(f["end"].year, 2029)], f["end"].year
        s = {"moat": "", "management": "", "new-money": "", "goes-on": "", "limits": "", "honest": "", "goal": "", **self.says}
        s = {k: (v(y) if callable(v) else v) for k, v in s.items()}
        if f["form"] == "DEF 14A":
            return f"<h1>{self.name}: yearly meeting</h1><p>Beneficial ownership and pay.</p><p>{s['management']}</p>"
        flow = "".join(f"<tr><td>{t}</td><td>{v / 1e6:,.1f}</td></tr>" for t, st, e, v, u in self.facts(f) if e == f["end"] and st)
        return (f"<h1>{self.name}: {f['form']} to {f['end']}</h1><p>Item 1. Business</p><p>{s['moat']}</p><p>{s['new-money']}</p><p>{s['goal']}</p>"
                f"<p>Item 1A. Risk factors</p><p>{s['limits']}</p><p>Item 3. Legal proceedings</p><p>{s['honest']}</p><p>Management's discussion</p>"
                f"<p>Sales are {a['sales']:,.0f} million a year. {s['goes-on']}</p><p>Consolidated statements of cash flows</p><p>Operating activities</p><table>{flow}</table>")


class SEC:
    """Stands in for the network. `closed` makes it answer nothing at all."""

    def __init__(self, firms, clock):
        self.firms, self.clock, self.closed, self.asked = {f.cik: f for f in firms}, clock, False, []

    def _out(self, firm):
        today = self.clock().date()
        return [f for f in firm.filings() if f["filed"] <= today]

    def _accepted(self, f):
        return f"{f['filed']}T11:05:00.000Z"

    def json(self, url, headers=None):
        return json.loads(self.get(url, headers))

    def get(self, url, headers=None, max_bytes=0):
        from .net import Offline
        self.asked.append(url)
        if self.closed:
            raise Offline("sec.gov: timeout")
        p = url.split("sec.gov/")[1]
        if p == "files/company_tickers.json":
            order = sorted(self.firms.values(), key=lambda f: -f.y[2025]["sales"])
            return json.dumps({str(i): {"cik_str": f.cik, "ticker": f.ticker, "title": f.name} for i, f in enumerate(order)}).encode()
        if p.startswith("api/xbrl/companyfacts/"):
            return json.dumps(self.companyfacts(self._firm(p))).encode()
        if p.startswith("submissions/"):
            return json.dumps(self.submissions(self._firm(p))).encode()
        if p.startswith("Archives/edgar/daily-index/"):
            return self._daily(p.removeprefix("Archives/edgar/daily-index/"))
        if p.startswith("Archives/edgar/data/"):
            return self._paper(p.removeprefix("Archives/edgar/data/"))
        raise Gone(url)

    def download(self, url, path):
        self.asked.append(url)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for f in self.firms.values():
                j = self.companyfacts(f)
                if j["facts"][G]:
                    z.writestr(f"CIK{f.cik:010d}.json", json.dumps(j))
        return path

    def _firm(self, p):
        cik = int(p.split("CIK")[1][:10])
        if cik not in self.firms:
            raise Gone(p)
        return self.firms[cik]

    def companyfacts(self, firm):
        tags = {}
        if firm.forms == "us":
            for f in self._out(firm):
                for tag, start, end, v, unit in firm.facts(f):
                    tags.setdefault(tag, {}).setdefault(unit, []).append({**({"start": str(start)} if start else {}), "end": str(end), "val": v,
                                                                          "accn": f["accession"], "form": f["form"], "filed": str(f["filed"])})
        return {"cik": firm.cik, "entityName": firm.name, "facts": {G: {t: {"units": u} for t, u in tags.items()}}}

    def submissions(self, firm):
        L = sorted(self._out(firm), key=lambda f: f["filed"], reverse=True)
        return {"sic": str(firm.sic), "sicDescription": "Invented business", "filings": {"files": [], "recent": {
            "form": [f["form"] for f in L], "accessionNumber": [f["accession"] for f in L], "reportDate": [str(f["end"]) for f in L],
            "filingDate": [str(f["filed"]) for f in L], "acceptanceDateTime": [self._accepted(f) for f in L], "primaryDocument": ["report.htm"] * len(L),
            "items": [""] * len(L)}}}

    def _daily(self, p):
        year, q = int(p[:4]), int(p[8])
        days = {}
        for firm in self.firms.values():
            for f in self._out(firm):
                if f["filed"].year == year and (f["filed"].month + 2) // 3 == q:
                    days.setdefault(f["filed"], []).append((firm, f))
        if p.endswith("index.json"):
            return json.dumps({"directory": {"item": [{"name": f"master.{d:%Y%m%d}.idx"} for d in days] + [{"name": "form.idx"}]}}).encode()
        d = datetime.strptime(p.split(".")[1], "%Y%m%d").date()
        rows = [f"{firm.cik}|{firm.name}|{f['form']}|{d:%Y%m%d}|edgar/data/{firm.cik}/{f['accession']}.txt" for firm, f in days[d]]
        return ("Description: invented\n\nCIK|Company Name|Form Type|Date Filed|File Name\n" + "-" * 40 + "\n" + "\n".join(rows) + "\n").encode()

    def _paper(self, p):
        cik, folder, name = p.split("/")
        firm = self.firms.get(int(cik))
        f = next((f for f in self._out(firm) if f["accession"].replace("-", "") == folder), None) if firm else None
        if f is None:
            raise Gone(p)
        if name == "index.json":
            return json.dumps({"directory": {"item": [{"name": "report.htm", "size": "9000"}, {"name": "report_htm.xml", "size": "9000"}]}}).encode()
        return f"<html><body>{firm.page(f)}</body></html>".encode() if name == "report.htm" else self._instance(firm, f)

    def _instance(self, firm, f):
        """The report's data file, in the SEC's own form."""
        contexts, facts = {}, []
        for tag, start, end, v, unit in firm.facts(f) + [(f"Filler{i}", None, f["end"], 1, "USD") for i in range(40)]:
            c = contexts.setdefault((start, end), f"c{len(contexts)}")
            facts.append(f'<us-gaap:{tag} contextRef="{c}" unitRef="{unit}" decimals="0">{v}</us-gaap:{tag}>')
        ctx = "".join(f'<context id="{c}"><entity><identifier scheme="x">{firm.cik}</identifier></entity><period>'
                      + (f"<startDate>{s}</startDate><endDate>{e}</endDate>" if s else f"<instant>{e}</instant>") + "</period></context>"
                      for (s, e), c in contexts.items())
        first = next(iter(contexts.values()))
        return ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:us-gaap="http://fasb.org/us-gaap/2026" xmlns:dei="http://xbrl.sec.gov/dei/2026">'
                + ctx + '<unit id="USD"><measure>iso4217:USD</measure></unit><unit id="shares"><measure>xbrli:shares</measure></unit>'
                f'<dei:DocumentPeriodEndDate contextRef="{first}">{f["end"]}</dei:DocumentPeriodEndDate><dei:DocumentType contextRef="{first}">{f["form"]}</dei:DocumentType>'
                + "".join(facts) + "</xbrl>").encode()


class Prices:
    """Ten years of invented share prices: a multiple of what the company earned the year before."""
    name = "invented"

    def __init__(self, firms, times=24):
        self.firms, self.times = {f.ticker: f for f in firms}, times

    def closes(self, tickers, days=12, now=None):
        out = {}
        for t in tickers:
            f, d = self.firms.get(t), now.date() - timedelta(days=days)
            d -= timedelta(days=max(0, d.weekday() - 4))
            while f and d <= now.date():
                y = f.y.get(d.year - 1)
                if y and d.weekday() < 5:
                    out.setdefault(t, {})[str(d)] = round(max(1.0, self.times * y["sales"] * y["margin"] * .79 / f.shares), 2)
                d += timedelta(days=1 if days < 60 else 7)
        return out

    def splits(self, tickers, since, until):
        return []


def answer(firms, kind_of_quote=None):
    """A reader for the invented companies: it finds the company in the question and answers from what its papers say. With real
    companies this is an AI, or you."""
    by_name = {f.name: f for f in firms}

    def ask(readers, question):
        if question.startswith("You read one company report"):
            return _report(by_name, question)
        given = json.JSONDecoder().raw_decode(question[question.index("WHAT THE CODE HAS\n") + 18:])[0]
        f = by_name[given["company"]]
        year = int(given["papers"][0]["period_end"][:4])
        says = {k: (v(year) if callable(v) else v) for k, v in f.says.items()}

        def first(k):
            return says.get(k, "").split(". ")[0][:280]
        if question.startswith("You judge one business"):
            yes = {q: f.answers.get(q, True) for q in ("moat", "management", "new-money", "goes-on", "limits", "honest")}
            return "first reader", {"verdict": "great" if all(yes.values()) else "good", "reason": says.get("why", "Its customers stay."), "what": says.get("what", "Sells invented things."),
                                    "answers": {q: {"ok": ok, "say": says.get(q, ""), "against": "", "quote": first(q)} for q, ok in yes.items()},
                                    "goals": [{"say": "Keep nine of ten customers", "question": "Did nine of ten customers stay?", "where": "yearly report, business", "quote": first("goal")}]
                                    if says.get("goal") else [], "against": says.get("against", "It is only one company.")}
        if question.startswith("A first reader has called"):
            return "second reader", {"verdict": "falls" if f.falls else "stands", "reason": "", "against": says.get("against", "It is only one company."),
                                     "falls": [{"question": q, "say": says.get(f"{q}, second look", says.get(q, "")), "quote": first(q)} for q in f.falls]}
        g1, g2 = market_growth(given)
        return "first reader", {"verdict": "agree", "unsure_because": "", "why": says.get("why", "Its customers stay."), "steps": [], "debt": [],
                                "growth": {"g1": g1, "g2": g2, "say": "as its record", "quote": ""}, "worst": {"lost": f.worst[0], "growth": f.worst[1], "say": "a sixth of its sales gone for good"}}
    return ask


def _report(by_name, question):
    """The watch asks about a new report. In the invented world nothing in one is ever unusual."""
    given = json.JSONDecoder().raw_decode(question[question.index("WHAT THE CODE HAS\n") + 18:])[0]
    f, year = by_name[given["company"]], int(given["report"]["period_end"][:4])
    says = {k: (v(year) if callable(v) else v).split(". ")[0][:280] for k, v in f.says.items()}
    quote = {"honest": says.get("honest"), "limits": says.get("limits")}
    return "first reader", {"verdict": "agree", "why": "", "summary": "Nothing unusual.", "old_steps": [], "new_steps": [], "alarms": [],
                            "goals": [{"id": q["id"], "ok": True, "quote": quote.get(q["id"]) or says.get("goal", "")} for q in given["questions"]]}


def market_growth(given):
    """The growth the code proposes, worked out again from the years in the question."""
    from .research import growth_from_record
    return growth_from_record({"years": {r["year_to"]: {"sales": r["sales"]} for r in given["in_millions_by_year"]}})


__all__ = ["Firm", "SEC", "Prices", "answer", "market"]
