"""The few outside figures the method needs, from the bodies that publish them. No forecasts."""
import csv
import io
import re
import statistics
from datetime import date, timedelta

TREASURY = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
            "{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
FED_FUNDS = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={a}&endDate={b}&type=rate"
ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"


def treasury_10y(net, year):
    text = net.get(TREASURY.format(year=year)).decode("utf-8-sig")
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        v = (row.get("10 Yr") or "").strip()
        if v:
            m, d, y = row["Date"].split("/")
            out[f"{y}-{m}-{d}"] = float(v)
    return out


def fed_funds(net, since, until):
    j = net.json(FED_FUNDS.format(a=since, b=until))
    return {r["effectiveDate"]: float(r["percentRate"]) for r in j["refRates"] if r["type"] == "EFFR"}


def euro(net, currency="USD"):
    text = net.get(ECB).decode()
    out = {}
    for day, block in re.findall(r"<Cube time=['\"]([\d-]+)['\"]>(.*?)</Cube>", text, re.S):
        m = re.search(r"currency=['\"]%s['\"] rate=['\"]([\d.]+)['\"]" % currency, block)
        if m:
            out[day] = float(m.group(1))
    return out


def fetch(store, net, currencies=()):
    today = store.clock().date()
    years = [today.year] + ([today.year - 1] if today.month == 1 else [])
    rows = []
    for y in years:
        try:
            rows += [("treasury_10y", d, v, "US Treasury") for d, v in treasury_10y(net, y).items()]
        except Exception:
            if y == today.year and today.month == 1 and today.day < 8:
                continue   # the new year's file may not be there yet
            raise
    since = store.one("SELECT max(day) d FROM rate WHERE name='fed_funds'")["d"]
    since = since or (today - timedelta(days=460)).isoformat()
    rows += [("fed_funds", d, v, "New York Fed") for d, v in fed_funds(net, since, today.isoformat()).items()]
    if "EUR" in currencies:
        usd = euro(net)
        rows += [("EURUSD", d, v, "European Central Bank") for d, v in usd.items()]
        for c in sorted(set(currencies) - {"EUR", "USD"}):      # the bank says what a euro costs, in dollars and in that money
            rows += [(f"{c}USD", d, round(usd[d] / v, 8), "European Central Bank") for d, v in euro(net, c).items() if d in usd and v > 0]
    for r in rows:
        if not -5 < r[2] < 30:
            raise ValueError(f"{r[0]} on {r[1]} reads {r[2]}, which can't be right")
    with store.whole():
        for r in rows:
            store.run("INSERT OR REPLACE INTO rate VALUES(?,?,?,?)", *r)
    return len(rows)


def average(store, name, days, until=None):
    """Average over the last so many days that have a value."""
    until = until or store.clock().date().isoformat()
    since = (date.fromisoformat(until) - timedelta(days=days)).isoformat()
    v = [r["value"] for r in store.all("SELECT value FROM rate WHERE name=? AND day>? AND day<=?", name, since, until)]
    return statistics.fmean(v) if v else None


def latest(store, name):
    return store.one("SELECT * FROM rate WHERE name=? ORDER BY day DESC LIMIT 1", name)
