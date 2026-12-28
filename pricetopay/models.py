"""How a report's figures become the starting figure for the price.

A reader (a person or an AI) once settled a starting figure for a normal year, from one report:
the review. When a newer report comes, the same sums are run on the old and the new report, and
the review's figure moves by the difference. So the judgement stays, and only facts move it.
Until someone has read the new report, the result leans low: the smaller of the growth in free
cash flow and the growth in profit counts.
"""
from datetime import date

from .figures import Book, Unclear
from .worth import price as work_out

D = date.fromisoformat


# -- splits and share counts ----------------------------------------------------------------------

def split_factor(company, since):
    """How many of today's shares one share of that day has become."""
    k = 1.0
    for s in company.get("splits", []):
        if s["date"] > since:
            k *= s["ratio"]
    return k


def split_review(c, ratio):
    """Put everything in the company file that is counted a share into the new shares. In place."""
    def cut(d, *keys):
        for k in keys:
            if isinstance(d.get(k), (int, float)):
                d[k] = d[k] / ratio
    cut(c["review"], "start", "net")
    cut(c, "look_again_at")
    for e in c.get("events", []):
        if e["kind"] == "dividend":
            cut(e, "amount")
    if c.get("heavy"):
        c["heavy"]["shares"] *= ratio
        cut(c["heavy"], "market_base")
    if c.get("broker"):
        cut(c["broker"], "required_capital")
    for g in c.get("goals", []):
        if g.get("metric") == "fcf_per_share" or g.get("a_share"):
            cut(g, "value")
            cut(g.get("lost_when") or {}, "value")
    c.pop("published", None)


# -- what one report says -------------------------------------------------------------------------

def measure(book: Book, company):
    """The figures the price needs, as plain numbers, with where each came from."""
    model = company["model"]
    n = book.now
    out = {"accession": n.id, "form": n.filing.form, "period_end": n.end, "filed": n.filing.filed,
           "year_end": book.year.end, "parts": {}, "restated": {}, "missing": [], "absent": [], "other_name": [], "gaps": {},
           "reports": sorted(r.id for r in book.reports)}

    def take(name, number):
        out[name] = number.value
        out["parts"][name] = number.parts
        if abs(number.restated) > 0.002:
            out["restated"][name] = number.restated
        if number.absent:
            out["absent"].append(name)
        if number.other:
            out["other_name"].append(name)
        if number.gap:
            out["gaps"][name] = number.gap
        return number.value

    def optional(name, fn):
        try:
            return take(name, fn())
        except Unclear as e:
            out["missing"].append(f"{name}: {e}")
            out[name] = None
            return None

    k = split_factor(company, n.filing.filed)
    out["shares"] = take("shares", book.shares()) * k
    if model == "insurer":
        for name in ("premiums", "investment_income", "interest"):
            take(name, book.twelve(company["tags"].get(name) and name or name))
        fees = take("fees", book.twelve("fees")) if "fees" in company["tags"] else 0.0
        out["sales"] = out["premiums"] + fees
        out["fees"] = fees
        take("own_funds", book.balance("own_funds"))
        out["overhead"] = take("overhead", book.twelve("overhead")) if "overhead" in company["tags"] else 0.0
        optional("profit", lambda: book.twelve("before_tax"))
        return out
    if model == "broker":
        eps = book.twelve("earnings_a_share")
        take("earnings_a_share", eps)
        # a split between two of the reports: each part counts in today's shares
        ks = {r.id: split_factor(company, r.filing.filed) for r in book.reports}
        out["earnings_a_share"] = sum(s * v / ks[acc] for s, _, _, _, v, acc in eps.parts)
        if len({ks[p[5]] for p in eps.parts}) > 1:
            out["restated"].pop("earnings_a_share", None)
        optional("sales", lambda: book.twelve("sales"))
        optional("profit", lambda: book.twelve("before_tax"))
        return out
    take("sales", book.twelve("sales"))
    for name in ("operating_cash", "equipment", "software", "share_pay"):
        take(name, book.twelve(name))
    out["free_cash_flow"] = out["operating_cash"] - out["equipment"] - out["software"] - out["share_pay"]
    for name in ("cash", "securities_short", "securities_long", "debt_long", "debt_short", "other_debt"):
        if name == "other_debt" and name not in company.get("tags", {}):
            out[name] = 0.0
            continue
        take(name, book.balance(name))
    out["net"] = (out["cash"] + out["securities_short"] + out["securities_long"]
                  - out["debt_long"] - out["debt_short"] - out["other_debt"])
    if optional("profit", lambda: book.twelve("operating_profit")) is None:
        optional("profit", lambda: book.twelve("before_tax"))
    if model == "heavy-investor":
        take("wear", book.twelve("wear"))
        take("operating_profit", book.twelve("operating_profit"))
        out["new_leases"] = take("new_leases", book.twelve("new_leases")) if "new_leases" in company["tags"] else 0.0
    return out


# -- steps between the reported and the normal year ---------------------------------------------------

def _in_window(quarter_end, m):
    days = (D(m["period_end"]) - D(quarter_end)).days
    return -8 <= days < 357


def steps(company, m, base, key="adjustments"):
    """The reader's steps in millions, as they stand for report m. base is the report they were made on."""
    total, lines = 0.0, []
    grown = m["sales"] / base["sales"] if m.get("sales") and base.get("sales") else 1.0
    for a in company["review"].get(key, []):
        kind = a["kind"]
        if kind == "one-off":
            if "by_quarter" in a:
                x = sum(v for q, v in a["by_quarter"].items() if _in_window(q, m))
            else:
                x = a["millions"] if _in_window(a["quarter_end"], m) else 0.0
        elif kind == "until-next-report":
            x = a["millions"] if m["accession"] == base["accession"] else 0.0
        elif kind == "every-year":
            x = a["millions"] * grown
        else:
            raise Unclear(f"{company['ticker']}: unknown kind of step {kind!r}")
        total += x
        lines.append((a["name"], round(x, 1)))
    return total, lines, grown


# -- the inputs of the price ------------------------------------------------------------------------------

def _raw(company, m, base, rates):
    """(start, net, extras) from the report alone plus the reader's steps, before the unnamed rest."""
    model = company["model"]
    fx = rates.get("fx", 1.0)
    sh = m["shares"] / 1e6
    add, lines, grown = steps(company, m, base)
    if model == "free-cash-flow":
        net_add, net_lines, _ = steps(company, m, base, "net_adjustments")
        return ((m["free_cash_flow"] / 1e6 + add) / sh * fx, (m["net"] / 1e6 + net_add) / sh * fx,
                {"lines": lines, "net_lines": net_lines, "grown": grown})
    if model == "insurer":
        p = company["insurer"]
        own_add, own_lines, _ = steps(company, m, base, "own_funds_adjustments")
        own = (m["own_funds"] / 1e6 + own_add) / sh
        gain = (m["sales"] * (1 - p["cost_ratio"]) + m["investment_income"] - m["interest"] - m["overhead"]) / 1e6 + add
        earned = gain * (1 - p["tax"]) / sh
        return (earned - p["growth"] * own) * fx, 0.0, {"lines": lines, "net_lines": own_lines, "grown": grown,
                                                        "own": own * fx, "earned": earned * fx}
    if model == "broker":
        p = company["broker"]
        points = rates.get("fed_funds_year", p["rate_assumed"]) - p["rate_assumed"]
        e = m["earnings_a_share"]
        return (e * (1 - p["per_point"] * points) + add / sh) * fx, 0.0, {"lines": lines, "net_lines": [], "grown": grown,
                                                                          "earned": e * fx}
    raise Unclear(f"unknown model {model!r}")


def inputs(company, base, m, base_rates, rates, confirmed=False):
    """Inputs for worth.price from the review, the report it was made on (base) and the newest one (m)."""
    r = company["review"]
    model = company["model"]
    if model == "heavy-investor":
        return _heavy(company, base, m)
    s0, n0, x0 = _raw(company, base, base, base_rates)
    s1, n1, x1 = _raw(company, m, base, rates)
    start0, net0 = r["start"], r.get("net", 0.0)
    fx = rates.get("fx", 1.0) / base_rates.get("fx", 1.0)
    # the rest of the step nobody itemised: it grows with sales; for the balance it stays as it was
    sh0, sh1 = base["shares"], m["shares"]
    rest = (start0 - s0) * sh0 * x1["grown"] / sh1 * fx
    net_rest = (net0 - n0) * sh0 / sh1 * fx
    start = s1 + rest
    lean = None
    if m is not base and not confirmed and base.get("profit") and m.get("profit"):
        by_profit = (m["profit"] / sh1) / (base["profit"] / sh0)
        if base["profit"] > 0 and start0 * by_profit < start:
            lean = start
            start = start0 * by_profit
    out = {"start": start, "net": n1 + net_rest, "rest": rest, "lines": x1["lines"], "net_lines": x1["net_lines"]}
    if lean is not None:
        out["without_leaning_low"] = lean
    if model == "insurer":
        p = company["insurer"]
        last = p.get("growth_last", p["growth"])
        whole = start + p["growth"] * x1["own"]
        out.update(last_share=(whole - last * x1["own"]) / start, market_base=x1["own"])
    if model == "broker":
        p = company["broker"]
        out.update(last_share=1 - p["growth_last"] * p["required_capital"] / start,
                   market_base=x1["earned"])
    return out


def _heavy(company, base, m):
    """Billions. The review's totals move by what changed between the two reports."""
    h, b = company["heavy"], 1e9
    tax = h["tax"]

    def made(x):
        return (x["operating_profit"] * (1 - tax) + x["wear"]) / b
    wear = m["wear"] / base["wear"]
    up, up_short = h["upkeep"] * wear, h["upkeep_short"] * wear
    spent = ((m["equipment"] + m["new_leases"]) - (base["equipment"] + base["new_leases"])) / b
    shares = h["shares"] + (m["shares"] - base["shares"]) / b
    profit = (m["operating_profit"] / m["shares"]) / (base["operating_profit"] / base["shares"])
    now, lines, _ = steps(company, m, base)
    then, _, _ = steps(company, base, base)
    operating = h["operating"] + made(m) - made(base) + (now - then) / 1e3
    return {"operating": operating, "upkeep": up, "upkeep_short": up_short,
            "growth": max(0.0, h["growth"] + spent - (up - h["upkeep"])), "net": h["net"] + (m["net"] - base["net"]) / b,
            "shares": shares, "market_base": h["market_base"] * profit,
            "start": (operating - up) / shares, "lines": lines, "net_lines": []}


# -- the price ----------------------------------------------------------------------------------------------

def margin_of(company, scale, points=None):
    m = company.get("margin", {"rule": "none"})
    if m["rule"] == "none":
        return 0.0
    if m["rule"] == "fixed":
        return m["value"]
    if m["rule"] == "scale":
        if not scale:
            raise Unclear("the company uses the confidence scale, and there is no scale file")
        return on_scale(scale["margin_by_points"], points if points is not None else company.get("base_points", 0))
    raise Unclear(f"unknown margin rule {m['rule']!r}")


def on_scale(rows, points):
    rows = sorted(rows)
    if points <= rows[0][0]:
        return rows[0][1]
    for (a, x), (b, y) in zip(rows, rows[1:]):
        if points <= b:
            return x + (y - x) * (points - a) / (b - a)
    return rows[-1][1]


def price_of(company, x, *, rate, floor, margin):
    """A worth.Price for these inputs. extra_cut is a reader's further cut, as a share, kept in the file."""
    p = work_out(x, company["cases"], rate=rate, floor=floor, margin=margin,
                 multiple=company.get("market_multiple"), step=company.get("round_to", 5), model=company["model"])
    cut = company.get("extra_cut", 0.0)
    if cut and p.buy:
        from .worth import round_to
        p.raw *= 1 - cut
        p.buy = round_to(p.raw, company.get("round_to", 5))
    return p
