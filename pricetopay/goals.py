"""What a business has to prove, checked against each report; and what that does to the margin."""
import json
from datetime import date

from .figures import Book, Unclear

OPS = {">=": lambda a, b: a >= b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, "<": lambda a, b: a < b}
D = date.fromisoformat


# -- metrics ---------------------------------------------------------------------------------------

def _span(b, key, over, back=0):
    if over == "quarter":
        if back:
            older = [r for r in b.reports if (D(b.now.end) - D(r.end)).days >= 350]
            b = Book(older, b.tags)
        q = b.quarter(key)
        if q is None:
            raise Unclear(f"no quarter figure for {key}")
        return q.value
    if over == "year":
        y = Book([r for r in b.reports if r.end <= b.year.end], b.tags)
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
    r = b.now
    if back:
        older = [x for x in b.reports if (D(b.now.end) - D(x.end)).days >= 365 * back - 15]
        if not older:
            raise Unclear("the reports don't go back far enough")
        r = older[0]
    v = {k: b.balance(k, r).value for k in ("own_funds", "debt_long", "debt_short", "cash", "securities_short", "securities_long")}
    return v["own_funds"] + v["debt_long"] + v["debt_short"] - v["cash"] - v["securities_short"] - v["securities_long"]


def value_of(b, metric, over="ttm", split=lambda filed: 1.0):
    """One metric from a Book. Raises Unclear when the reports don't give it."""
    def growth(fn):
        new, old = fn(0), fn(1)
        if old <= 0:
            raise Unclear("the year before was zero or less, so there is no growth rate")
        return new / old - 1

    def shares(back=0):
        r = b.now
        if back:
            older = [x for x in b.reports if (D(b.now.end) - D(x.end)).days >= 350]
            if not older:
                raise Unclear("no report from a year before")
            r = older[0]
        return b.shares(r).value * split(r.filing.filed)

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

def check(store, c, b, accession, doubtful=False):
    """Write down what this report says about every goal the code can check itself."""
    from .models import split_factor
    for g in c.get("goals", []):
        if g["kind"] != "number":
            continue
        if g.get("over") == "year" and not b.now.filing.annual:
            continue
        try:
            v = value_of(b, g["metric"], g.get("over", "ttm"), lambda filed: split_factor(c, filed))
            ok, note = int(OPS[g["op"]](v, g["value"])), "waits for a reader" if doubtful else None
        except (Unclear, ZeroDivisionError) as e:
            v, ok, note = None, None, str(e)
        store.run("INSERT OR REPLACE INTO goal VALUES(?,?,?,?,?,?,?)", c["ticker"], g["id"], accession, b.now.end, v, ok, note)


def _run_of(rows, test):
    n = 0
    for r in rows:
        if r["value"] is None or not test(r["value"]):
            break
        n += 1
    return n


def state_of(store, c, g):
    """met, open, lost or missed; and in words how far it is."""
    rows = store.all("SELECT * FROM goal WHERE ticker=? AND id=? AND (note IS NULL OR note NOT LIKE 'waits%') "
                     "ORDER BY period_end DESC", c["ticker"], g["id"])
    was = store.one("SELECT state FROM goal_state WHERE ticker=? AND id=?", c["ticker"], g["id"])
    was = was["state"] if was else "open"
    times = g.get("times", 1)
    if g["kind"] == "number":
        def ok(v):
            return OPS[g["op"]](v, g["value"])
    else:
        rows = [r for r in rows if r["ok"] is not None]

        def ok(v):
            return v == 1
        rows = [dict(value=r["ok"]) for r in rows]
    n = _run_of(rows, ok)
    if n >= times:
        return "met", f"{n} in a row, {times} asked"
    lost = g.get("lost_when")
    if was == "met":
        if lost and g["kind"] == "number":
            if _run_of(rows, lambda v: OPS[lost["op"]](v, lost["value"])) >= lost.get("times", 1):
                return "lost", "it fell back"
            return "met", "inside the gap, still counts"
        if lost and _run_of(rows, lambda v: v == 0) >= lost.get("times", 1):
            return "lost", "it fell back"
        return ("met", "still counts") if not rows or lost else ("lost", "it fell back")
    if g.get("by") and store.clock().date().isoformat() > g["by"]:
        return "missed", f"not reached by {g['by']}"
    return ("lost" if was == "lost" else "open"), f"{n} in a row, {times} asked"


def points(store, c, scale=None):
    """Confidence: the base points plus those of the goals met now, at most 100."""
    met = {r["id"] for r in store.all("SELECT id FROM goal_state WHERE ticker=? AND state='met'", c["ticker"])}
    return min(100, c.get("base_points", 0) + sum(g.get("points", 0) for g in c.get("goals", []) if g["id"] in met))


def settle(store, cfg, ticker, scale, to):
    """After a report: new goal states, then the status, then the margin and the price that follow.

    Runs inside the change that brought the report in, so a goal and its price can't come apart.
    What there is to say goes into that report's own message, `to`."""
    c = store.company(ticker)
    if not c.get("goals"):
        return
    with store.whole():
        said = update(store, c, scale)
        if c.get("margin", {}).get("rule") == "scale" and c["status"] != "no-price":
            said += _price_after(store, cfg, store.company(ticker), scale)
        if said:
            store.say_more(to, f"{c['name']}: a report is in.", "\n".join(said))


def update(store, c, scale):
    """Goal states and status as the reports in the store have them. Returns what there is to say."""
    ticker, said = c["ticker"], []
    first = store.mark(f"first:{ticker}") != "done"
    for g in c.get("goals", []):
        old = store.one("SELECT state FROM goal_state WHERE ticker=? AND id=?", ticker, g["id"])
        old = old["state"] if old else "open"
        new, note = state_of(store, c, g)
        store.run("INSERT INTO goal_state VALUES(?,?,?,?,?) ON CONFLICT(ticker,id) DO UPDATE SET state=excluded.state, "
                  "note=excluded.note, since=CASE WHEN state!=excluded.state THEN excluded.since ELSE since END",
                  ticker, g["id"], new, store.stamp, note)
        if new != old and not first:
            word = {"met": "Goal met", "lost": "Goal lost again", "missed": "Goal missed", "open": "Goal open again"}[new]
            said.append(f"{word}: {g['say']}.")
    store.mark(f"first:{ticker}", "done")
    move = _move(store, c, scale, points(store, c))
    return said + ([move] if move else [])


def _move(store, c, scale, pts):
    t = c["ticker"]
    states = {r["id"]: r["state"] for r in store.all("SELECT id,state FROM goal_state WHERE ticker=?", t)}
    must = [g["id"] for g in c["goals"] if g.get("must")]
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
    if not last or not last["body"] or store.held(t):
        return []
    was = json.loads(last["body"])["margin"]
    pts = points(store, c)
    aim = margin_of(c, scale, pts)
    if abs(aim - was) < 0.0005:
        return []
    words = f"Its confidence is now {pts} of 100, which asks for a safety margin of {aim:.0%} instead of {was:.0%}."
    if aim < was and last["state"] != "confirmed":
        return [words + " The smaller margin counts once the report has been read."]
    acc, floor = watch.newest(store, c), watch._floor_in_use(store, c)
    x, p, m, base, margin = watch.work_out(store, cfg, c, acc, scale, confirmed=last["state"] == "confirmed", floor=floor)
    store.add_price(t, p.buy, p.raw, last["state"], "goal", accession=acc, body=watch._body(c, x, p, m, margin, floor),
                    moved=watch.moved(x, p, last))
    return [words + (f" Buy price {watch.money(last['new'])} → {watch.money(p.buy)}." if p.buy != last["new"] else "")]
