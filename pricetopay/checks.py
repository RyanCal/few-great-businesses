"""Mistakes in a file, found before they become a price. Every message says what to change."""
import re
from datetime import date

from .figures import BALANCES, FLOWS
from .worth import present_value


STATUS = ("great", "becoming", "no-price", "out")
MODELS = ("free-cash-flow", "insurer", "broker", "heavy-investor")
KINDS = ("one-off", "every-year", "until-next-report")
METRICS = {"sales_growth", "sales_growth_3y", "gross_margin", "operating_margin", "fcf_margin", "fcf_per_share", "fcf_per_share_growth",
           "return_on_capital", "return_on_new_money_3y", "share_count_growth", "share_pay_to_sales", "equipment_to_sales",
           "research_to_sales", "net_debt_to_fcf", "proven_tests_met", *(f"proven_test_{i}" for i in range(1, 10))}
OPS = (">=", ">", "<=", "<")


KNOWN = {
    "file": "format ticker name cik status model report_currency price_currency round_to why review cases market_multiple margin base_points goals "
            "events splits tags notes insurer broker heavy extra_cut look_again_at published read_forms taken_in",
    "review": "date by floor fx start net start_why filing adjustments net_adjustments own_funds_adjustments as_of basis notes",
    "review.filing": "form accession period_end filed",
    "margin": "rule value", "published": "buy date",
    "case": "g1 g2 forever lost earns fades short life long return_after growth_spending stakes why",
    "step": "name millions kind quarter_end by_quarter source quote note",
    "event": "date kind amount ratio note",
    "scale": "format written margin_by_points move_up move_down move_on goals no_price_below no_price_if_failed notes",
    "goal": "id say kind metric over op value times by must points lost_when question where now source_of_line a_share note",
    "lost_when": "op value times",
    "insurer": "cost_ratio growth growth_last tax", "broker": "growth_last per_point rate_assumed required_capital",
    "heavy": "growth market_base net operating shares tax upkeep upkeep_short",
    "tags": " ".join((*FLOWS, *BALANCES, "shares premiums investment_income fees overhead new_leases other_debt earnings_a_share")),
}
KNOWN = {k: set(v.split()) for k, v in KNOWN.items()}


class Mistake(ValueError):
    pass


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def day(v):
    try:
        return isinstance(v, str) and len(v) == 10 and bool(date.fromisoformat(v))
    except ValueError:
        return False


def odd(d, kind, where):
    """A field nobody reads is a field somebody misspelt."""
    if not isinstance(d, dict):
        return [f"{where} has to be an object"]
    return [f"{where}: I don't know the field `{k}`" for k in d if k not in KNOWN[kind]]


def goals(L, where):
    out, seen = [], set()

    def bad(g, what):
        out.append(f"{where}, goal {g.get('id', '?')!r}: {what}")
    for g in L:
        if not g.get("id") or g["id"] in seen:
            bad(g, "needs an id of its own")
        seen.add(g.get("id"))
        if not g.get("say"):
            bad(g, "needs `say`, the goal in words")
        if not num(g.get("points", 0)) or g.get("points", 0) < 0:
            bad(g, "`points` has to be a number, zero or more")
        if not isinstance(g.get("times", 1), int) or g.get("times", 1) < 1:
            bad(g, "`times` has to be a whole number, 1 or more")
        if g.get("by") and not day(g["by"]):
            bad(g, "`by` has to be a day like 2028-12-31")
        lost = g.get("lost_when")
        out += odd(g, "goal", f"{where}, goal {g.get('id', '?')!r}")
        if lost:
            out += odd(lost, "lost_when", f"{where}, goal {g.get('id', '?')!r}, lost_when")
            if not isinstance(lost.get("times", 1), int) or lost.get("times", 1) < 1:
                bad(g, "`lost_when.times` has to be a whole number, 1 or more")
        if g.get("kind") == "read":
            if not g.get("question"):
                bad(g, "a goal of kind `read` needs a `question`")
        elif g.get("kind") == "number":
            if g.get("metric") not in METRICS and not str(g.get("metric", "")).startswith("tag:"):
                bad(g, f"doesn't know the metric {g.get('metric')!r}")
            if g.get("op") not in OPS or not num(g.get("value")):
                bad(g, "needs `op` (>=, >, <= or <) and a number as `value`")
            if g.get("over", "ttm") not in ("quarter", "ttm", "year"):
                bad(g, "`over` has to be quarter, ttm or year")
            if lost and (lost.get("op") not in OPS or not num(lost.get("value"))):
                bad(g, "`lost_when` needs `op` and `value`")
        else:
            bad(g, "`kind` has to be number or read")
    return out


def scale_file(s):
    out = []
    rows = s.get("margin_by_points") or []
    if len(rows) < 2 or not all(len(r) == 2 and num(r[0]) and num(r[1]) and 0 <= r[1] < 1 for r in rows):
        out.append("scale: `margin_by_points` needs two rows or more of [points, margin], a margin like 0.30")
    elif any(b[1] > a[1] for a, b in zip(sorted(rows), sorted(rows)[1:])):
        out.append("scale: more points must never ask for a bigger margin")
    up, down = s.get("move_up") or {}, s.get("move_down") or {}
    if not num(up.get("points")) or not num(down.get("points")) or down["points"] >= up["points"]:
        out.append("scale: `move_up` and `move_down` need `points`, and going down has to sit below going up")
    if s.get("move_on", "report") not in ("report", "year"):
        out.append("scale: `move_on` has to be report or year")
    out += goals(s.get("goals", []), "scale")
    out += [f"scale: I don't know the field `{k}`" for k in s if k not in KNOWN["scale"]]
    if s.get("no_price_below") is not None and not (num(s["no_price_below"]) and 0 <= s["no_price_below"] <= 100):
        out.append("scale: `no_price_below` has to be points, 0 to 100")
    must = s.get("no_price_if_failed", [])
    if not (isinstance(must, list) and all(isinstance(x, str) for x in must)):
        out.append("scale: `no_price_if_failed` has to be a list of goal ids")
    if out:
        raise Mistake("; ".join(out))


def company_file(c, scale=None, today=None):
    from .watch import Refused
    if not isinstance(c, dict):
        raise Refused("the file holds no company")
    t, out = c.get("ticker", "?"), []

    def need(ok, what):
        if not ok:
            out.append(what)
    for k in ("ticker", "name", "cik", "status", "model", "review", "cases", "why"):
        need(k in c, f"`{k}` is missing")
    if out:
        raise Refused(f"{t}: " + "; ".join(out))
    need(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", str(t)), "`ticker` has to be in capitals, as the exchange writes it")
    need(isinstance(c["cik"], int), "`cik` has to be the company's number at the SEC, without quotes")
    need(c["status"] in STATUS, f"`status` has to be one of {', '.join(STATUS)}")
    need(c["model"] in MODELS, f"`model` has to be one of {', '.join(MODELS)}")
    need(num(c.get("round_to", 5)) and c.get("round_to", 5) > 0, "`round_to` has to be above zero")
    r = c["review"]
    f = r.get("filing") or {}
    out += odd(c, "file", "file") + odd(c.get("tags") or {}, "tags", "tags") + odd(r, "review", "review") + odd(f, "review.filing", "review.filing")
    for k in ("margin", "published", "insurer", "broker", "heavy"):
        if c.get(k):
            out += odd(c[k], k, k)
    need(not today or not day(r.get("date")) or r["date"] <= today, "`review.date` lies in the future")
    need(day(r.get("date")), "`review.date` has to be a day like 2026-12-28")
    need(re.fullmatch(r"\d{10}-\d\d-\d{6}", str(f.get("accession"))), "`review.filing.accession` has to look like 0001234567-26-000123")
    need(day(f.get("period_end")), "`review.filing.period_end` has to be a day")
    if c["model"] != "heavy-investor":
        need(num(r.get("start")), "`review.start` has to be a number, a share")
        need(num(r.get("net", 0)), "`review.net` has to be a number, a share")
    need(r.get("floor") is None or (num(r["floor"]) and 0 <= r["floor"] < 0.3), "`review.floor` is a yield like 0.0503")
    for k in ("adjustments", "net_adjustments", "own_funds_adjustments"):
        names = set()
        for a in r.get(k, []):
            out += odd(a, "step", f"step {a.get('name')!r}")
            n = a.get("name")
            need(n and n not in names, f"every step in `{k}` needs a name of its own")
            names.add(n)
            need(a.get("kind") in KINDS, f"step {n!r}: `kind` has to be one of {', '.join(KINDS)}")
            if "by_quarter" in a:
                need(all(day(q) and num(v) for q, v in a["by_quarter"].items()), f"step {n!r}: `by_quarter` needs days and numbers")
            else:
                need(num(a.get("millions")), f"step {n!r}: `millions` has to be a number")
                need(a.get("kind") != "one-off" or day(a.get("quarter_end")), f"step {n!r}: a one-off needs `quarter_end`")
    for name in ("low", "middle", "high"):
        k = c["cases"].get(name)
        if not isinstance(k, dict):
            out.append(f"`cases.{name}` is missing")
            continue
        out += odd(k, "case", f"case {name}")
        for g, lo, hi in (("g1", -0.5, 0.5), ("g2", -0.5, 0.5), ("forever", -0.2, 0.05), ("lost", 0, 1)):
            v = k.get(g, 0 if g == "lost" else None)
            need(num(v) and lo <= v <= hi, f"`cases.{name}.{g}` has to lie between {lo} and {hi}; 7% is 0.07")
    if c["model"] != "heavy-investor" and not any("cases" in x or "case " in x for x in out):
        low, middle, high = (present_value(1, c["cases"][k], 0.09) for k in ("low", "middle", "high"))
        need(low <= middle <= high, "the low case has to be worth no more than the middle one, and the middle one no more than the high one")
    m = c.get("market_multiple")
    need(m is None or (num(m) and 0 < m < 200), "`market_multiple` has to be a number above zero, or null")
    mg = c.get("margin", {"rule": "none"})
    need(mg.get("rule") in ("none", "fixed", "scale"), "`margin.rule` has to be none, fixed or scale")
    if mg.get("rule") == "fixed":
        need(num(mg.get("value")) and 0 <= mg["value"] < 1, "`margin.value` has to be like 0.30")
    if mg.get("rule") == "scale":
        need(scale, "the margin rule is `scale`, and there is no scale.json in the data folder")
        need(num(c.get("base_points", 0)) and 0 <= c.get("base_points", 0) <= 100, "`base_points` has to lie between 0 and 100")
    for e in c.get("events", []):
        out += odd(e, "event", f"event of {e.get('date')}")
        need(e.get("kind") in ("dividend", "split") and day(e.get("date")), "every event needs `kind` (dividend or split) and `date`")
        need(num(e.get("amount" if e.get("kind") == "dividend" else "ratio")), f"event of {e.get('date')}: the number is missing")
    if c["model"] in ("insurer", "broker", "heavy-investor"):
        key = {"insurer": "insurer", "broker": "broker", "heavy-investor": "heavy"}[c["model"]]
        need(isinstance(c.get(key), dict), f"the model needs `{key}`")
    out += goals(c.get("goals", []), "file")
    if out:
        raise Refused(f"{t}: " + "; ".join(out))


def debt_twice(c):
    """Net debt is taken off, and nothing says that the interest on it was put back. A hint, not a refusal: the start may have been worked out before interest."""
    r = c["review"]
    said = " ".join(a["name"] for a in r.get("adjustments", [])) + " " + str(r.get("start_why") or "")
    if c["model"] == "free-cash-flow" and (r.get("net") or 0) < 0 and "interest" not in said.lower():
        return ("Net debt is taken off, and no step in `adjustments` puts the interest back. If `start` comes after interest, the debt counts twice. "
                "If it doesn't, say so in `start_why`")


def can_ask(c):
    if not c["contact"]:
        raise Mistake(f"{c['file']}: put your own mail address in `contact`. The SEC wants to know who runs a program that reads its reports, and turns "
                      "away those that don't say. It goes to the SEC and nowhere else")


def settings(c):
    """c is the finished config."""
    from zoneinfo import ZoneInfo
    out = []
    try:
        ZoneInfo(c["timezone"])
    except Exception:
        out.append(f"timezone {c['timezone']!r} is not known; write it like Europe/Berlin")
    if c["contact"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", str(c["contact"])):
        out.append("contact has to be a mail address, or the path of a file that holds one")
    q = c["quiet"]
    if not (isinstance(q, list) and len(q) == 2 and all(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(x)) for x in q)):
        out.append('quiet has to be two times, like ["21:30", "08:00"]')
    if not num(c["yearly_return"]) or not 0.01 < c["yearly_return"] < 0.5:
        out.append("yearly_return has to be like 0.09")
    for k, v in c["limits"].items():
        if not num(v) or not 0 < v < 1:
            out.append(f"limits.{k} has to lie between 0 and 1; 15% is 0.15")
    if c["messages"]["to"] not in ("print", "telegram"):
        out.append(f"messages.to has to be print or telegram, not {c['messages']['to']!r}")
    if c["messages"]["to"] == "telegram" and not c["messages"]["env"]:
        out.append("messages.env has to name the file with the bot's key")
    p = c["prices"]
    for where, x in [("prices", p)] + ([("prices.second", p["second"])] if p["second"] else []):
        if not isinstance(x, dict) or x.get("source") not in ("alpaca", "file", "command"):
            out.append(f"{where}.source has to be alpaca, file or command")
        elif x["source"] == "file" and not x.get("file"):
            out.append(f"{where}.file has to name the file with the prices")
        elif x["source"] == "command" and not (isinstance(x.get("command"), list) and x["command"]):
            out.append(f"{where}.command has to be a list, like [\"python3\", \"my_prices.py\"]")
    if isinstance(p["second"], dict):
        out += [f"I don't know the setting prices.second.{k}" for k in p["second"] if k not in ("source", "env", "file", "command", "name")]
        if p["second"] and (p["second"].get("name") or p["second"].get("source")) == (p["name"] or p["source"]):
            out.append("the two price sources need different names")
    if not num(p["agree"]) or not 0 < p["agree"] < 0.5:
        out.append("prices.agree has to be like 0.03: how far the two sources may lie apart")
    m = c["market"]
    for k, least in (("a_day", 0), ("most", 1), ("reader_text", 20000)):
        if not isinstance(m[k], int) or isinstance(m[k], bool) or m[k] < least:
            out.append(f"market.{k} has to be a whole number, {least} or more")
    if not isinstance(m["on"], bool) or not num(m["margin_without_scale"]) or not 0 <= m["margin_without_scale"] < 1:
        out.append("market.on has to be true or false, and market.margin_without_scale a share like 0.30")
    if not all(isinstance(v, int) and v >= 1 for v in m["look_again"].values()) or set(m["look_again"]) != {"no", "good", "no limits"}:
        out.append("market.look_again counts yearly reports, 1 or more, for `no`, `good` and `no limits`")
    for r in c["readers"]:
        if not (isinstance(r, dict) and r.get("name") and isinstance(r.get("command"), list) and r["command"]):
            out.append("every reader needs a name and a command, a list like [\"claude\", \"-p\"]")
        elif not set(r.get("for", ["read"])) <= {"read", "judge", "challenge", "price"}:
            out.append(f"reader {r['name']}: `for` can name read, judge, challenge and price")
    if out:
        raise Mistake(f"{c['file']}: " + "; ".join(out))
