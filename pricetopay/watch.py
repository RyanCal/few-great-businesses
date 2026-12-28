"""The watch: look for what is new, work it out, write it down, say it once."""
import gzip
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import goals, models, rates, sec
from .config import user_agent
from .figures import Book, Report, Unclear
from .net import Net, Offline
from .worth import round_to

D = date.fromisoformat
KEEP = 8                    # reports a company needs for its sums: this year, last year and the parts between
YEARS = 8                   # yearly reports for the nine tests: six business years, seen from each of the last three
FLOOR_STEP = 0.0025         # the Treasury yield counts again once it has moved a quarter point
FX_STEP = 0.03


def money(v, step=None):
    if v is None:
        return "none"
    return f"${v:,.0f}" if abs(v - round(v)) < 0.005 else f"${v:,.2f}"


def net_for(cfg):
    return Net(user_agent(cfg))


# -- companies in ------------------------------------------------------------------------------------

class Refused(Exception):
    """A company file that doesn't hold together. The message says what to do."""


def add_company(store, cfg, net, c, scale=None, back=False):
    """Take a company into the watch, or take a changed file. Its published price must follow from its own inputs."""
    for k in ("ticker", "name", "cik", "status", "model", "review", "cases", "why"):
        if k not in c:
            raise Refused(f"{c.get('ticker', '?')}: the file has no {k!r}")
    c.setdefault("tags", {})
    c.setdefault("events", [])
    c.setdefault("splits", [])
    t = c["ticker"]
    want = c["review"]["filing"]["accession"]
    old = store.company(t)
    if old and not back:
        if old["review"]["filing"]["period_end"] > c["review"]["filing"]["period_end"]:
            raise Refused(f"{t}: the watch already stands on a newer report ({old['review']['filing']['period_end']}) than this file "
                          f"({c['review']['filing']['period_end']}). Start from data/export/companies/{t}.json, or say --back")
        known = {s["date"] for s in c["splits"]}
        c["splits"] += [s for s in old.get("splits", []) if s["date"] not in known]
    if scale:
        store.mark("scale", json.dumps(scale))
    fetch_reports(store, net, c, want)
    with store.whole():         # refused means nothing of it stays
        store.save_company(c)
        base = _measure(store, c, want)
        if goals.goals_of(store, c):
            goals.look_back(store, c, want)
        x = models.inputs(c, base, base, _rates(store, c, base, review=True), _rates(store, c, base, review=True))
        margin = models.margin_of(c, scale, goals.points(store, c))
        p = models.price_of(c, x, rate=cfg["yearly_return"], floor=c["review"].get("floor") or _floor(store), margin=margin)
        buy = None if c["status"] == "no-price" else p.buy
        pub = (c.get("published") or {}).get("buy")
        if pub is not None and not c["splits"] and buy != pub:
            raise Refused(f"{t}: the file says {money(pub)}, its own inputs give {money(buy)}")
        last = store.buy(t)
        if last is None or old is None or old["review"] != c["review"] or last["new"] != buy:
            store.add_price(t, buy, p.raw, "confirmed", "review", accession=want, body=_body(c, x, p, base, margin),
                            note=c["review"].get("by"))
        store.run("UPDATE filing SET state='done' WHERE ticker=? AND state='new' AND accepted<="
                  "(SELECT accepted FROM filing WHERE accession=?)", t, want)
    return p


def _body(c, x, p, m, margin, floor=None):
    return {"inputs": {k: v for k, v in x.items() if isinstance(v, (int, float))}, "steps": x.get("lines"),
            "net_steps": x.get("net_lines"), "worth": p.worth, "cash_route": p.cash_route,
            "market_route": p.market_route, "low_limit": p.low_limit if p.low_limit < 1e9 else None, "margin": margin, "set_by": p.set_by,
            "returns": p.returns, "period_end": m["period_end"], "floor": floor}


# -- reports in ------------------------------------------------------------------------------------------

def _save_filing(store, ticker, f, state, note=None):
    store.run("INSERT OR IGNORE INTO filing(accession,ticker,form,period_end,filed,accepted,body,state,note,seen) "
              "VALUES(?,?,?,?,?,?,?,?,?,?)", f.accession, ticker, f.form, f.period_end, f.filed, f.accepted,
              json.dumps(f.asdict()), state, note, store.stamp)


def _load_facts(store, net, f):
    r = store.one("SELECT facts FROM filing WHERE accession=?", f.accession)
    if r and r["facts"]:
        return
    facts, about = sec.figures(net, f)
    store.run("UPDATE filing SET facts=?, about=? WHERE accession=?",
              gzip.compress(sec.pack(facts).encode(), mtime=0), json.dumps(about), f.accession)


def fetch_reports(store, net, c, want=None):
    """Have the last few reports and their figures at hand."""
    since = (store.clock().date() - timedelta(days=900)).isoformat()
    L = sec.listing(net, c["cik"], since=since)
    if want and want not in [f.accession for f in L]:
        raise Refused(f"{c['ticker']}: the SEC lists no report {want}")
    for i, f in enumerate(L):
        old = want is None or i >= next((k for k, g in enumerate(L) if g.accession == want), 0)
        _save_filing(store, c["ticker"], f, "done" if old and i else "new")
    load = L[:KEEP]
    if goals.needs_years(store, c):
        since = (store.clock().date() - timedelta(days=366 * YEARS + 120)).isoformat()
        yearly = sec.listing(net, c["cik"], [f for f in sec.ANNUAL if not f.endswith("/A")], since=since)[:YEARS]
        for f in yearly:
            _save_filing(store, c["ticker"], f, "done")
        load += [f for f in yearly if f not in load]
    for f in load:
        try:
            _load_facts(store, net, f)
        except LookupError:
            pass
    return L


def reports(store, ticker, upto=None, years=False):
    """The newest reports with their figures; with years=True also the yearly ones further back."""
    q = "SELECT * FROM filing WHERE ticker=? AND facts IS NOT NULL"
    a = [ticker]
    if upto:
        q += " AND accepted<=(SELECT accepted FROM filing WHERE accession=?)"
        a.append(upto)
    out = []
    rows = store.all(q + " ORDER BY accepted DESC LIMIT 14", *a)
    if years:
        have = {r["accession"] for r in rows}
        forms = ",".join(f"'{x}'" for x in sec.ANNUAL)
        rows += [r for r in store.all(q + f" AND form IN ({forms}) ORDER BY accepted DESC LIMIT {YEARS}", *a) if r["accession"] not in have]
    for r in rows:
        out.append(Report(sec.Filing(**json.loads(r["body"])), sec.unpack(gzip.decompress(r["facts"]).decode()),
                          json.loads(r["about"])))
    return out


def book(store, c, upto=None, years=False):
    return Book(reports(store, c["ticker"], upto, years), c.get("tags"))


def _measure(store, c, accession):
    b = book(store, c, accession)
    if b.now.id != accession:
        raise Unclear(f"{accession} is not the newest report of its day ({b.now.id} is)")
    return models.measure(b, c)


# -- outside figures -------------------------------------------------------------------------------------------

def _floor(store):
    v = rates.average(store, "treasury_10y", 30)
    if v is None:
        raise Offline("no Treasury yield yet")
    return v / 100


def _rates(store, c, m, review=False):
    out = {}
    if c.get("report_currency", "USD") != c.get("price_currency", "USD"):
        if review and c["review"].get("fx"):
            out["fx"] = c["review"]["fx"]
        else:
            r = rates.latest(store, c["report_currency"] + c["price_currency"])
            if r is None:
                raise Offline(f"no exchange rate for {c['report_currency']} yet")
            out["fx"] = r["value"]
    if c["model"] == "broker":
        v = rates.average(store, "fed_funds", 365, m["period_end"])
        if v is not None:
            out["fed_funds_year"] = v
    return out


# -- a price from the newest report ----------------------------------------------------------------------------------

def work_out(store, cfg, c, accession, scale=None, confirmed=False, floor=None, cause="filing"):
    base = _measure(store, c, c["review"]["filing"]["accession"])
    m = base if accession == base["accession"] else _measure(store, c, accession)
    base_rates = _rates(store, c, base, review=True)
    now_rates = _rates(store, c, m) if cause == "rate" or m is not base else base_rates
    if cause != "rate" and "fx" in base_rates and abs(now_rates["fx"] / base_rates["fx"] - 1) < FX_STEP:
        now_rates["fx"] = base_rates["fx"]
    x = models.inputs(c, base, m, base_rates, now_rates, confirmed)
    margin = models.margin_of(c, scale, goals.points(store, c))
    if not confirmed and (c.get("margin") or {}).get("rule") == "scale":
        last = store.buy(c["ticker"])          # a smaller margin has to wait until the report is read, a bigger one doesn't
        margin = max(margin, json.loads(last["body"])["margin"] if last and last["body"] else 0)
    p = models.price_of(c, x, rate=cfg["yearly_return"], floor=floor, margin=margin)
    return x, p, m, base, margin


def newest(store, c):
    """The newest report whose figures are in, or the one the review stands on."""
    r = store.one("SELECT accession FROM measure WHERE ticker=? ORDER BY period_end DESC LIMIT 1", c["ticker"])
    return r["accession"] if r else c["review"]["filing"]["accession"]


def _floor_in_use(store, c):
    last = store.buy(c["ticker"])
    used = (json.loads(last["body"]) if last and last["body"] else {}).get("floor") or c["review"].get("floor")
    now_ = _floor(store)
    return used if used and abs(now_ - used) < FLOOR_STEP else now_


def doubts(cfg, c, m, base, x, p, last):
    """Reasons not to apply a figure before somebody has read the report."""
    lim, out = cfg["limits"], []
    start0 = json.loads(last["body"])["inputs"].get("start") if last and last["body"] else None
    if start0 and abs(x["start"] / start0 - 1) > lim["start"]:
        out.append(f"the starting figure would move {x['start'] / start0 - 1:+.0%}")
    if last and last["new"] and p.buy and abs(p.buy / last["new"] - 1) > lim["price"]:
        out.append(f"the buy price would move {p.buy / last['new'] - 1:+.0%}")
    if last and last["new"] and not p.buy:
        out.append("the sums give no price above zero")
    for k, v in m["restated"].items():
        if abs(v) > lim["restated"]:
            out.append(f"the company changed last year's {k.replace('_', ' ')} by {v:+.1%} of the twelve months")
    if m is not base and m.get("shares") and base.get("shares"):
        years = max(0.25, (D(m["period_end"]) - D(base["period_end"])).days / 365)
        if abs(m["shares"] / base["shares"] - 1) > lim["shares"] * max(1, years):
            out.append(f"the share count moved {m['shares'] / base['shares'] - 1:+.0%}, which may be a split or a deal")
    return out


def moved(x, p, last):
    """Which input changed, in the words of the message."""
    if not last or not last["body"]:
        return []
    was = json.loads(last["body"])["inputs"]
    out = []
    for key, word in (("start", "free cash flow a share to start from"), ("net", "cash less debt, a share"),
                      ("market_base", "the base of the market route")):
        if key in x and key in was and abs(x[key] - was[key]) > 0.004 * max(1, abs(was[key])):
            out.append({"input": key, "say": word, "old": round(was[key], 2), "new": round(x[key], 2)})
    before = json.loads(last["body"]).get("margin") or 0
    if abs(p.margin - before) >= 0.0005:
        out.append({"input": "margin", "say": "safety margin", "old": round(before, 3), "new": round(p.margin, 3)})
    return out


def told(change):
    """The moves of moved() as lines of a message."""
    def show(x, v):
        return f"{v:.0%}" if x["input"] == "margin" else money(v)
    return [f"{x['say'][0].upper() + x['say'][1:]}: {show(x, x['old'])} → {show(x, x['new'])}." for x in change]


def _newest_with_figures(store, c, upto):
    try:
        return book(store, c, upto).now.id
    except Unclear:
        return None


def process_filing(store, cfg, row, scale=None):
    """One new report, from figures to price. Runs again from the start if anything stops it halfway."""
    c = store.company(row["ticker"])
    t, acc = c["ticker"], row["accession"]
    f = sec.Filing(**json.loads(row["body"]))
    if f.form.endswith("/A") and _newest_with_figures(store, c, acc) != acc:
        # a correction of an older report, or one without figures: someone has to look, the newest report still stands
        with store.whole():
            _ask_reader(store, cfg, c, f, None, ["the company filed a correction of an older report"])
            store.run("UPDATE filing SET state='done', note='correction' WHERE accession=?", acc)
        return "read"
    last = store.buy(t)
    try:
        floor = _floor_in_use(store, c)
        x, p, m, base, margin = work_out(store, cfg, c, acc, scale, floor=floor)
        why = doubts(cfg, c, m, base, x, p, last)
    except Unclear as e:
        x = p = m = None
        why = [f"a figure is missing or unclear ({e})"]
    with store.whole():
        if m is not None:
            store.run("INSERT OR REPLACE INTO measure VALUES(?,?,?,?,?)", acc, t, m["period_end"], json.dumps(m), store.stamp)
            goals.check(store, c, book(store, c, acc, years=goals.needs_years(store, c)), acc, doubtful=bool(why))
        held = bool(why)
        body = _body(c, x, p, m, margin, floor) if p else None
        change = moved(x, p, last) if p else []
        if c["status"] != "no-price":
            store.add_price(t, p.buy if p else None, p.raw if p else None, "held" if held else "provisional", "filing",
                            accession=acc, moved=change, body=body, note="; ".join(why) or None)
            _say_price(store, c, f, last, p, change, why)
        _ask_reader(store, cfg, c, f, m, why, change, x, p)
        store.run("UPDATE filing SET state='done', note=? WHERE accession=?", "; ".join(why) or None, acc)
        if not held and scale:
            goals.settle(store, cfg, t, scale, f"price:{t}:{acc}")
    return "held" if held else "provisional"


def _say_price(store, c, f, last, p, change, why):
    old = last["new"] if last else None
    key = f"price:{c['ticker']}:{f.accession}"
    if why:
        store.say(key, f"{c['name']}: a new report is in, and I don't trust the sum yet. The buy price stays at "
                       f"{money(old)}.\n\nWhy: {'; '.join(why)}. It gets read first.\n{f.url}")
    elif p.buy != old:
        lines = [f"{c['name']}: buy price {money(old)} → {money(p.buy)}, provisional until the report is read.", ""]
        store.say(key, "\n".join(lines + told(change) + [f"From the {f.form} to {f.period_end}: {f.url}"]))


def _ask_reader(store, cfg, c, f, m, why, change=(), x=None, p=None):
    from .reader import job_for
    store.add_job(f"read:{f.accession}", "read", c["ticker"], job_for(c, f, m, why, change, x, p, goals.goals_of(store, c)))


def look_for_reports(store, cfg, net, scale=None):
    """Ask the SEC for every company's list, take in what is new, and work through it."""
    trouble, new = [], 0
    for c in store.companies("great", "becoming", "no-price"):
        t = c["ticker"]
        try:
            since = (store.clock().date() - timedelta(days=200)).isoformat()
            known = {r["accession"] for r in store.all("SELECT accession FROM filing WHERE ticker=?", t)}
            extra = tuple(c.get("read_forms", ()))
            after = store.one("SELECT max(accepted) a FROM filing WHERE ticker=? AND state!='new'", t)["a"] or ""
            for f in reversed(sec.listing(net, c["cik"], sec.FORMS + extra, since=since)):
                if f.accession in known:
                    continue
                if f.form in extra:
                    _letter(store, cfg, net, c, f, after)
                    continue
                _save_filing(store, t, f, "new" if f.accepted > after else "done")
                new += 1
            for r in store.all("SELECT * FROM filing WHERE ticker=? AND state='new' ORDER BY accepted", t):
                f = sec.Filing(**json.loads(r["body"]))
                try:
                    _load_facts(store, net, f)
                except LookupError as e:
                    with store.whole():
                        _ask_reader(store, cfg, c, f, None, ["the report has no data file"])
                        store.run("UPDATE filing SET state='done', note=? WHERE accession=?", str(e)[:200], f.accession)
                    continue
                process_filing(store, cfg, r, scale)
        except (Offline, OSError, ValueError, KeyError) as e:
            trouble.append(f"{t}: {type(e).__name__} {e}")
    store.tried("reports", not trouble, "; ".join(trouble))
    return new, trouble


def _letter(store, cfg, net, c, f, after):
    """Foreign companies send results as letters without a data file (6-K). Only those with results get read."""
    from . import text
    if f.accepted <= after:
        return _save_filing(store, c["ticker"], f, "skipped")
    words = text.plain(net.get(f.url))[:20000].lower()
    results = "free cash flow" in words and any(k in words for k in ("three months", "six months", "nine months", "quarter"))
    with store.whole():
        _save_filing(store, c["ticker"], f, "done" if results else "skipped")
        if results:
            _ask_reader(store, cfg, c, f, None, ["results came as a letter without a data file"])


# -- share prices ---------------------------------------------------------------------------------------------------------

def comparable(c, day, close):
    """The share price to hold against the buy price: less a dividend the buy price already leaves out."""
    off = sum(e["amount"] for e in c.get("events", []) if e["kind"] == "dividend" and e["date"] > day)
    return close - off, off


def look_at_prices(store, cfg, src):
    at = store.clock()
    cs = {c["ticker"]: c for c in store.companies("great", "becoming", "no-price")}
    if not cs:
        return {}
    tickers = sorted(cs)
    closes = src.closes(tickers, now=at)
    today = at.date().isoformat()
    since = (at.date() - timedelta(days=12)).isoformat()
    splits = {(t, d): r for t, d, r in src.splits(tickers, since, today)}
    for (t, d), ratio in splits.items():
        _split(store, cfg, cs, t, d, ratio)
    missing, seen = [], {}
    for t in tickers:
        c = store.company(t)
        days = closes.get(t) or {}
        if not days or (at.date() - D(max(days))).days > 5:
            missing.append(t)
            continue
        day = max(days)
        before = store.one("SELECT * FROM quote WHERE ticker=? AND day<? ORDER BY day DESC LIMIT 1", t, day)
        jump = days[day] * models.split_factor(c, before["day"]) / before["close"] - 1 if before else 0
        with store.whole():
            for d, v in days.items():
                store.run("INSERT OR REPLACE INTO quote VALUES(?,?,?,?,?)", t, d, v, src.name, store.stamp)
            seen[t] = (day, days[day])
            if abs(jump) > 0.35:
                store.say(f"jump:{t}:{day}", f"{c['name']} went from {money(before['close'])} to {money(days[day])} in a day. "
                          "That may be a split or a mistake in the data, so I leave its buy price out until it's clear.")
                store.mark(f"doubt:{t}", day)
                continue
            if store.mark(f"doubt:{t}"):
                store.mark(f"doubt:{t}", "")
            _reached(store, c, day, days[day])
    store.tried("prices", not missing, "no price for " + ", ".join(missing) if missing else "")
    return seen


def _reached(store, c, day, close):
    t, last = c["ticker"], store.buy(c["ticker"])
    if not last or last["new"] is None or c["status"] == "no-price":
        look = c.get("look_again_at")
        if look:
            look = look / models.split_factor(c, c["review"]["date"])
            if close <= look and store.mark(f"look:{t}") != "yes":
                store.mark(f"look:{t}", "yes")
                store.say(f"look:{t}:{day}", f"{c['name']} is at {money(close)}, the level to look at it again ({money(look)}). It has no buy price yet.")
        return
    value, off = comparable(c, day, close)
    flag = store.mark(f"reached:{t}") or ""
    if value <= last["new"]:
        if flag != "yes":
            store.mark(f"reached:{t}", "yes")
            text = f"{c['name']} is at {money(close)}, at or below your buy price of {money(last['new'])}."
            if off:
                text += f" The price still includes a dividend of {money(off)}; without it that's {money(value)}."
            if last["state"] == "provisional":
                text += "\n\nThe buy price is provisional: the newest report hasn't been read yet."
            if store.held(t):
                text += "\n\nCareful: a newer report is in and its figures look odd. It's being read first."
            store.say(f"reached:{t}:{day}", text)
    elif value > last["new"] * 1.03 and flag == "yes":
        store.mark(f"reached:{t}", "")


def _split(store, cfg, cs, t, day, ratio):
    c = store.company(t)
    if any(s["date"] == day for s in c.get("splits", [])) or not 0.01 < ratio < 100 or ratio == 1:
        return
    if day <= c["review"]["date"]:
        return
    with store.whole():
        last = store.buy(t)
        c.setdefault("splits", []).append({"date": day, "ratio": ratio})
        store.save_company(c)
        if last and last["new"]:
            new = round(last["new"] / ratio, 2)
            body = json.loads(last["body"]) if last["body"] else None
            if body:
                for k in ("start", "net", "market_base"):
                    if k in body["inputs"] and c["model"] != "heavy-investor":
                        body["inputs"][k] /= ratio
            store.add_price(t, new, (last["raw"] or last["new"]) / ratio, last["state"], "split", accession=last["accession"],
                            moved=[{"input": "shares", "say": "share split", "old": 1, "new": ratio}], body=body)
            store.say(f"split:{t}:{day}", f"{c['name']} split its shares, {ratio:g} for 1. Your buy price is now {money(new)}, "
                                          f"the same as {money(last['new'])} before.")


# -- interest rates ---------------------------------------------------------------------------------------------------------------

def look_at_rates(store, cfg, net):
    currencies = {c["report_currency"] for c in store.companies() if c.get("report_currency", "USD") != "USD"} | {"EUR"}
    n = rates.fetch(store, net, currencies)
    changed = []
    floor = _floor(store)
    for c in store.companies("great", "becoming"):
        last = store.buy(c["ticker"])
        if not last or not last["body"] or store.held(c["ticker"]):
            continue
        body = json.loads(last["body"])
        used = body.get("floor") or c["review"].get("floor")
        if used is None:
            continue
        fx_moved = False
        if c.get("report_currency", "USD") != c.get("price_currency", "USD"):
            now_fx = _rates(store, c, {"period_end": body["period_end"]})["fx"]
            fx_moved = abs(now_fx / (body.get("fx") or c["review"].get("fx", now_fx)) - 1) >= FX_STEP
        if abs(floor - used) < FLOOR_STEP and not fx_moved:
            continue
        acc = newest(store, c)
        x, p, m, base, margin = work_out(store, cfg, c, acc, None if c.get("margin", {}).get("rule") != "scale" else
                                         json.loads(store.mark("scale") or "null"), confirmed=last["state"] == "confirmed", floor=floor, cause="rate")
        with store.whole():
            b = _body(c, x, p, m, margin, floor)
            if fx_moved:
                b["fx"] = now_fx
            store.add_price(c["ticker"], p.buy, p.raw, last["state"], "rate", accession=acc, body=b, moved=[
                {"input": "treasury_10y", "say": "10-year Treasury yield", "old": round(used * 100, 2), "new": round(floor * 100, 2)}])
            if p.buy != last["new"]:
                changed.append(c["ticker"])
                store.say(f"rate:{c['ticker']}:{store.clock().date()}",
                          f"{c['name']}: buy price {money(last['new'])} → {money(p.buy)}. " + (
                              "The euro moved." if fx_moved else f"The 10-year Treasury now pays {floor:.2%}, and even the low "
                              "case has to beat that."))
    store.tried("rates", True)
    return n, changed


# -- when to do what -----------------------------------------------------------------------------------------------------------------

def market_open(at):
    t = at.astimezone(ZoneInfo("America/New_York"))
    return t.weekday() < 5 and (9, 46) <= (t.hour, t.minute) <= (16, 40)


def due(store, name, minutes):
    r = store.one("SELECT last_ok FROM step WHERE name=?", name)
    return not (r and r["last_ok"]) or store.clock() - datetime.fromisoformat(r["last_ok"]) >= timedelta(minutes=minutes)
