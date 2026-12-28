"""`python3 -m pricetopay demo`: two years in the life of the watch, played with an invented company."""
import json
from datetime import date, timedelta

from . import goals, messages, reader, sec, watch
from .invented import World

SCALE = {"margin_by_points": [[0, .60], [40, .40], [60, .25], [80, .10], [100, 0]],
         "move_up": {"points": 80, "all_must": True, "reports_in_a_row": 2},
         "move_down": {"points": 60, "or_must_lost": True, "reports_in_a_row": 1}}

GOAL = {"id": "margin", "say": "Keep 60 cents of each sales dollar after making the product, two reports in a row", "kind": "number",
        "metric": "gross_margin", "over": "quarter", "op": ">=", "value": .60, "times": 2, "must": True, "points": 45,
        "lost_when": {"op": "<", "value": .57, "times": 1}}


def play(out=print):
    w = World(growth=.02)
    old = sec.listing, sec.figures
    sec.listing, sec.figures = w.listing, w.figures
    try:
        for d in ((2026, 12, 31), (2027, 3, 31), (2027, 6, 30), (2027, 9, 30)):
            w.q[date(*d)]["cost"] = w.q[date(*d)]["sales"] * .38
        w.q[date(2027, 12, 31)]["cost"] = w.q[date(2027, 12, 31)]["sales"] * .50
        c = w.company(status="becoming", margin={"rule": "scale"}, base_points=40, goals=[GOAL])
        p = watch.add_company(w.store, w.cfg, None, c, SCALE)
        out("Example Tools is invented. So is every figure below.\n")
        out(f"{w.at:%d %b %Y}  taken into the watch as a business becoming great. Buy price {watch.money(p.buy)}.")

        def nobody(readers, prompt):
            raise reader.NoReader("switched off")

        def someone(readers, prompt):
            return "a reader", {"verdict": "agree", "why": "", "old_steps": [], "new_steps": [], "goals": [], "alarms": [],
                                "summary": "Nothing unusual."}
        said = 0
        for at, who, why in (("2027-02-25", nobody, "AI is switched off"), ("2027-05-20", nobody, "AI is still off"),
                             ("2027-05-28", someone, "AI is back"), ("2027-08-20", someone, ""), ("2027-11-20", someone, ""),
                             ("2028-02-25", someone, "")):
            w.go(at)
            n = watch.look_for_reports(w.store, w.cfg, None, SCALE)[0]
            reader.read_waiting(w.store, w.cfg, w, SCALE, ask=who)
            wait = w.store.one("SELECT count(*) n FROM job WHERE state='waiting'")["n"]
            c = w.store.company("EXMP")
            b = w.store.buy("EXMP")
            out(f"\n{w.at:%d %b %Y}  {n} new report{'s' if n != 1 else ''}{', ' + why if why else ''}. {wait} wait to be read. "
                f"Confidence {goals.points(w.store, c)} of 100, counted as {c['status']}. "
                f"Buy price {watch.money(b['new'])}, {b['state']}.")
            for m in w.store.all("SELECT text FROM message WHERE id>? ORDER BY id", said):
                lines = [x for x in m["text"].split("\n") if x and "https://" not in x]
                out("    message: " + "\n             ".join(lines))
            said = w.store.one("SELECT max(id) n FROM message")["n"] or said
    finally:
        sec.listing, sec.figures = old
    return w
