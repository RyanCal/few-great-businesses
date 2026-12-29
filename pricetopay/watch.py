"""The watch itself: new reports, share prices, interest rates, and what each does to a buy price."""
import dataclasses
import gzip
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import goals, models, rates, sec
from .config import user_agent
from .figures import Book, Report, Unclear
from .net import Gone, Net, Offline

D = date.fromisoformat
KEEP = 8                    # reports a company needs for its sums: this year, last year and the parts between
DEEP = 18                   # the same for goals that look three years back
YEARS = 8                   # yearly reports for the nine tests: six business years, seen from each of the last three
FLOOR_STEP = 0.0025         # the Treasury yield counts again after it has moved a quarter of a point
FX_STEP = 0.03              # the same for an exchange rate
SAME_SPLIT = 45             # days within which two splits of one ratio are one: the day it was announced for, and the day it came
WAIT_FOR_DATA = 2           # days a new report may lack its data file before it is read without one
JUMP = 0.24                 # a move in one day that may be a split, a spin-off or a mistake in the data


def money(v):
    if v is None:
        return "none"
    return f"${v:,.2f}" if v != round(v) else f"${v:,.0f}"


def net_for(cfg):
    return Net(user_agent(cfg), contact=cfg["contact"])


# -- companies in ------------------------------------------------------------------------------------

class Refused(Exception):
    """A company file that doesn't hold together. The message says what to do."""


class Taken(Exception):
    """Somebody else has put this company on the list in the meantime."""


def add_company(store, cfg, net, c, scale=None, back=False, unless=None):
    """Take a company into the watch, or take a changed file. Its published price must follow from its own inputs. `unless` looks at
    the file that stands there, in the same moment, and may keep it."""
    from .checks import company_file
    company_file(c, scale, (store.clock().date() + timedelta(days=1)).isoformat())       # it may be tomorrow already where the file was written
    c.setdefault("tags", {})
    c["splits"] = list(c.get("splits", []))
    c["splits"] += [{"date": e["date"], "ratio": e["ratio"]} for e in c.get("events", []) if e["kind"] == "split"
                    and e["date"] <= store.clock().date().isoformat() and not split_known(c, e["date"], e["ratio"])]
    c["events"] = [e for e in c.get("events", []) if e["kind"] != "split" or e["date"] > store.clock().date().isoformat()]
    t, r = c["ticker"], c["review"]
    for k in ("as_of", "basis"):                # the watch's own notes; whoever hands in a file starts afresh
        r.pop(k, None)
    want = r["filing"]["accession"]
    old = store.company(t)
    if old:
        if not back and old["review"]["filing"]["period_end"] > r["filing"]["period_end"]:
            raise Refused(f"{t}: the watch already stands on a newer report ({old['review']['filing']['period_end']}) than this file "
                          f"({r['filing']['period_end']}). Start from data/export/companies/{t}.json, or say --back")
        # not marked as counted: a file from before a split still has to go into the new shares
        c["splits"] += [{"date": s["date"], "ratio": s["ratio"]} for s in old.get("splits", []) if not split_known(c, s["date"], s["ratio"])]
    else:
        for x in store.companies():             # one company, a new ticker: everything known of it moves along
            if x["cik"] == c["cik"]:
                store.rename(x["ticker"], t)
                return add_company(store, cfg, net, c, scale, back, unless)
    for s in c["splits"]:                       # a file from before a split still counts in the old shares
        if s["date"] > r["date"] and not s.get("counted"):
            models.split_review(c, s["ratio"])
        s["counted"] = True
    c["taken_in"] = store.clock().date().isoformat()
    if scale and not store.mark("scale"):
        store.mark("scale", json.dumps(scale))
    if r.get("floor") is None:
        r["floor"] = _floor(store)
    if r.get("fx") is None and c.get("report_currency", "USD") != c.get("price_currency", "USD"):
        r["fx"] = _rates(store, c, {"period_end": r["filing"]["period_end"]})["fx"]
    fetch_reports(store, net, c, want)
    try:                        # written after a correction of its own report came out: then it stands on the corrected one
        b = book(store, c, r["filing"]["period_end"], max(r["date"] + "T23:59:59.999Z", _row(store, want)["accepted"]))
        if b.now.id != want and b.now.end == r["filing"]["period_end"]:
            want = b.now.id
            r["filing"] = {"form": b.now.filing.form, "accession": want, "period_end": b.now.end}
    except Unclear:
        pass
    with store.whole():         # refused means nothing of it stays
        if unless and unless(store.company(t)):
            raise Taken
        if old:
            goals.forget_changed(store, t, goals.goals_of(store, old), goals.goals_of(store, c))
            goals.forget_after(store, t, want)
        # whoever wrote this file has read this report and the ones before it
        store.run("UPDATE filing SET state='done' WHERE ticker=? AND state='new' AND accepted<="
                  "(SELECT accepted FROM filing WHERE accession=?)", t, want)
        store.run("UPDATE job SET state='done', finished=?, note='settled by a new company file' WHERE ticker=? AND state!='done' AND "
                  "substr(key,6) IN (SELECT accession FROM filing WHERE ticker=? AND accepted<=(SELECT accepted FROM filing WHERE accession=?))",
                  store.stamp, t, t, want)
        store.save_company(c)
        for k in ("prices", "reports"):         # its clocks start now, or the health check calls a new company silent
            store.run("INSERT OR IGNORE INTO step(name,last_try,last_ok,note) VALUES(?,?,?,'taken in')", f"{k} {t}", store.stamp, store.stamp)
        base = _base(store, c)
        if goals.goals_of(store, c):
            goals.look_back(store, c, want)
        rates_ = _rates(store, c, base, review=True)
        x = models.inputs(c, base, base, rates_, rates_)
        margin = models.margin_of(c, scale, goals.points(store, c))
        p = strike(store, c, scale, models.price_of(c, x, rate=cfg["yearly_return"], floor=r.get("floor") or _floor(store), margin=margin))
        buy = None if c["status"] in ("no-price", "out") else p.buy
        pub = (c.get("published") or {}).get("buy")
        if pub is not None and buy != pub:
            raise Refused(f"{t}: the file says {money(pub)}, its own inputs give {money(buy)}")
        last = store.buy(t)
        if last is None or old is None or old["review"] != r or last["new"] != buy:
            store.add_price(t, buy, p.raw, "confirmed", "review", accession=want, body=_body(c, x, p, base, margin, r.get("floor")), note=r.get("by"))
        if c["status"] in ("great", "becoming") and rates.average(store, "treasury_10y", 30):
            _new_rate(store, cfg, c, _floor(store), scale)          # the file may be older than the last move of the yield
    return p


def split_known(c, day, ratio):
    """Is this split among those of the company? The day it was announced for and the day it came may differ."""
    def apart(s):
        return abs((D(s["date"]) - D(day)).days)
    return any(apart(s) <= 3 or (apart(s) <= SAME_SPLIT and abs(s["ratio"] / ratio - 1) < 0.001) for s in c.get("splits", []))


def _body(c, x, p, m, margin, floor=None):
    return {"inputs": {k: v for k, v in x.items() if isinstance(v, (int, float))}, "steps": x.get("lines"),
            "net_steps": x.get("net_lines"), "worth": p.worth, "cash_route": p.cash_route,
            "market_route": p.market_route, "low_limit": p.low_limit if p.low_limit < 1e9 else None, "margin": margin, "set_by": p.set_by,
            "returns": p.returns, "period_end": m["period_end"], "floor": floor, **({"no": p.no} if p.no else {}), **({"fx": x["fx"]} if x.get("fx") else {})}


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


def fetch_reports(store, net, c, want):
    """Have the last few reports and their figures at hand."""
    today, deep = store.clock().date(), goals.needs_depth(store, c)
    L = sec.listing(net, c["cik"], since=(today - timedelta(days=1700 if deep else 900)).isoformat())
    at = next((k for k, f in enumerate(L) if f.accession == want), None)
    if at is None:
        raise Refused(f"{c['ticker']}: the SEC lists no report {want} for company number {c['cik']}")
    load = L[at:at + (DEEP if deep else KEEP)]
    # corrections of that report which were out when the file was written
    load += [f for f in L[:at] if f.period_end == L[at].period_end and f.filed <= c["review"]["date"]]
    if goals.needs_years(store, c):
        since = (today - timedelta(days=366 * YEARS + 120)).isoformat()
        yearly = [f for f in sec.listing(net, c["cik"], [x for x in sec.ANNUAL if not x.endswith("/A")], since=since) if f.accepted <= L[at].accepted]
        load += [f for f in yearly[:YEARS] if f not in load]
    for i, f in enumerate(L):
        _save_filing(store, c["ticker"], f, "done" if i >= at else "new")
        if i < at:               # the file stands on an older report: the newer ones count again from here
            store.run("UPDATE filing SET state='new' WHERE accession=?", f.accession)
    for f in load:
        _save_filing(store, c["ticker"], f, "done")
        try:
            _load_facts(store, net, f)
        except LookupError:
            pass


def book(store, c, period=None, known=None, years=False):
    """The company's reports. `period`: none for a later period. `known`: none filed after that moment.
    `years`: with the yearly reports further back."""
    q, a = "SELECT * FROM filing WHERE ticker=? AND facts IS NOT NULL", [c["ticker"]]
    if period:
        q, a = q + " AND period_end<=?", a + [period]
    if known:
        q, a = q + " AND accepted<=?", a + [known]
    rows = store.all(q + f" ORDER BY accepted DESC LIMIT {DEEP + 2}", *a)
    if years:
        have, forms = {r["accession"] for r in rows}, ",".join(f"'{x}'" for x in sec.ANNUAL)
        rows += [r for r in store.all(q + f" AND form IN ({forms}) ORDER BY accepted DESC LIMIT {YEARS}", *a) if r["accession"] not in have]
    read = store.__dict__.setdefault("read_reports", {})       # reading one takes a while, and none ever changes
    for r in rows:
        if r["accession"] not in read:
            read[r["accession"]] = Report(sec.Filing(**json.loads(r["body"])), sec.unpack(gzip.decompress(r["facts"]).decode()),
                                          json.loads(r["about"]))
    return Book([read[r["accession"]] for r in rows], c.get("tags"), c.get("report_currency", "USD"))


def _row(store, accession):
    r = store.one("SELECT * FROM filing WHERE accession=?", accession)
    if r is None:
        raise Unclear(f"report {accession} isn't in the watch")
    return r


def _measure(store, c, accession, known=None):
    """What a report says, with every correction of the reports before it that is known."""
    b = book(store, c, _row(store, accession)["period_end"], known)
    if b.now.id != accession:
        raise Unclear(f"{accession} is not the newest report of its day ({b.now.id} is)")
    return models.measure(b, c)


def _base(store, c):
    """The report the review stands on, as things were known when it was made."""
    r = c["review"]
    known = r.get("as_of") or max(r["date"] + "T23:59:59.999Z", _row(store, r["filing"]["accession"])["accepted"])
    return _measure(store, c, r["filing"]["accession"], known)


def newest(store, c):
    """The newest report with figures: by the period it covers, and of two for one period the later one.
    Never an older one than the review stands on."""
    try:
        return book(store, c).now.id
    except Unclear:
        return c["review"]["filing"]["accession"]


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

def _fx_in_use(store, c):
    """The exchange rate of the last price, until it has moved far enough to count again."""
    last = store.buy(c["ticker"])
    used = (json.loads(last["body"]) if last and last["body"] else {}).get("fx") or c["review"].get("fx")
    r = rates.latest(store, c["report_currency"] + c["price_currency"])
    if r is None:
        raise Offline(f"no exchange rate for {c['report_currency']} yet")
    return used if used and abs(r["value"] / used - 1) < FX_STEP else r["value"]


def work_out(store, cfg, c, accession, scale=None, confirmed=False, floor=None):
    base = _base(store, c)
    m = _measure(store, c, accession)
    if m["accession"] == base["accession"] and m["reports"] == base["reports"]:
        m = base
    base_rates = _rates(store, c, base, review=True)
    now_rates = _rates(store, c, m)
    if "fx" in base_rates:
        now_rates["fx"] = _fx_in_use(store, c)
    x = models.inputs(c, base, m, base_rates, now_rates, confirmed)
    if "fx" in now_rates:
        x["fx"] = now_rates["fx"]
    margin = models.margin_of(c, scale, goals.points(store, c))
    if not confirmed and (c.get("margin") or {}).get("rule") == "scale":
        last = store.buy(c["ticker"])          # a smaller margin has to wait until the report is read, a bigger one doesn't
        margin = max(margin, json.loads(last["body"])["margin"] if last and last["body"] else 0)
    p = strike(store, c, scale, models.price_of(c, x, rate=cfg["yearly_return"], floor=floor, margin=margin), confirmed)
    return x, p, m, base, margin


def strike(store, c, scale, p, confirmed=True):
    """Take the buy price away where the scale gives none. Back it comes only once the report has been read."""
    p.no = goals.no_price(store, c, scale)
    if not p.no and not confirmed:
        last = store.buy(c["ticker"])
        p.no = (json.loads(last["body"]).get("no") or "") if last and last["body"] else ""
    if p.no:
        p.buy = None
    return p


def _floor_in_use(store, c):
    last = store.buy(c["ticker"])
    used = (json.loads(last["body"]) if last and last["body"] else {}).get("floor") or c["review"].get("floor")
    now_ = _floor(store)
    return used if used and abs(now_ - used) < FLOOR_STEP else now_


def doubts(cfg, c, m, base, x, p, last):
    """Reasons not to apply a figure before somebody has read the report."""
    lim, out = cfg["limits"], []
    was = json.loads(last["body"]) if last and last["body"] else None
    if was and was["inputs"].get("start"):
        # both with and without leaning low: leaning low must not hide that something is off
        a = was["inputs"]
        for now_, then in ((x["start"], a["start"]), (x.get("without_leaning_low", x["start"]), a.get("without_leaning_low", a["start"]))):
            if abs(now_ / then - 1) > lim["start"]:
                out.append(f"the starting figure would move {now_ / then - 1:+.0%}")
                break
    if last and last["new"] and p.buy:
        like = p.buy
        if was and was.get("margin") is not None and abs(p.margin - was["margin"]) > 0.0005 and p.margin < 1:
            like = p.buy * (1 - was["margin"]) / (1 - p.margin)        # a goal may move the margin; that is no doubt
        if abs(like / last["new"] - 1) > lim["price"]:
            out.append(f"the buy price would move {p.buy / last['new'] - 1:+.0%}")
    if last and last["new"] and not p.buy and not p.no:
        out.append("the sums give no price above zero")
    if m is base:
        return out
    for k, v in m["restated"].items():
        if abs(v) > lim["restated"]:
            out.append(f"the company changed last year's {k.replace('_', ' ')} by {v:+.1%} of the twelve months")
    out += _vanished(m, base, last)
    if m.get("shares") and base.get("shares"):
        years = max(0.25, abs((D(m["period_end"]) - D(base["period_end"])).days) / 365)
        if abs(m["shares"] / base["shares"] - 1) > lim["shares"] * max(1, years):
            out.append(f"the share count moved {m['shares'] / base['shares'] - 1:+.0%}, which may be a split or a deal")
    return out


BALANCE = {"cash", "securities_short", "securities_long", "debt_long", "debt_short", "other_debt", "own_funds"}


def _vanished(m, base, last):
    """A figure that stood in the earlier report and is gone: it may be zero now, or have another name."""
    out = []
    big = abs(m.get("free_cash_flow") or m.get("profit") or m.get("sales") or 1)
    per = (last["new"] if last and last["new"] else 0) * m["shares"]
    for k in m["absent"]:
        v = base.get(k)
        if k not in base["absent"] and isinstance(v, (int, float)) and abs(v) > (0.01 * per if k in BALANCE and per else 0.02 * big):
            out.append(f"{k.replace('_', ' ')} was {v / 1e6:,.0f} million before and isn't in the new report")
    for k in m["other_name"]:
        if k not in base["other_name"]:
            out.append(f"{k.replace('_', ' ')} stands under another name than before, which may take in money that is set aside")
    for k, v in m["gaps"].items():
        if k not in base["gaps"] and abs(v) > 0.02 * big:
            out.append(f"{k.replace('_', ' ')} stands in only one of this year's and last year's columns")
    if m.get("profit") is None and base.get("profit"):
        out.append("the profit isn't in the new report, so I can't check whether the cash is real")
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


def process_filing(store, cfg, accession, scale=None):
    """One new report, from figures to price. All of it is one change: stopped halfway, it starts again from the beginning."""
    with store.whole():
        row = _row(store, accession)
        if row["state"] != "new":
            return "done before"
        c = store.company(row["ticker"])
        t, f = c["ticker"], sec.Filing(**json.loads(row["body"]))
        top = newest(store, c)
        late = top != accession          # a correction of an older report, or an older report that came in late
        last = store.buy(t)
        x = p = m = None
        try:
            has_figures = len(json.loads(gzip.decompress(row["facts"]))) > 50
            if late and not has_figures:
                why = ["the company filed a correction without figures"]
            else:
                floor = _floor_in_use(store, c)
                x, p, m, base, margin = work_out(store, cfg, c, top, scale, floor=floor)
                why = doubts(cfg, c, m, base, x, p, last)
                if late:
                    why.insert(0, f"the company corrected its report to {f.period_end}" if f.form.endswith("/A")
                               else f"an older report, to {f.period_end}, came in late")
        except (Unclear, ZeroDivisionError) as e:
            x = p = m = None
            why = [f"a figure is missing or unclear ({e})"]
        if m is not None:
            store.run("INSERT OR REPLACE INTO measure VALUES(?,?,?,?,?)", m["accession"], t, m["period_end"], json.dumps(m), store.stamp)
        try:
            b = book(store, c, f.period_end, years=goals.needs_years(store, c))
            if b.now.id == accession:
                goals.check(store, c, b, accession, doubtful=bool(why))
        except Unclear as e:
            goals.cannot_check(store, c, accession, f, str(e))
        if late:
            goals.check_later(store, c, accession)          # figures of later reports may rest on this one
        change = moved(x, p, last) if p else []
        if c["status"] not in ("no-price", "out") and not (late and p is None):
            store.add_price(t, p.buy if p else None, p.raw if p else None, "held" if why else "provisional", "filing",
                            accession=top if p else accession, moved=change, body=_body(c, x, p, m, margin, floor) if p else None,
                            note="; ".join(why) or None)
            _say_price(store, c, f, last, p, change, why)
        _ask_reader(store, c, f, m, why, change, x, p)
        store.run("UPDATE filing SET state='done', note=? WHERE accession=?", "; ".join(why) or None, accession)
        if not why and scale:
            goals.settle(store, cfg, t, scale, f"price:{t}:{accession}")
    return "held" if why else "provisional"


def _say_price(store, c, f, last, p, change, why):
    old = last["new"] if last else None
    key = f"price:{c['ticker']}:{f.accession}"
    if why:
        store.say(key, f"{c['name']}: a new report is in, and I don't trust the sum yet. The buy price stays at "
                       f"{money(old)}.\n\nWhy: {'; '.join(why)}. It gets read first.\n{f.url}")
    elif p.buy != old:
        lines = [f"{c['name']}: buy price {money(old)} → {money(p.buy)}, provisional until the report is read.", ""]
        store.say(key, "\n".join(lines + told(change) + [f"From the {f.form} to {f.period_end}: {f.url}"]))


def _ask_reader(store, c, f, m, why, change=(), x=None, p=None):
    from .reader import job_for
    store.add_job(f"read:{f.accession}", "read", c["ticker"], job_for(c, f, m, why, change, x, p, goals.goals_of(store, c)))


def look_for_reports(store, cfg, net, scale=None):
    """Ask the SEC for every company's list, take in what is new, and work through it. One company's trouble stays its own."""
    trouble, new = [], 0
    for c in store.companies("great", "becoming", "no-price"):
        t = c["ticker"]
        try:
            new += _look_at(store, cfg, net, c, scale)
            store.tried(f"reports {t}", True)
        except Exception as e:
            trouble.append(f"{t}: {type(e).__name__} {e}")
            store.tried(f"reports {t}", False, f"{type(e).__name__}: {e}")
    store.tried("reports", not trouble, "; ".join(trouble))
    return new, trouble


def _look_at(store, cfg, net, c, scale):
    t, new = c["ticker"], 0
    seen = store.one("SELECT last_ok FROM step WHERE name=?", f"reports {t}")
    last = seen["last_ok"][:10] if seen and seen["last_ok"] else c.get("taken_in") or c["review"]["date"]
    back = (store.clock().date() - D(last)).days
    since = (store.clock().date() - timedelta(days=200 + back)).isoformat()         # after a long silence, as far back as needed
    known = {r["accession"] for r in store.all("SELECT accession FROM filing WHERE ticker=?", t)}
    letters = tuple(c.get("read_forms", ()))
    for f in reversed(sec.listing(net, c["cik"], sec.FORMS + letters, since=since)):
        if f.accession in known:
            continue
        if f.form in letters:
            _letter(store, net, c, f)
        else:
            _save_filing(store, t, f, "new")
            new += 1
    for r in store.all("SELECT * FROM filing WHERE ticker=? AND state='new' ORDER BY accepted, accession", t):
        f = sec.Filing(**json.loads(r["body"]))
        try:
            _load_facts(store, net, f)
        except (LookupError, ValueError, SyntaxError, Unclear, Gone) as e:         # none, or one nobody can read
            if store.clock() - datetime.fromisoformat(f.accepted.replace("Z", "+00:00")).astimezone(store.clock().tzinfo) < timedelta(days=WAIT_FOR_DATA):
                continue                    # the list is often a little ahead of the data; it stays new until then
            with store.whole():
                old = store.buy(t)
                store.say(f"price:{t}:{f.accession}", f"{c['name']}: a new report is in, without figures that I can read. The buy price stays at "
                                                      f"{money(old['new'] if old else None)} until somebody has read it.\n{f.url}")
                _ask_reader(store, c, f, None, ["the report has no data file"])
                store.run("UPDATE filing SET state='done', note=? WHERE accession=?", str(e)[:200], f.accession)
            continue
        process_filing(store, cfg, f.accession, scale)
    return new


def _letter(store, net, c, f):
    """Foreign companies send results as letters without a data file (6-K). Only those with results get read.
    The letter itself is often a cover page, and the results are a paper attached to it."""
    from . import text
    if f.filed < c["review"]["date"]:           # one of the same day may be news
        return _save_filing(store, c["ticker"], f, "skipped")
    papers = [f.document] + [n for n in sec.papers(net, f) if n != f.document][:6]
    found = None
    for name in papers:
        words = text.plain(net.get(f"{f.folder}/{name}"))[:40000].lower()
        if "free cash flow" in words and any(k in words for k in ("three months", "six months", "nine months", "twelve months", "quarter")):
            found = dataclasses.replace(f, document=name)
            break
    with store.whole():
        _save_filing(store, c["ticker"], found or f, "done" if found else "skipped")
        if found:
            _ask_reader(store, c, found, None, ["results came as a letter without a data file"])


# -- share prices ---------------------------------------------------------------------------------------------------------

def comparable(c, day, close):
    """The share price to hold against the buy price: less a dividend the buy price already leaves out."""
    off = sum(e["amount"] for e in c.get("events", []) if e["kind"] == "dividend" and e["date"] > day)
    return close - off, off


def look_at_prices(store, cfg, src):
    at = store.clock()
    tickers = sorted(c["ticker"] for c in store.companies("great", "becoming", "no-price"))
    if not tickers:
        return {}
    closes = src.closes(tickers, now=at)
    today = at.date().isoformat()
    # splits: a few weeks back every time, and years back once for a company that just came in
    fresh = [t for t in tickers if store.mark(f"splits:{t}") != "known"]
    asked = [r["last_ok"] for r in store.all("SELECT last_ok FROM step WHERE name LIKE 'prices %' AND last_ok IS NOT NULL") if r["last_ok"]]
    silent = (at - datetime.fromisoformat(min(asked))).days if asked else 0
    found = src.splits(tickers, (at.date() - timedelta(days=45 + silent)).isoformat(), today)
    if fresh:
        found += src.splits(fresh, (at.date() - timedelta(days=6 * 366)).isoformat(), today)
    for t, d, ratio in sorted(set(found), key=lambda s: s[1]):
        _split(store, t, d, ratio)
    for t in fresh:
        store.mark(f"splits:{t}", "known")
    for c in store.companies("great", "becoming", "no-price"):
        for e in c.get("events", []):
            if e["kind"] == "split" and e["date"] <= today:          # announced in the company file
                _announced(store, c, e, closes.get(c["ticker"]) or {}, today)
    missing, seen = [], {}
    for t in tickers:
        days = closes.get(t) or {}
        ok = bool(days) and (at.date() - D(max(days))).days <= 5
        store.tried(f"prices {t}", ok, "" if ok else getattr(src, "odd", {}).get(t) or "no price that is fresh")
        if not ok:
            missing.append(t)
            continue
        with store.whole():
            seen[t] = _take_prices(store, store.company(t), days, getattr(src, "took", {}).get(t, src.name))
    store.tried("prices", bool(seen), "no price for " + ", ".join(missing) if missing else "")
    for name, trouble in getattr(src, "state", {}).items():
        store.tried(f"source {name}", not trouble, trouble)
    return seen


def _announced(store, c, e, days, today):
    """A split somebody wrote into the company file counts once the share price shows it: announced dates slip, and often
    they name another day than the first one at the new price."""
    t = c["ticker"]
    seen = {r["day"]: r["close"] for r in store.all("SELECT day,close FROM quote WHERE ticker=? AND day>=?", t, (D(e["date"]) - timedelta(days=12)).isoformat())}
    seen = sorted({**seen, **days}.items())
    if not seen or 0.75 < e["ratio"] < 1.33:                 # nothing to see it by
        return _split(store, t, e["date"], e["ratio"])
    for (_, a), (day, b) in zip(seen, seen[1:]):
        if day >= (D(e["date"]) - timedelta(days=5)).isoformat() and abs(a / b / e["ratio"] - 1) < 0.25:
            return _split(store, t, day, e["ratio"])
    if (D(today) - D(e["date"])).days > SAME_SPLIT:
        c["events"] = [x for x in c["events"] if x != e]
        store.save_company(c)
        store.say(f"nosplit:{t}:{e['date']}", f"{c['name']}: the split announced for {e['date']} ({e['ratio']:g} for 1) never showed in the share price, so I "
                                              "have not counted it. Please look it up.")


def _take_prices(store, c, days, source):
    t = c["ticker"]
    before = store.one("SELECT * FROM quote WHERE ticker=? AND day<? ORDER BY day DESC LIMIT 1", t, min(days))
    was = before["close"] * 1.0 if before else None
    last_day = before["day"] if before else None
    for d in sorted(days):
        if was is not None:
            jump = days[d] * models.split_factor(c, last_day) / models.split_factor(c, d) / was - 1
            told_before = store.one("SELECT 1 FROM quote WHERE ticker=? AND day>=?", t, d) and store.mark(f"jump:{t}:{d}")
            if abs(jump) > JUMP and not told_before:
                store.mark(f"jump:{t}:{d}", "seen")
                store.mark(f"doubt:{t}", json.dumps({"since": last_day, "day": d, "from": was, "to": days[d]}))
        was, last_day = days[d], d
        store.run("INSERT OR REPLACE INTO quote VALUES(?,?,?,?,?)", t, d, days[d], source, store.stamp)
    day = max(days)
    _reached(store, c, day, days[day])
    return day, days[day]


def _reached(store, c, day, close):
    t, last = c["ticker"], store.buy(c["ticker"])
    doubt = json.loads(store.mark(f"doubt:{t}") or "null")
    if doubt and (D(day) - D(doubt["day"])).days > 30:       # a split would be on record by now
        store.mark(f"doubt:{t}", "")
        doubt = None
    care = (f"\n\nCareful: it went from {money(doubt['from'])} on {doubt['since']} to {money(doubt['to'])} on {doubt['day']}. That can be bad news, a split or a "
            "spin-off, and I found no split on record. After a split this buy price is wrong. Look it up first." if doubt else "")
    if not last or last["new"] is None or c["status"] == "no-price":
        look = c.get("look_again_at")
        if look and close <= look and store.mark(f"look:{t}") != "yes":
            store.mark(f"look:{t}", "yes")
            store.say(f"look:{t}:{day}", f"{c['name']} is at {money(close)}, the level to look at it again ({money(look)}). It has no buy "
                                         "price yet." + care)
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
            store.say(f"reached:{t}:{day}", text + care)
    else:
        if value > last["new"] * 1.03 and flag == "yes":
            store.mark(f"reached:{t}", "")
        if doubt and not doubt.get("said"):
            store.mark(f"doubt:{t}", json.dumps({**doubt, "said": 1}))
            store.say(f"jump:{t}:{doubt['day']}", f"{c['name']} went from {money(doubt['from'])} on {doubt['since']} to {money(doubt['to'])} on {doubt['day']}, and I found no "
                      f"split on record. Your buy price stays at {money(last['new'])}; after a split it would be wrong.")


def _split(store, t, day, ratio):
    """A split counts once: the review, the goals and the buy price go into the new shares together."""
    if not 0.01 < ratio < 100 or ratio == 1:
        return
    with store.whole():
        c = store.company(t)
        if split_known(c, day, ratio):
            return
        c.setdefault("splits", []).append({"date": day, "ratio": ratio, "counted": True})
        c["events"] = [e for e in c.get("events", []) if e["kind"] != "split" or not split_known(c, e["date"], e["ratio"])]
        r = c["review"]
        if day <= r["date"] and r.get("basis") != "watch":       # whoever wrote the file knew of it
            store.save_company(c)
            return
        models.split_review(c, ratio)
        store.save_company(c)
        for g in c.get("goals", []):
            if g.get("metric") == "fcf_per_share" or g.get("a_share"):
                store.run("UPDATE goal SET value=value/? WHERE ticker=? AND id=?", ratio, t, g["id"])
        store.mark(f"doubt:{t}", "")
        last, held = store.buy(t), store.held(t)

        def cut(row):
            body = json.loads(row["body"]) if row["body"] else None
            if body:
                for k in ("start", "net", "market_base", "without_leaning_low"):
                    if k in body["inputs"]:
                        body["inputs"][k] /= ratio
                if "shares" in body["inputs"]:
                    body["inputs"]["shares"] *= ratio
            return body
        if last:
            new = last["new"] and round(last["new"] / ratio, 2)
            store.add_price(t, new, last["raw"] and last["raw"] / ratio, last["state"], "split", accession=last["accession"],
                            moved=[{"input": "shares", "say": "share split", "old": 1, "new": ratio}], body=cut(last))
            if held:             # what was held stays held
                store.add_price(t, held["new"] and round(held["new"] / ratio, 2), held["raw"] and held["raw"] / ratio, "held", "split",
                                accession=held["accession"], body=cut(held), note=held["note"])
            if new:
                store.say(f"split:{t}:{day}", f"{c['name']} split its shares, {ratio:g} for 1. Your buy price is now {money(new)}, "
                                              f"the same as {money(last['new'])} before.")


# -- interest rates ---------------------------------------------------------------------------------------------------------------

def look_at_rates(store, cfg, net):
    currencies = {c["report_currency"] for c in store.companies() if c.get("report_currency", "USD") != "USD"} | {"EUR"}
    n = rates.fetch(store, net, currencies)
    changed, trouble = [], []
    floor = _floor(store)
    scale = json.loads(store.mark("scale") or "null")
    for t in [c["ticker"] for c in store.companies("great", "becoming")]:
        try:
            with store.whole():
                if _new_rate(store, cfg, store.company(t), floor, scale):
                    changed.append(t)
        except Exception as e:
            trouble.append(f"{t}: {type(e).__name__} {e}")
    store.tried("rates", True, "; ".join(trouble))
    return n, changed


def _new_rate(store, cfg, c, floor, scale):
    t = c["ticker"]
    last = store.buy(t)
    if not last or not last["body"] or store.held(t):
        return False
    if store.one("SELECT 1 FROM filing WHERE ticker=? AND state='new'", t):
        return False                 # a report is on its way in; the rate comes right after it
    body = json.loads(last["body"])
    used = body.get("floor") or c["review"].get("floor")
    if used is None:
        return False
    fx = None
    if c.get("report_currency", "USD") != c.get("price_currency", "USD"):
        now_fx = _fx_in_use(store, c)
        if now_fx != (body.get("fx") or c["review"].get("fx")):
            fx = now_fx
    if abs(floor - used) < FLOOR_STEP and not fx:
        return False
    acc = last["accession"]
    x, p, m, base, margin = work_out(store, cfg, c, acc, scale, confirmed=last["state"] == "confirmed", floor=floor)
    store.add_price(t, p.buy, p.raw, last["state"], "rate", accession=acc, body=_body(c, x, p, m, margin, floor), moved=[
        {"input": "treasury_10y", "say": "10-year Treasury yield", "old": round(used * 100, 2), "new": round(floor * 100, 2)}])
    if p.buy == last["new"]:
        return False
    store.say(f"rate:{t}:{store.clock().date()}", f"{c['name']}: buy price {money(last['new'])} → {money(p.buy)}. " + (
        f"The exchange rate moved, one {c['report_currency']} is {fx:.2f} dollars now." if fx else
        f"The 10-year Treasury now pays {floor:.2%}, and even the low case has to beat that."))
    return True


# -- when to do what -----------------------------------------------------------------------------------------------------------------

def market_open(at):
    t = at.astimezone(ZoneInfo("America/New_York"))
    return t.weekday() < 5 and (9, 46) <= (t.hour, t.minute) <= (16, 40)


def due(store, name, minutes):
    r = store.one("SELECT last_ok FROM step WHERE name=?", name)
    return not (r and r["last_ok"]) or store.clock() - datetime.fromisoformat(r["last_ok"]) >= timedelta(minutes=minutes)
