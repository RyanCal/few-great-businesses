"""What a business has to prove, checked against each report; and what that does to the margin."""
import json
from datetime import date

from . import sec
from .figures import Book, Unclear

OPS = {">=": lambda a, b: a >= b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, "<": lambda a, b: a < b}
D = date.fromisoformat


# -- metrics ---------------------------------------------------------------------------------------

def _span(b, key, over, back=0):
    if over == "quarter":
        if back:
            b = b.older(back)
        q = b.quarter(key)
        if q is None:
            raise Unclear(f"no quarter figure for {key}")
        return q.value
    if over == "year":
        y = Book([r for r in b.reports if r.end <= b.year.end], b.tags, b.currency)
        return y.twelve(key, back).value
    return b.twelve(key, back).value


def _gross(b, over, back=0):
    try:
        g = _span(b, "gross_profit", over, back)
        if g:
            return g
    except Unclear:
        pass
    cost = _span(b, "cost_of_sales", over, back)
    if not cost:
        raise Unclear("neither gross profit nor cost of sales is reported")
    return _span(b, "sales", over, back) - cost


def _fcf(b, over, back=0):
    return (_span(b, "operating_cash", over, back) - _span(b, "equipment", over, back)
            - _span(b, "software", over, back) - _span(b, "share_pay", over, back))


def _after_tax(b, back=0):
    op = _span(b, "operating_profit", "ttm", back)
    pre, tax = _span(b, "before_tax", "ttm", back), _span(b, "tax", "ttm", back)
    rate = min(max(tax / pre, 0), 0.35) if pre > 0 else 0.21
    return op * (1 - rate) if op > 0 else op


def _capital(b, back=0):
    r = b.older(back).now if back else b.now
    v = {k: b.balance(k, r).value for k in ("own_funds", "debt_long", "debt_short", "cash", "securities_short", "securities_long")}
    return v["own_funds"] + v["debt_long"] + v["debt_short"] - v["cash"] - v["securities_short"] - v["securities_long"]


def business_years(b, most=6):
    """The last business years as the newest yearly report that shows each has them, oldest first. A young company's first
    yearly report also shows a year or two before it: they count too, as far as every figure is there."""
    yearly = [r for r in b.reports if r.filing.annual]
    ends = sorted({r.end for r in yearly}, reverse=True)
    before = {f.end for r in yearly for tag in ("us-gaap:NetCashProvidedByUsedInOperatingActivities", "us-gaap:NetIncomeLoss",
                                                "ifrs-full:ProfitLoss") for f in r.by_tag.get(tag, ())
              if not f.dims and f.start and 340 <= f.days <= 385 and all(abs((D(f.end) - D(e)).days) > 60 for e in ends)
              and f.end < ends[-1]}
    out = [_business_year(b, yearly, end) for end in ends[:most]]
    for end in sorted(before, reverse=True)[:most - len(out)]:
        if (D(out[-1]["end"]) - D(end)).days > 385:
            break
        try:
            out.append(_business_year(b, yearly, end))
        except Unclear:
            break
    return out[::-1]


FLOWS_OF_A_YEAR = {"sales": "sales", "operating_income": "operating_profit", "pretax_income": "before_tax", "interest": "interest", "tax": "tax",
                   "operating_cash": "operating_cash", "equipment": "equipment", "software": "software", "share_pay": "share_pay",
                   "depreciation": "wear", "deals": "deals"}
BALANCES_OF_A_YEAR = {"equity": "own_funds", "long_debt": "debt_long", "short_debt": "debt_short", "cash": "cash",
                      "short_investments": "securities_short", "long_investments": "securities_long"}
NEEDED = {"sales", "operating_cash", "equipment", "share_pay", "equity", "cash"}


def _business_year(b, yearly, end):
    y = {"end": end}
    for name, key in {**FLOWS_OF_A_YEAR, **BALANCES_OF_A_YEAR}.items():
        got = None
        for last_resort in (False, True):          # the usual name in any report goes before another name in the newest
            for r in yearly:
                got = got or b._get(r, key, last_resort, end=end, **({"days": 365} if name in FLOWS_OF_A_YEAR else {}))
        if got is None and name in NEEDED:
            raise Unclear(f"no {key.replace('_', ' ')} for the year to {end}")
        y[name] = got[0] if got else None
    return y


def _proven(b, early=False, test=None):
    from .proven import nine_tests
    years = business_years(b)
    if early:           # nine months or more of a new year are in: the last twelve months stand for it
        keys = {"operating_income": "operating_profit", "pretax_income": "before_tax", "depreciation": "wear"}
        last = {n: b.twelve(keys.get(n, n)).value for n in ("sales", "tax", "operating_cash", "equipment", "software", "share_pay",
                                                            "deals", "interest", *keys)}
        for n, k in (("equity", "own_funds"), ("long_debt", "debt_long"), ("short_debt", "debt_short"), ("cash", "cash"),
                     ("short_investments", "securities_short"), ("long_investments", "securities_long")):
            last[n] = b.balance(k).value
        years = years[-5:] + [last]
    # nine_tests counts a missing tax or wear as zero. That would let a test fail or pass on nothing, so those say so instead
    blind = {}
    for y in years:
        if y.get("depreciation") is None:
            blind.update({8: "no depreciation"})
        if y.get("tax") is None:
            blind.update({2: "no tax", 3: "no tax", 8: "no tax"})
        if y.get("operating_income") is None and y.get("pretax_income") is not None and y.get("interest") is None:
            blind.update({k: "neither operating profit nor interest" for k in (2, 3, 7, 8, 9)})
    found = nine_tests(years)
    if found is None:
        raise Unclear(f"the nine tests need at least four full years, and the reports at hand give {len(years)}")
    if test is None and blind or test in blind:
        raise Unclear(f"{blind.get(test) or next(iter(blind.values()))} in one of the years")
    return found


def early_reading(b):
    """(tests met, of nine) with the running year in, or None. For showing only: it moves nothing."""
    if b.now.filing.annual or b.so_far() < 250:
        return None
    try:
        return _proven(b, early=True)["met"]
    except (Unclear, ZeroDivisionError):
        return None


def value_of(b, metric, over="ttm", split=lambda filed: 1.0):
    """One metric from a Book. Raises Unclear when the reports don't give it."""
    def growth(fn):
        new, old = fn(0), fn(1)
        if old <= 0:
            raise Unclear("the year before was zero or less, so there is no growth rate")
        return new / old - 1

    def shares(back=0):
        r = b.older(back).now if back else b.now
        return b.shares(r).value * split(r.filing.filed)

    if metric == "proven_tests_met":
        return _proven(b)["met"]
    if metric.startswith("proven_test_"):
        k = int(metric[12:])
        return int(_proven(b, test=k)["tests"][k - 1][1])
    if metric.startswith("tag:"):
        tag = metric[4:]
        f = b.now.pick(tag)
        if f is not None and over == "quarter":
            return f.value
        return _span(b, tag, over)
    if metric == "sales_growth":
        return growth(lambda k: _span(b, "sales", over, k))
    if metric == "sales_growth_3y":
        new, old = b.twelve("sales").value, b.twelve("sales", 3).value
        return (new / old) ** (1 / 3) - 1
    if metric == "gross_margin":
        return _gross(b, over) / _span(b, "sales", over)
    if metric == "operating_margin":
        return _span(b, "operating_profit", over) / _span(b, "sales", over)
    if metric == "fcf_margin":
        return _fcf(b, over) / _span(b, "sales", over)
    if metric == "fcf_per_share":
        return _fcf(b, over) / shares()
    if metric == "fcf_per_share_growth":
        return growth(lambda k: _fcf(b, over, k) / shares(k))
    if metric == "return_on_capital":
        cap = _capital(b)
        if cap <= 0:
            raise Unclear("it runs on other people's money (capital is zero or less), so this can't be measured")
        return _after_tax(b) / cap
    if metric == "return_on_new_money_3y":
        put = _capital(b) - _capital(b, 3)
        if put <= 0:
            raise Unclear("no new money went in over three years")
        return (_after_tax(b) - _after_tax(b, 3)) / put
    if metric == "share_count_growth":
        return shares() / shares(1) - 1
    if metric == "share_pay_to_sales":
        return _span(b, "share_pay", over) / _span(b, "sales", over)
    if metric == "equipment_to_sales":
        return (_span(b, "equipment", over) + _span(b, "software", over)) / _span(b, "sales", over)
    if metric == "research_to_sales":
        return _span(b, "research", over) / _span(b, "sales", over)
    if metric == "net_debt_to_fcf":
        f = _fcf(b, "ttm")
        if f <= 0:
            raise Unclear("free cash flow is zero or less")
        v = {k: b.balance(k).value for k in ("debt_long", "debt_short", "cash", "securities_short", "securities_long")}
        return (v["debt_long"] + v["debt_short"] - v["cash"] - v["securities_short"] - v["securities_long"]) / f
    raise Unclear(f"unknown metric {metric!r}")


# -- checking ------------------------------------------------------------------------------------------

def goals_of(store, c):
    """The goals every company on the scale shares, from scale.json, and then its own."""
    if (c.get("margin") or {}).get("rule") != "scale":
        return c.get("goals", [])
    own = c.get("goals", [])
    shared = json.loads(store.mark("scale") or "{}").get("goals", [])
    return [g for g in shared if g["id"] not in {x["id"] for x in own}] + own


def _yearly(g):
    return g.get("over") == "year" or str(g.get("metric", "")).startswith("proven_test")


def needs_depth(store, c):
    return any(str(g.get("metric", "")).endswith("_3y") for g in goals_of(store, c))


def needs_years(store, c):
    return any(str(g.get("metric", "")).startswith("proven_test") for g in goals_of(store, c))


def check(store, c, b, accession, doubtful=False):
    """Write down what this report says about every goal the code can check itself."""
    from .models import split_factor
    if needs_years(store, c):
        n = early_reading(b)
        store.mark(f"early:{c['ticker']}", "" if n is None else f"{n} of 9 proven tests, early, to {b.now.end}")
    for g in goals_of(store, c):
        if g["kind"] != "number":
            continue
        if _yearly(g) and not b.now.filing.annual:
            continue
        try:
            v = value_of(b, g["metric"], g.get("over", "ttm"), lambda filed: split_factor(c, filed))
            ok, note = int(OPS[g["op"]](v, g["value"])), "waits for a reader" if doubtful else None
        except (Unclear, ZeroDivisionError) as e:
            v, ok, note = None, None, str(e)
        store.run("INSERT OR REPLACE INTO goal VALUES(?,?,?,?,?,?,?)", c["ticker"], g["id"], accession, b.now.end, v, ok, note)


def cannot_check(store, c, accession, f, why):
    """The report is in, and its goals can't be told from it: that has to show, or two good reports around it look like a row."""
    for g in goals_of(store, c):
        if g["kind"] == "number" and (f.annual or not _yearly(g)):
            store.run("INSERT OR REPLACE INTO goal VALUES(?,?,?,?,?,?,?)", c["ticker"], g["id"], accession, f.period_end, None, None, why[:200])


def check_later(store, c, corrected):
    """An older report was corrected: the later ones may say something else about the goals now."""
    from . import watch
    old = watch._row(store, corrected)
    for r in store.all("SELECT * FROM filing WHERE ticker=? AND facts IS NOT NULL AND period_end>? ORDER BY period_end, accepted", c["ticker"], old["period_end"]):
        try:
            b = watch.book(store, c, r["period_end"], years=needs_years(store, c))
            if b.now.id != r["accession"]:
                continue
            had = {g["id"]: g for g in store.all("SELECT * FROM goal WHERE ticker=? AND accession=?", c["ticker"], b.now.id)}
            check(store, c, b, b.now.id)
        except Unclear:
            continue
        for g in store.all("SELECT * FROM goal WHERE ticker=? AND accession=?", c["ticker"], b.now.id):
            was = had.get(g["id"])
            if was and (was["note"] or "").startswith("waits"):
                store.run("UPDATE goal SET note=? WHERE ticker=? AND id=? AND accession=?", was["note"], c["ticker"], g["id"], b.now.id)
            elif was and was["ok"] != g["ok"]:       # counts once somebody has read the correction
                store.run("UPDATE goal SET note=? WHERE ticker=? AND id=? AND accession=?", f"waits for a reader of {corrected}", c["ticker"], g["id"], b.now.id)


def forget_after(store, ticker, accession):
    """A company file stands on an older report than the watch: what the newer ones said about the goals comes again with them."""
    newer = store.all("SELECT accession,seen FROM filing WHERE ticker=? AND accepted>(SELECT accepted FROM filing WHERE accession=?)", ticker, accession)
    if not newer:
        return
    for f in newer:
        store.run("DELETE FROM goal WHERE ticker=? AND accession=?", ticker, f["accession"])
    since = min(f["seen"] for f in newer)
    store.run("UPDATE goal_state SET state=CASE state WHEN 'lost' THEN 'met' ELSE 'open' END WHERE ticker=? AND since>=? AND state!='open'", ticker, since)


RULE = ("kind", "metric", "over", "op", "value", "times", "lost_when", "question")


def forget_changed(store, ticker, old, new):
    """A goal with another rule is another goal, whatever its name. Both lists hold the shared goals too."""
    was = {g["id"]: [g.get(k) for k in RULE] for g in old}
    for g in new:
        if g["id"] in was and was[g["id"]] != [g.get(k) for k in RULE]:
            store.run("DELETE FROM goal WHERE ticker=? AND id=?", ticker, g["id"])
            store.run("DELETE FROM goal_state WHERE ticker=? AND id=?", ticker, g["id"])


def new_scale(store, cfg, scale):
    """scale.json changed: the shared goals, the points and the margins follow for every company on the scale."""
    from . import watch
    before = store.mark("scale")
    if scale is None or before == json.dumps(scale):
        return []
    out = []
    for c in store.companies("great", "becoming"):
        t = c["ticker"]
        if (c.get("margin") or {}).get("rule") != "scale":
            continue
        with store.whole():
            forget_changed(store, t, json.loads(before or "{}").get("goals", []), scale.get("goals", []))
            store.mark("scale", json.dumps(scale))
            look_back(store, c, watch.newest(store, c))
            said = _price_after(store, cfg, c, scale)
            if said:
                store.say(f"scale:{t}:{store.stamp}", f"{c['name']}: the scale changed.\n\n" + "\n".join(said))
                out.append(t)
            store.mark("scale", before or "{}")          # until every company is through
    store.mark("scale", json.dumps(scale))
    return out


def _run_of(rows, test):
    n = 0
    for r in rows:
        if r["value"] is None or not test(r["value"]):
            break
        n += 1
    return n


def state_of(store, c, g):
    """met, open, lost or missed; and in words how far it is."""
    rows, seen = [], set()
    for r in store.all("SELECT g.* FROM goal g LEFT JOIN filing f USING(accession) WHERE g.ticker=? AND g.id=? "
                       "ORDER BY g.period_end DESC, f.accepted DESC", c["ticker"], g["id"]):
        if r["period_end"] not in seen:          # a correction takes the place of what it corrects
            seen.add(r["period_end"])
            waits = (r["note"] or "").startswith("waits")
            rows.append({"value": None if waits else r["value"], "ok": None if waits else r["ok"], "note": r["note"]})
    was = store.one("SELECT state FROM goal_state WHERE ticker=? AND id=?", c["ticker"], g["id"])
    was = was["state"] if was else "open"
    times = g.get("times", 1)
    if was == "met" and rows and rows[0]["value"] is None and g["kind"] == "number":
        return "met", f"can't be checked in the newest report ({rows[0]['note']}), still counts"
    known = [r for r in rows if r["value"] is not None]
    if g["kind"] == "number":
        def ok(v):
            return OPS[g["op"]](v, g["value"])
    else:
        rows = known = [dict(value=r["ok"], note=None) for r in rows if r["ok"] is not None]

        def ok(v):
            return v == 1
    n = _run_of(rows, ok)
    if n >= times:
        return "met", f"{n} in a row, {times} asked"
    lost = g.get("lost_when")
    if was == "met":
        if lost and g["kind"] == "number":
            if _run_of(known, lambda v: OPS[lost["op"]](v, lost["value"])) >= lost.get("times", 1):
                return "lost", "it fell back"
            return "met", "inside the gap, still counts"
        if lost and _run_of(known, lambda v: v == 0) >= lost.get("times", 1):
            return "lost", "it fell back"
        if lost or not known or ok(known[0]["value"]):       # not enough known in a row is no reason to take it away
            return "met", "still counts"
        return "lost", "it fell back"
    if g.get("by") and store.clock().date().isoformat() > g["by"]:
        return "missed", f"not reached by {g['by']}"
    if rows and rows[0]["value"] is None and g["kind"] == "number":
        return ("lost" if was == "lost" else "open"), f"can't be checked in the newest report ({rows[0]['note']})"
    return ("lost" if was == "lost" else "open"), f"{n} in a row, {times} asked"


def points(store, c, scale=None):
    """Confidence: the base points plus those of the goals met now, at most 100."""
    met = {r["id"] for r in store.all("SELECT id FROM goal_state WHERE ticker=? AND state='met'", c["ticker"])}
    return min(100, c.get("base_points", 0) + sum(g.get("points", 0) for g in goals_of(store, c) if g["id"] in met))


def no_price(store, c, scale):
    """Why the scale gives this company no buy price at all, or nothing: too little confidence, or a goal it can't do without
    fails. What can't be told is no failure."""
    if (c.get("margin") or {}).get("rule") != "scale" or not scale:
        return ""
    pts, least = points(store, c), scale.get("no_price_below")
    if least is not None and pts < least:
        return f"its confidence is {pts} of 100, and below {least} it gets no buy price"
    for g in goals_of(store, c):
        if g["id"] in scale.get("no_price_if_failed", []):
            r = store.one("SELECT g.ok FROM goal g LEFT JOIN filing f USING(accession) WHERE g.ticker=? AND g.id=? AND g.ok IS NOT NULL "
                          "ORDER BY g.period_end DESC, f.accepted DESC LIMIT 1", c["ticker"], g["id"])
            if r and not r["ok"]:
                return f"it fails a goal it can't do without: {g['say']}"
    return ""


def settle(store, cfg, ticker, scale, to):
    """After a report: new goal states, then the status, then the margin and the price that follow.

    Runs inside the change that brought the report in, so a goal and its price can't come apart.
    What there is to say goes into that report's own message, `to`."""
    c = store.company(ticker)
    if not goals_of(store, c):
        return
    with store.whole():
        said = update(store, c, scale)
        if c.get("margin", {}).get("rule") == "scale" and c["status"] != "no-price":
            said += _price_after(store, cfg, store.company(ticker), scale)
        if said:
            store.say_more(to, f"{c['name']}: a report is in.", "\n".join(said))


def look_back(store, c, upto):
    """For a company that just came in: check its goals against the reports before, each as known on its day."""
    from . import watch
    L = store.all("SELECT accession,form,period_end,accepted FROM filing WHERE ticker=? AND facts IS NOT NULL AND form NOT LIKE '%/A' AND accepted<="
                  "(SELECT accepted FROM filing WHERE accession=?) ORDER BY accepted DESC", c["ticker"], upto)
    want = [r["accession"] for r in L[:6]] + [r["accession"] for r in [x for x in L if x["form"] in sec.ANNUAL][:3]]
    for r in reversed(L):
        if r["accession"] in want:
            try:
                b = watch.book(store, c, r["period_end"], r["accepted"], years=True)
            except Unclear:
                continue
            if b.now.id == r["accession"]:
                open_ = store.one("SELECT 1 FROM job WHERE key=? AND state!='done'", "read:" + r["accession"])
                check(store, c, b, r["accession"], doubtful=bool(open_ and store.held(c["ticker"])))
    update(store, c, None)


def update(store, c, scale):
    """Goal states and status as the reports in the store have them. Returns what there is to say.
    Without a scale the status stays as it is."""
    ticker, said, blind = c["ticker"], [], []
    first = store.mark(f"first:{ticker}") != "done"
    top = store.one("SELECT accession FROM filing WHERE ticker=? AND facts IS NOT NULL ORDER BY period_end DESC, accepted DESC LIMIT 1", ticker)
    for g in goals_of(store, c):
        old = store.one("SELECT state FROM goal_state WHERE ticker=? AND id=?", ticker, g["id"])
        old = old["state"] if old else "open"
        new, note = state_of(store, c, g)
        store.run("INSERT INTO goal_state VALUES(?,?,?,?,?) ON CONFLICT(ticker,id) DO UPDATE SET state=excluded.state, "
                  "note=excluded.note, since=CASE WHEN state!=excluded.state THEN excluded.since ELSE since END",
                  ticker, g["id"], new, store.stamp, note)
        if new != old and not first:
            word = {"met": "Goal met", "lost": "Goal lost again", "missed": "Goal missed", "open": "Goal open again"}[new]
            said.append(f"{word}: {g['say']}.")
        r = store.one("SELECT * FROM goal WHERE ticker=? AND id=? ORDER BY period_end DESC LIMIT 1", ticker, g["id"])
        if g["kind"] == "number" and r and r["value"] is None and top and r["accession"] == top["accession"]:
            blind.append(r["note"])
    store.mark(f"first:{ticker}", "done")
    if blind:
        said.append(f"{len(blind)} goal{'s' if len(blind) > 1 else ''} can't be checked in this report ({blind[0]}). "
                    "What was met before still counts.")
    if scale is None:
        return said
    move = _move(store, c, scale, points(store, c))
    return said + ([move] if move else [])


def _move(store, c, scale, pts):
    t = c["ticker"]
    states = {r["id"]: r["state"] for r in store.all("SELECT id,state FROM goal_state WHERE ticker=?", t)}
    must = [g["id"] for g in goals_of(store, c) if g.get("must")]
    newest = store.one("SELECT form FROM filing WHERE ticker=? AND facts IS NOT NULL ORDER BY period_end DESC, accepted DESC LIMIT 1", t)
    if scale.get("move_on") == "year" and newest and newest["form"] not in sec.ANNUAL:
        return ""
    last = store.one("SELECT max(period_end) p FROM goal WHERE ticker=?", t)["p"] or ""
    up, down = scale["move_up"], scale["move_down"]
    if c["status"] == "becoming":
        good = pts >= up["points"] and (not up.get("all_must") or all(states.get(i) == "met" for i in must))
        want, need, word = "great", up.get("reports_in_a_row", 1), "up"
    elif c["status"] == "great":
        good = pts < down["points"] or (down.get("or_must_lost") and any(states.get(i) == "lost" for i in must))
        want, need, word = "becoming", down.get("reports_in_a_row", 1), "down"
    else:
        return ""
    seen = json.loads(store.mark(f"streak:{t}") or '{"word":"","ends":[]}')
    ends = (seen["ends"] if seen["word"] == word else []) if good else []
    if good and last not in ends:
        ends.append(last)
    if len(ends) < need:
        store.mark(f"streak:{t}", json.dumps({"word": word, "ends": ends}))
        return ""
    store.mark(f"streak:{t}", json.dumps({"word": "", "ends": []}))
    c["status"] = want
    store.save_company(c)
    return ("With that it now counts as a great business." if want == "great" else
            "With that it is back among the businesses still becoming great.")


def _price_after(store, cfg, c, scale):
    from . import watch
    from .models import margin_of
    t = c["ticker"]
    last = store.buy(t)
    held = store.held(t)
    if not last or not last["body"]:
        return []
    was = json.loads(last["body"])["margin"]
    pts = points(store, c)
    aim = margin_of(c, scale, pts)
    no, had = no_price(store, c, scale), json.loads(last["body"]).get("no") or ""
    if abs(aim - was) < 0.0005 and bool(no) == bool(had):
        return []
    words = (f"It gets no buy price now: {no}." if no and not had else f"It gets a buy price again: its confidence is {pts} of 100." if had and not no else
             f"Its confidence is now {pts} of 100, which asks for a safety margin of {aim:.0%} instead of {was:.0%}.")
    if (had and not no or aim < was and bool(no) == bool(had)) and (held or last["state"] != "confirmed"):
        return [words + (" The smaller margin" if aim < was and bool(no) == bool(had) else " That") + " counts once the report has been read."]
    acc, floor = last["accession"], watch._floor_in_use(store, c)
    x, p, m, base, margin = watch.work_out(store, cfg, c, acc, scale, confirmed=last["state"] == "confirmed", floor=floor)
    store.add_price(t, p.buy, p.raw, last["state"], "goal", accession=acc, body=watch._body(c, x, p, m, margin, floor),
                    moved=watch.moved(x, p, last))
    if held:                # the newest report still waits to be read
        store.add_price(t, held["new"], held["raw"], "held", "goal", accession=held["accession"], body=json.loads(held["body"] or "null"), note=held["note"])
    return [words + (f" Buy price {watch.money(last['new'])} → {watch.money(p.buy)}." if p.buy != last["new"] else "")]
