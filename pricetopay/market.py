"""Step 1, the universe: every company in the SEC's data with its yearly figures, and who has filed since.

The first load takes the SEC's own bulk file, one download for all companies. After that, the SEC's daily list of
filings says who has a new report, and only those companies are fetched again. The figures lie in a file of their own,
market.db, because they can always be fetched again; what was decided about a company lies in watch.db.
"""
import csv
import gzip
import io
import json
import os
import sqlite3
import zipfile
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta

from . import sec
from .net import Gone, Offline

D = date.fromisoformat
BULK = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
DAYS = "https://www.sec.gov/Archives/edgar/daily-index"
ANNUAL = ("10-K", "10-K/A", "20-F", "40-F", "20-F/A", "40-F/A", "10-KT")
QUARTER = ("10-Q", "10-Q/A", "10-QT")
WAIT_DAYS = 60              # how long a report may be missing from the SEC's figures before the company is looked at without it

# What the companies call things. The first name that is there counts; for sales it is the largest, because
# some report a part of their sales under the usual name.
FLOWS = {
    "sales": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
              "SalesRevenueNet", "SalesRevenueGoodsNet", "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense", "Revenue"],
    "gross_profit": ["GrossProfit"],
    "cost_of_sales": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
                      "CostOfGoodsSold", "CostOfSales", "CostOfServices"],
    "operating_income": ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
    "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                      "ProfitLossBeforeTax"],
    "tax": ["IncomeTaxExpenseBenefit", "IncomeTaxExpenseContinuingOperations"],
    "net_profit": ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    "operating_cash": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
                       "CashFlowsFromUsedInOperatingActivities"],
    "equipment": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements",
                  "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets",
                  "PaymentsToAcquireOtherProductiveAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment"],
    "software": ["PaymentsToDevelopSoftware", "PaymentsForSoftware", "PaymentsToAcquireSoftware", "PaymentsToAcquireIntangibleAssets",
                 "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"],
    "share_pay": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense", "AdjustmentsForSharebasedPayments"],
    "depreciation": ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet", "DepreciationAndAmortization", "Depreciation"],
    "deals": ["PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinessesAndInterestInAffiliates", "PaymentsToAcquireBusinessesGross"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "AdjustedWeightedAverageShares"],
}
BALANCES = {
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "EquityAttributableToOwnersOfParent",
               "Equity", "PartnersCapital", "PartnersCapitalIncludingPortionAttributableToNoncontrollingInterest", "MembersEquity"],
    "long_debt": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt", "LongtermBorrowings"],
    "short_debt": ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "ShortTermBorrowings"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents"],
    "short_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "long_investments": ["MarketableSecuritiesNoncurrent", "LongTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
}
# Only where none of the names above is there: this one may hold money that is set aside.
LAST_RESORT = {"cash": ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"]}


# -- from everything a company ever tagged to a few yearly figures --------------------------------------------------

def _money(j):
    """The money a company reports in: that of its sales in the newest year. Some add a column in dollars for one year."""
    seen = {}
    for family in ("us-gaap", "ifrs-full"):
        for t in FLOWS["sales"] + FLOWS["operating_cash"]:
            for u, facts in (j["facts"].get(family, {}).get(t, {}).get("units") or {}).items():
                ends = {f["end"] for f in facts if f["form"] in ANNUAL and "start" in f}
                if len(u) == 3 and ends:
                    seen.setdefault(u, set()).update(ends)
    if not seen:
        return "USD"
    newest = max(max(e) for e in seen.values())
    return max((u for u in seen if max(seen[u]) == newest), key=lambda u: (len(seen[u]), u == "USD"))


def _named(j, tags, unit):
    """(tag, facts) for each of the names the company uses, in one unit only."""
    for family in ("us-gaap", "ifrs-full"):
        have = j["facts"].get(family, {})
        for t in tags:
            facts = [f for f in (have.get(t, {}).get("units") or {}).get(unit) or () if f.get("val") is not None]
            if facts:
                yield t, facts


def _days(f):
    return (D(f["end"]) - D(f["start"])).days


def yearly(j):
    """The figures the screen needs out of the SEC's file on one company: by business year, for the last twelve months, and
    the newest balance. A figure that was corrected later counts as corrected."""
    years, ttm, ttm_end, latest, currency = {}, {}, None, {}, _money(j)
    for key, tags in FLOWS.items():
        best, running = {}, []
        for tag, facts in _named(j, tags, "shares" if key == "shares" else currency):
            mine = {}
            for f in facts:
                if "start" not in f:
                    continue
                if f["form"] in ANNUAL and 345 <= _days(f) <= 380:
                    if f["end"] not in mine or f["filed"] >= mine[f["end"]][1]:
                        mine[f["end"]] = (f["val"], f["filed"])
                elif f["form"] in QUARTER:
                    running.append((f["end"], _days(f), f["val"], f["filed"], tag, f["start"]))
            for end, x in mine.items():
                if end not in best or (key == "sales" and x[0] > best[end][0]):
                    best[end] = x
        for end, x in best.items():
            years.setdefault(end, {})[key] = x[0]
            if key == "shares":
                years[end]["shares_filed"] = x[1]          # a split since then isn't in it yet
        got = best and _running(key, best, running)
        if got:
            ttm[key] = got[0]
            ttm_end = max(ttm_end or "", got[1])
    for key, tags in BALANCES.items():
        best, newest = {}, None
        for names in (tags, LAST_RESORT.get(key, [])):
            found = {}
            for tag, facts in _named(j, names, currency):
                mine, last = {}, None
                for f in facts:
                    if f["form"] in ANNUAL and (f["end"] not in mine or f["filed"] >= mine[f["end"]][1]):
                        mine[f["end"]] = (f["val"], f["filed"])
                    if last is None or (f["end"], f["filed"]) >= last[:2]:
                        last = (f["end"], f["filed"], f["val"])
                for end, x in mine.items():
                    found.setdefault(end, x[0])
                if last and (newest is None or last[0] > newest[0]) and (names is tags or newest is None):
                    newest = (last[0], last[2])
            for end, v in found.items():
                best.setdefault(end, v)
        for end, v in best.items():
            if end in years:
                years[end][key] = v
        if newest:
            latest[key] = newest
    out = {end: y for end, y in years.items() if "sales" in y and "operating_cash" in y}
    return {"name": j.get("entityName"), "currency": currency, "years": dict(sorted(out.items())),
            "ttm": ttm, "ttm_end": ttm_end, "latest": latest}


def _running(key, best, running):
    """The last twelve months: the last full year, plus this year so far, less the same part of last year."""
    year = max(best)
    newer = [x for x in running if x[0] > year]
    if not newer:
        return None
    end = max(x[0] for x in newer)
    if key == "shares":
        c = [x for x in newer if x[0] == end and x[1] < 110]
        return (max(c, key=lambda x: x[3])[2], end) if c else None
    c = [x for x in newer if x[0] == end and abs((D(x[5]) - D(year)).days) <= 8]
    if not c:
        return None
    now = max(c, key=lambda x: (x[1], x[2]) if key == "sales" else (x[3],))
    before = [x for x in running if abs((D(end) - D(x[0])).days - 365) <= 8 and abs(x[1] - now[1]) <= 8 and x[4] == now[4]]
    return (best[year][0] + now[2] - max(before, key=lambda x: x[3])[2], end) if before else None


def reports_in(j):
    """The numbers of the reports whose figures the SEC's file holds."""
    return {f["accn"] for family in j["facts"].values() for tag in family.values() for unit in tag["units"].values() for f in unit}


# -- where the figures lie --------------------------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS company(cik INTEGER PRIMARY KEY, ticker TEXT NOT NULL, name TEXT, size INTEGER, seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS figures(cik INTEGER PRIMARY KEY, body BLOB, why TEXT, loaded TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS todo(cik INTEGER, accession TEXT, form TEXT, filed TEXT, tries INTEGER NOT NULL DEFAULT 0, next TEXT,
  PRIMARY KEY(cik, accession));
CREATE TABLE IF NOT EXISTS day(day TEXT PRIMARY KEY, reports INTEGER, seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mark(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Market:
    """The universe and its figures. Everything in here can be fetched again."""

    def __init__(self, folder, clock):
        self.folder, self.clock = folder, clock
        self.db = sqlite3.connect(folder / "market.db", timeout=60, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    @property
    def stamp(self):
        return self.clock().isoformat()

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()

    def all(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def mark(self, name, value=None):
        if value is None:
            r = self.one("SELECT value FROM mark WHERE name=?", name)
            return r["value"] if r else None
        self.db.execute("INSERT INTO mark VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, str(value)))

    def figures(self, cik):
        """(the yearly figures, "") or (None, why there are none)."""
        r = self.one("SELECT body,why FROM figures WHERE cik=?", cik)
        if r is None:
            return None, "its figures aren't loaded yet"
        return (json.loads(gzip.decompress(r["body"])), "") if r["body"] else (None, r["why"])

    def save(self, cik, y, why=""):
        body = gzip.compress(json.dumps(y, separators=(",", ":")).encode(), 6, mtime=0) if y else None
        self.db.execute("INSERT OR REPLACE INTO figures VALUES(?,?,?,?)", (cik, body, why, self.stamp))

    # -- who is there

    def companies(self, net):
        """Everybody with a ticker at the SEC. Returns the numbers of those who are gone since the last time."""
        j = net.json(TICKERS)
        new = {}
        for n, x in enumerate(j.values()):        # the SEC lists them by size, and a company with several shares more than once
            new.setdefault(int(x["cik_str"]), (x["ticker"].upper(), x["title"], n))
        if len(new) < 1000 and self.one("SELECT count(*) n FROM company")["n"] > 2 * len(new):
            raise Offline("the SEC's list of companies came back much too short")
        gone = [r["cik"] for r in self.all("SELECT cik FROM company") if r["cik"] not in new]
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for cik, (t, name, n) in new.items():
                self.db.execute("INSERT INTO company VALUES(?,?,?,?,?) ON CONFLICT(cik) DO UPDATE SET ticker=excluded.ticker, "
                                "name=excluded.name, size=excluded.size, seen=excluded.seen", (cik, t, name, n, self.stamp))
            self.db.executemany("DELETE FROM company WHERE cik=?", [(c,) for c in gone])
            self.mark("companies", self.stamp)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return gone

    # -- the first load

    def load(self, net, say=print):
        """All companies out of the SEC's bulk file. Stopped halfway, it goes on where it was."""
        path = self.folder / "companyfacts.zip"
        day = self.mark("bulk") or ""
        if not path.exists():
            say("fetching the SEC's bulk file, about 1.5 GB, once")
            self.mark("bulk", self.stamp)
            day = self.mark("bulk")
            net.download(BULK, path)
        with zipfile.ZipFile(path) as z:
            there = set(z.namelist())
        rows = [r["cik"] for r in self.all("SELECT cik FROM company WHERE cik NOT IN (SELECT cik FROM figures WHERE loaded>=?) ORDER BY size", day)]
        for cik in [c for c in rows if f"CIK{c:010d}.json" not in there]:
            self.save(cik, None, "the SEC has no figures of it")
        rows = [c for c in rows if f"CIK{c:010d}.json" in there]
        with _readers(path, len(rows)) as read:
            for done, (cik, y, why) in enumerate(read(rows), 1):
                self.save(cik, y, why)
                if done % 1000 == 0:
                    say(f"{done} of {len(rows)} companies read")
        if not self.mark("last day"):
            self.mark("last day", (D(day[:10]) - timedelta(days=2)).isoformat())      # the bulk file is made at night: look at the days around it again
        self.mark("loaded", day)        # last of all: a program stopped before this line loads again
        path.unlink()
        return len(rows)

    # -- who has filed since

    def new_days(self, net):
        """Go through the SEC's daily lists since the last one seen, and note who filed a report."""
        if not self.mark("last day"):   # never without a day to go on from: the list of today comes tonight
            self.mark("last day", (self.clock().date() - timedelta(days=2)).isoformat())
        last, today, n = D(self.mark("last day")), self.clock().date(), 0
        quarters = sorted({(d.year, (d.month + 2) // 3) for d in (last + timedelta(days=k) for k in range((today - last).days + 1))})
        for y, q in quarters:
            folder = f"{DAYS}/{y}/QTR{q}"
            try:
                names = [i["name"] for i in net.json(folder + "/index.json")["directory"]["item"]]
            except Gone:                    # the first day of a quarter: nothing there yet
                continue
            for name in sorted(names):
                if not name.startswith("master.") or not name.endswith(".idx"):
                    continue
                s = name.split(".")[1]
                day = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
                if day <= last.isoformat():
                    continue
                found = filers(net.get(f"{folder}/{name}").decode("latin-1"))
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    self.db.executemany("INSERT OR IGNORE INTO todo(cik,accession,form,filed) VALUES(?,?,?,?)", found)
                    self.db.execute("INSERT OR REPLACE INTO day VALUES(?,?,?)", (day, len(found), self.stamp))
                    self.mark("last day", day)
                    self.db.execute("COMMIT")
                except BaseException:
                    self.db.execute("ROLLBACK")
                    raise
                n += len(found)
        return n

    def waiting(self):
        """Companies with a new report whose turn it is, the oldest first: {number: [(accession, form, filed)]}. Reports of companies
        that aren't on the SEC's list stay noted, in case one comes back."""
        out = {}
        for r in self.all("SELECT * FROM todo WHERE cik IN (SELECT cik FROM company) AND (next IS NULL OR next<=?) ORDER BY tries>5, filed, cik", self.stamp):
            out.setdefault(r["cik"], []).append((r["accession"], r["form"], r["filed"]))
        return out

    def refresh(self, net, cik, reports=()):
        """Fetch one company's figures again. False when the SEC's figures don't hold the new report yet."""
        try:
            j = net.json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        except Gone:
            j = None
        there = reports_in(j) if j and j.get("facts") else set()
        late = [a for a, _, filed in reports if a not in there and (self.clock().date() - D(filed)).days < WAIT_DAYS]
        try:
            y, why = _figures(j)
        except Exception as e:          # one broken entry must not stop the others
            y, why = None, f"its figures can't be read ({type(e).__name__})"
        self.save(cik, y, why)
        if late:
            self.later(cik)
        return not late

    def later(self, cik):
        """Look again in three hours, and after five days once a day."""
        tries = (self.one("SELECT max(tries) t FROM todo WHERE cik=?", cik)["t"] or 0) + 1
        self.db.execute("UPDATE todo SET tries=?, next=? WHERE cik=?", (tries, (self.clock() + timedelta(hours=2.5 if tries < 40 else 23)).isoformat(), cik))
        return tries

    def seen(self, cik, reports):
        """Its new reports have been through the screen."""
        self.db.executemany("DELETE FROM todo WHERE cik=? AND accession=?", [(cik, a) for a, _, _ in reports])


def filers(text):
    """(company number, report number, form, day) of every yearly and quarterly report in one of the SEC's daily lists."""
    out = []
    for row in csv.reader(io.StringIO(text), delimiter="|", quoting=csv.QUOTE_NONE):
        if len(row) == 5 and row[0].strip().isdigit() and row[2] in ANNUAL + QUARTER:
            d = row[3].replace("-", "")
            out.append((int(row[0]), row[4].rsplit("/", 1)[-1].removesuffix(".txt"), row[2], f"{d[:4]}-{d[4:6]}-{d[6:8]}"))
    return out


def _figures(j):
    if not j or not j.get("facts"):
        return None, "the SEC has no figures of it"
    if not any(k in j["facts"] for k in ("us-gaap", "ifrs-full")):
        return None, "it files no yearly accounts with the SEC in a form a program can read"
    return yearly(j), ""


_zip = None


@contextmanager
def _readers(path, n):
    """Several processes for the thousands of the real file, none for a few."""
    if n < 200:
        _open(path)
        try:
            yield lambda rows: map(_one, rows)
        finally:
            _zip.close()
        return
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1), initializer=_open, initargs=(str(path),)) as pool:
        yield lambda rows: pool.map(_one, rows, chunksize=20)


def _open(path):
    global _zip
    _zip = zipfile.ZipFile(path)


def _one(cik):
    try:
        return (cik, *_figures(json.loads(_zip.read(f"CIK{cik:010d}.json"))))
    except Exception as e:               # one broken entry must not stop thousands of others
        return cik, None, f"its figures can't be read ({type(e).__name__})"
