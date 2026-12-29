"""Step 2, the screen: plain sums over every company's yearly figures. No opinions, no network.

A door is a list of tests and how many of them have to hold. Every company gets one answer at every door: passed,
missed by one test, failed, or can't be checked, and always the reason in words. A figure that is missing is never a
failed test. The doors below can be replaced by your own, in data/screen.json.
"""
import json
from datetime import date, timedelta
from statistics import median

from .proven import nine_tests

D = date.fromisoformat
OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
PASSED, NEAR, FAILED, UNKNOWN = "passed", "missed by one", "failed", "can't be checked"

DOORS = [
    {"id": "proven", "say": "Proven over ten years", "sums": "ten years", "need": 9, "tests": [
        {"id": "bad-years", "say": "years without free cash flow", "op": "<=", "value": 1},
        {"id": "return-middle", "say": "return on capital, the middle year", "op": ">=", "value": .15, "as": "%"},
        {"id": "return-worst", "say": "return on capital, the third worst year", "op": ">=", "value": .10, "as": "%"},
        {"id": "sales-growth", "say": "sales growth a year", "op": ">=", "value": .05, "as": "%"},
        {"id": "fcf-growth", "say": "free cash flow growth a year", "op": ">=", "value": .06, "as": "%"},
        {"id": "debt", "say": "net debt in years of free cash flow", "op": "<=", "value": 4},
        {"id": "margin-held", "say": "the newest operating margin against its own middle", "op": ">=", "value": .80, "as": "%"},
        {"id": "new-money", "say": "return on new money", "op": ">=", "value": .15, "as": "%"},
        {"id": "margin", "say": "operating margin, the middle year", "op": ">=", "value": .08, "as": "%"}]},
    # the same nine questions over the last six years, which is what docs/METHOD.md counts confidence with
    {"id": "becoming", "say": "Becoming great, on its last six years", "sums": "six years", "need": 7, "must": ["debt"],
     "sales_from": 50e6, "tests": [
        {"id": "bad-years", "say": "years without free cash flow", "op": "<=", "value": 1},
        {"id": "return-middle", "say": "return on capital, the middle year", "op": ">=", "value": .15, "as": "%"},
        {"id": "return-worst", "say": "return on capital, the second worst year", "op": ">=", "value": .10, "as": "%"},
        {"id": "sales-growth", "say": "sales growth a year", "op": ">=", "value": .05, "as": "%"},
        {"id": "fcf-growth", "say": "free cash flow growth a year", "op": ">=", "value": .06, "as": "%"},
        {"id": "debt", "say": "net debt in years of free cash flow", "op": "<=", "value": 4},
        {"id": "margin-held", "say": "the newest operating margin against its own middle", "op": ">=", "value": .80, "as": "%"},
        {"id": "new-money", "say": "return on new money", "op": ">=", "value": .15, "as": "%"},
        {"id": "margin", "say": "operating margin, the middle year", "op": ">=", "value": .08, "as": "%"}]},
]


class Blind(Exception):
    """The figures don't allow an answer. The message says which one is missing."""


class Old(Blind):
    """It has stopped reporting."""


def doors(folder=None):
    p = folder / "screen.json" if folder else None
    if p is None or not p.exists():
        return DOORS
    L = json.loads(p.read_text())
    bad = check(L)
    if bad:
        from .checks import Mistake
        raise Mistake(f"{p}: " + "; ".join(bad))
    return L


def check(L):
    """What is wrong with a list of doors, in words."""
    if not isinstance(L, list) or not L:
        return ["a screen is a list of doors"]
    out = []
    for d in L:
        known = SUMS.get(d.get("sums")) if isinstance(d, dict) else None
        if not known or not d.get("id") or not d.get("say") or not isinstance(d.get("tests"), list) or not d["tests"]:
            out.append(f"a door needs id, say, tests, and `sums`, one of {', '.join(SUMS)}")
            continue
        out += [f"door {d['id']}: I don't know `{k}`" for k in d if k not in ("id", "say", "sums", "need", "must", "sales_from", "tests")]
        ids = [t.get("id") for t in d["tests"]]
        for t in d["tests"]:
            if t.get("id") not in NAMES or t.get("op") not in OPS or not isinstance(t.get("value"), (int, float)) or not t.get("say"):
                out.append(f"door {d['id']}, test {t.get('id')!r}: needs an id out of {', '.join(NAMES)}, say, op (>= or <=) and a value")
        if not 1 <= d.get("need", 0) <= len(ids) or any(m not in ids for m in d.get("must", [])):
            out.append(f"door {d['id']}: `need` is how many tests have to hold, and `must` names tests of this door")
    return out


# -- the sums ----------------------------------------------------------------------------------------------------------

NAMES = ("bad-years", "return-middle", "return-worst", "sales-growth", "fcf-growth", "debt", "margin-held", "new-money", "margin")


def _ends(y, today, least, most):
    """The last business years that hang together, the oldest first."""
    ends = sorted(y["years"])[-most:]
    if not ends:
        raise Blind("it reports no yearly sales or no operating cash flow, like most banks, funds and shells")
    long_ago = (D(today) - timedelta(days=570)).isoformat()
    if ends[-1] < long_ago:
        if any(x and x[0] >= long_ago for x in y["latest"].values()):         # its balances go on, so it hasn't stopped
            raise Blind(f"it still reports, but gives its yearly sales or operating cash flow since {ends[-1]} a name this program doesn't know")
        raise Old(f"its last yearly report is from {ends[-1]}")
    if len(ends) < least:
        raise Blind(f"it has reported {len(ends)} full year{'s' if len(ends) != 1 else ''}, and this takes {least}")
    if any((D(b) - D(a)).days > 470 for a, b in zip(ends, ends[1:])):
        raise Blind("a year is missing between its yearly reports")         # a new end of the business year may leave up to 15 months
    return ends


def ten_years(y, today):
    """The nine figures over eight to eleven business years, the answers of tests that have none, and the years."""
    ends = _ends(y, today, 8, 11)
    Y = [y["years"][e] for e in ends]

    def g(a, k):
        return a.get(k) or 0
    if g(Y[0], "sales") <= 0 or g(Y[-1], "sales") <= 0:
        raise Blind("a year without sales")
    A = []
    for a in Y:
        op, pre = a.get("operating_income"), a.get("pretax_income")
        if op is None and pre is not None:
            op = pre + g(a, "interest")
        rate = min(max(a["tax"] / pre, 0), .35) if pre and pre > 0 and a.get("tax") is not None else .21
        A.append({"op": op, "after_tax": None if op is None else op * (1 - rate), "sales": g(a, "sales"),
                  "fcf": a["operating_cash"] - g(a, "equipment") - g(a, "software") - g(a, "share_pay"),
                  "capital": None if a.get("equity") is None else a["equity"] + g(a, "long_debt") + g(a, "short_debt")
                  - g(a, "cash") - g(a, "short_investments") - g(a, "long_investments"),
                  "put_in": g(a, "equipment") + g(a, "software") - g(a, "depreciation") + g(a, "deals")})
    if any(a["after_tax"] is None for a in A[-6:]):
        raise Blind("it reports neither an operating profit nor a profit before tax")
    n, known = len(A) - 1, [a for a in A if a["after_tax"] is not None]
    funded = [a for a in known if a["capital"] is not None]
    if A[-1]["capital"] is None or len(funded) < 6:
        raise Blind("it doesn't report its own funds in every year")
    # hardly any capital in the business: the return on it has no upper limit
    returns = [9.99 if a["capital"] <= .02 * a["sales"] and a["after_tax"] > 0 else a["after_tax"] / a["capital"] if a["capital"] > 0 else -1 for a in funded]
    margins = [a["op"] / a["sales"] for a in known if a["sales"] > 0]
    first, last = sum(a["fcf"] for a in A[:3]) / 3, sum(a["fcf"] for a in A[-3:]) / 3
    rise, money = known[-1]["after_tax"] - known[0]["after_tax"], sum(a["put_in"] for a in known[1:-1])
    t, newest = y["ttm"], Y[-1]

    def now(k):
        return t.get(k) or g(newest, k)
    fcf = now("operating_cash") - (t["equipment"] if t.get("operating_cash") and t.get("equipment") else g(newest, "equipment")) - now("software") - now("share_pay")
    debt = net_debt(y, (D(ends[-1]) - timedelta(days=200)).isoformat())
    return {"bad-years": sum(a["fcf"] <= 0 for a in A), "return-middle": median(returns), "return-worst": sorted(returns)[min(2, len(returns) - 1)],
            "sales-growth": (A[-1]["sales"] / A[0]["sales"]) ** (1 / n) - 1,
            "fcf-growth": (last / first) ** (1 / (len(A) - 3)) - 1 if first > 0 and last > 0 else None,
            "debt": debt / fcf if fcf > 0 else None, "margin-held": margins[-1] / median(margins) if median(margins) > 0 else None,
            "new-money": rise / money if money > 0 else (9.99 if rise > 0 else -1), "margin": median(margins)}, {}, ends


def net_debt(y, since=""):
    """From the newest balance. A line last seen before `since` is gone: paid back, or sold."""
    def v(k):
        x = y["latest"].get(k)
        return (x[1] or 0) if x and x[0] >= since else 0
    return v("long_debt") + v("short_debt") - v("cash") - v("short_investments")


def six_years(y, today):
    """The nine tests of proven.py on the last six business years, four at the least."""
    ends = _ends(y, today, 4, 6)
    found = nine_tests([y["years"][e] for e in ends])
    if found is None:
        raise Blind("it reports neither an operating profit nor a profit before tax, or no own funds")
    values, says = dict(zip(NAMES, (t[2] for t in found["tests"]))), dict(zip(NAMES, (t[1] for t in found["tests"])))
    if _fcf(y["years"][ends[-1]]) <= 0:
        values["debt"] = None               # no free cash flow to pay it from
    return values, says, ends


SUMS = {"ten years": ten_years, "six years": six_years}


# -- the answers ---------------------------------------------------------------------------------------------------------

def show(t, v):
    if v is None:
        return {"debt": "no free cash flow to pay it from", "margin-held": "no margin in the middle year"}.get(t["id"], "no free cash flow to grow from")
    if t.get("as") == "%":
        return "no limit" if v >= 9.9 else f"{v:.0%}"
    return f"{v:.0f}" if v == round(v) else f"{v:.1f}"


def ask(door, y, today):
    """One company at one door: {result, reason, held, tests: [{id, say, value, held, line}], ends}."""
    try:
        values, says, ends = SUMS[door["sums"]](y, today)
        sales = y["years"][ends[-1]].get("sales") or 0
        if sales < door.get("sales_from", 0):
            raise Blind(f"it sells for {sales / 1e6:,.0f} million a year, and this door starts at {door['sales_from'] / 1e6:,.0f}")
    except Blind as e:
        return {"door": door["id"], "result": UNKNOWN, "reason": str(e), "held": 0, "tests": [], "ends": [], "old": isinstance(e, Old)}
    tests = []
    for t in door["tests"]:
        v = values[t["id"]]
        # no figure here means a growth from nothing, or a debt without free cash flow to pay it: that is an answer, not a missing figure
        held = bool(says.get(t["id"])) if v is None else bool(OPS[t["op"]](v, t["value"]))
        tests.append({"id": t["id"], "say": t["say"], "value": v, "held": held, "shown": show(t, v),
                      "line": f"{'at least' if t['op'] == '>=' else 'at most'} {show(t, t['value'])}"})
    held, must = sum(t["held"] for t in tests), [t for t in tests if t["id"] in door.get("must", []) and not t["held"]]
    missed = [t for t in tests if not t["held"]]
    if held >= door["need"] and not must:
        result = PASSED
        reason = f"{held} of {len(tests)} tests hold" + (f". Not yet: {_list(missed)}" if missed else "")
    elif [t["id"] for t in missed] == ["new-money"] and any(y["years"][e].get("depreciation") is None for e in ends):
        result, reason = UNKNOWN, f"{held} of {len(tests)} tests hold, and the last can't be told: it doesn't report its depreciation in every year"
    else:
        near = held >= door["need"] - 1 and len(must) <= 1 and (held >= door["need"] or not must or door["need"] == len(tests))
        result = NEAR if near else FAILED
        reason = f"{held} of {len(tests)} tests hold, {door['need']} asked. Missed: {_list(must or missed)}"
    return {"door": door["id"], "result": result, "reason": reason, "held": held, "tests": tests, "ends": ends}


def _fcf(a):
    return (a.get("operating_cash") or 0) - (a.get("equipment") or 0) - (a.get("software") or 0) - (a.get("share_pay") or 0)


def _list(tests):
    return "; ".join(f"{t['say']}, {t['shown']}" + (f" against {t['line']}" if t["value"] is not None else "") for t in tests)


BEST = {PASSED: 0, NEAR: 1, FAILED: 2, UNKNOWN: 3}


def company(doors_, y, today):
    """One company at all doors. The best answer counts, and of two passed doors the one that comes first."""
    answers = [ask(d, y, today) for d in doors_]
    need = {d["id"]: d["need"] for d in doors_}
    # among doors it hasn't passed, the one it is closest to tells the most
    return min(answers, key=lambda a: (BEST[a["result"]], 0 if a["result"] == PASSED else need[a["door"]] - a["held"], list(need).index(a["door"]))), answers
