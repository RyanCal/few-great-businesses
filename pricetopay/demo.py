"""`python3 -m pricetopay demo`: the whole funnel on an invented market, from the SEC's list to a share that reaches its price.
`demo --watch` plays only the watch: two years with one company, with goals, a margin that moves, and an AI that is switched off."""
import json
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, funnel, goals, market, messages, reader, sec, watch
from .invented import World
from .invented_sec import SEC, Firm, Prices, answer
from .store import Store

# -- an invented market ---------------------------------------------------------------------------------------------------

FINE = {"management": "All directors and officers as a group own 9% of the shares. Their bonus hangs on free cash flow a share",
        "new-money": "Each dollar we have put into the business since 2020 has brought more than 20 cents a year in operating profit after tax",
        "goes-on": "Without acquisitions, the number of units sold rose 6%, and most of that came from new customers",
        "limits": "No customer accounts for more than 2% of sales, and no supplier for more than 5% of what we buy",
        "honest": "There are no legal proceedings that matter to the company"}


def firms():
    """Thirty companies. Six have a story, the others are there to be sorted out."""
    L = [
        Firm(1, "QFEN", "Quillfen Valves", {2026: {"growth": .07}}, worst=(.25, .025), says={
            **FINE, "moat": "A valve of ours that has been approved for a plant can't be replaced without approving the plant again, and 97% of our customers of 2016 still buy from us",
            "goal": "Of the customers we had a year ago, 97% bought again", "why": "Its valves are approved with the plant they sit in, and 97% of its customers of 2016 still buy.",
            "what": "Sells valves to chemical plants.", "against": "Few new plants are being built."}),
        Firm(2, "BRIN", "Brindlecote Software", {2020: {"sales": 300, "growth": .14, "margin": .22}, 2026: {"growth": -.08, "margin": .07, "equity": 900, "debt": 700, "cash": 60},
                                                2027: {"growth": -.06, "margin": .04}}, first=2020, worst=(.35, .02), says={
            **FINE, "moat": "It takes a clinic about a year to move its patient files to another program, and 94% of the clinics renewed", "goal": "Of all clinics, 94% renewed their contract",
            "why": "A clinic needs a year to leave it, and 94% renew.", "what": "Runs the patient files of small clinics.", "against": "It has only six years to show."}),
        Firm(3, "MDYK", "Morrowdyke Labels", {}, answers={"moat": False}, says={
            **FINE, "moat": "Each order is offered anew, and customers often change printers to save a few cents", "why": "Its customers change printers to save a few cents.",
            "what": "Prints labels for food makers."}),
        Firm(4, "TSLY", "Tessaly Pumps", {}, falls=("honest",), says={
            **FINE, "moat": "Our pumps run for twenty years, and 80% of our sales are parts for pumps already sold", "why": "80% of its sales are parts for pumps it sold before.",
            "honest": "A putative class action by shareholders claims that the company hid returns of faulty pumps in its accounts of 2025. The company denies it",
            "honest, second look": "shareholders are suing over its accounts of 2025, and the first reader passed over it", "what": "Makes pumps for water works."}),
        Firm(5, "OSTR", "Osterwick Coatings", {2014: {"growth": .02, "margin": .085, "equity": 900}, 2024: {"growth": .05, "margin": .13}, 2025: {"growth": .08, "margin": .17},
                                              2026: {"growth": .20, "margin": .24, "equity": 900}}, worst=(.30, .02), says={
            **FINE, "moat": "Aircraft makers name our coating in their drawings, and it takes three years to have another one approved", "goal": "Our coating is named in the drawings of 41 aircraft types",
            "why": "Its coating is named in the drawings of 41 aircraft types.", "what": "Makes coatings for aircraft.", "against": "Two aircraft makers decide a lot."}),
        Firm(6, "FENB", "Fennimarsh Savings", {}, sic=6022, says=FINE),
        Firm(7, "WICK", "Wickersley Lamps", {2026: {"growth": -.25, "margin": .02}}, says={**FINE, "moat": "Our lamps are known in every hotel"}),
    ]
    for i in range(8, 31):
        n = i % 5
        years = [{"margin": .03, "gross": .15, "equity": 900}, {"growth": .01, "margin": .09, "equity": 1500}, {"equity": 4000, "growth": .03}, {"growth": .02, "margin": .06},
                 {"debt": 3500, "margin": .10}][n]
        L.append(Firm(i, f"INV{i}", f"Invented Company {i}", {(2024 if i % 7 == 0 else 2014): years}, first=2024 if i % 7 == 0 else 2014, forms="none" if i % 11 == 0 else "us"))
    return L


def cli_scale(cfg):
    from .cli import first_scale, scale_of
    first_scale(cfg)
    return scale_of(cfg)


class Play:
    """The invented market with a clock, the program's own database, and a reader that can be out of reach."""

    def __init__(self, folder=None, at="2026-12-01", market_of=None):
        self.at = datetime.fromisoformat(at + "T15:00:00+00:00")
        self.folder = Path(folder or tempfile.mkdtemp())
        self.cfg = config.load(self.folder / "config.toml")
        self.cfg["market"].update(on=True, a_day=20)
        self.cfg["contact"] = "me@example.com"
        self.firms = market_of or firms()
        self.sec, self.prices = SEC(self.firms, self.clock), Prices(self.firms)
        self.store = Store(self.cfg["data"] / "watch.db", clock=self.clock)
        self.market = market.Market(self.cfg["data"], self.clock)
        self.scale = cli_scale(self.cfg)
        self.left = 10 ** 9                 # questions the reader still answers before its limit is reached
        self._answer = answer(self.firms)
        self.said = 0
        for i in range(1500):
            self.store.run("INSERT OR IGNORE INTO rate VALUES('treasury_10y',?,4.5,'invented')", (self.at.date() + timedelta(days=1000 - i)).isoformat())
        goals.new_scale(self.store, self.cfg, self.scale)

    def clock(self):
        return self.at

    def go(self, day):
        self.at = datetime.fromisoformat(day + "T15:00:00+00:00")

    def ask(self, readers, question):
        if self.left <= 0:
            raise reader.NoReader("its limit is reached")
        self.left -= 1
        return self._answer(readers, question)

    def run(self):
        """What the timers do on a real computer: the market, the reports of the list, the prices, the readers."""
        if self.store.mark("screened"):
            funnel.look_at_market(self.store, self.cfg, self.market, self.sec)
        else:
            funnel.start(self.store, self.cfg, self.market, self.sec, lambda x: None)
        watch.look_for_reports(self.store, self.cfg, self.sec, self.scale)
        self.read()
        watch.look_at_prices(self.store, self.cfg, self.prices)

    def read(self):
        reader.read_waiting(self.store, self.cfg, self.sec, self.scale, 50, ask=self.ask)
        funnel.work(self.store, self.cfg, self.market, self.sec, self.scale, 50, ask=self.ask, src=self.prices)

    def messages(self):
        new = self.store.all("SELECT id,text FROM message WHERE id>? ORDER BY id", self.said)
        self.said = new[-1]["id"] if new else self.said
        return [m["text"] for m in new]


def play_funnel(out=print):
    w = Play()
    out("An invented market of 30 companies, an invented SEC and a reader that is a script. The code is the real one.\n")
    seen = 0

    def tell(title):
        nonlocal seen
        n = funnel.counts(w.store)
        out(f"\n{w.at:%d %b %Y}  {title}")
        out(f"    {sum(n.values())} companies: {n['unknown']} can't be checked, {n['failed']} failed, {n['near']} missed by one test, "
            f"{n['judge'] + n['challenge'] + n['price']} wait for a reader, {n['no']} turned down, {n['other']} need another sum, {n['list']} on the list, {n['left']} left it")
        way = {}
        for r in w.store.all("SELECT m.*,p.name FROM move m JOIN place p USING(cik) WHERE m.id>? ORDER BY m.id", seen):
            seen = r["id"]
            way.setdefault(r["cik"], []).append(r)
        for L in way.values():
            was, r = L[0]["was"], L[-1]
            if was == r["now"]:
                out(f"    {r['name']}: read again, and still {funnel.PLACES[was]}")
            elif was is not None or r["now"] == "judge":
                out(f"    {r['name']}: {funnel.PLACES.get(was, 'new')} → {funnel.PLACES[r['now']]}. {r['reason'][:210]}{'...' if len(r['reason']) > 210 else ''}")
        for m in w.messages():
            if not m.startswith(tuple(f"{f.name} is new on the list" for f in w.firms)) and " leaves the list" not in m:
                out("    message: " + "\n             ".join(x for x in m.split("\n") if x and "https://" not in x))
    funnel.start(w.store, w.cfg, w.market, w.sec, lambda x: None)
    tell("Steps 1 and 2: every company at the SEC, through the screen")
    w.left = 9
    w.read()
    tell("Steps 3 to 5: a reader judges, a second one attacks, code sets the price. Then the reader's limit is reached")
    w.go("2027-02-24")
    w.run()
    tell("Step 7: the yearly reports are in, and all 30 go through the screen again. The reader is still out of reach")
    w.left = 10 ** 9
    w.go("2027-02-26")
    w.run()
    tell("The reader is back and takes up what waited")
    for day in ("2027-05-10", "2027-08-10", "2027-11-10"):
        w.go(day)
        w.run()
    w.messages()
    w.go("2028-02-24")
    w.run()
    tell("Another year's reports")
    for week, times in enumerate((20, 16.5, 13.5, 11, 9)):
        w.prices.times = times
        w.go(str(date(2028, 3, 3) + timedelta(days=7 * week)))
        watch.look_at_prices(w.store, w.cfg, w.prices)
    tell("Step 6: share prices fall")
    out("")
    for c in w.store.companies("great", "becoming"):
        b = w.store.buy(c["ticker"])
        out(f"On the list: {c['name']}, {c['status']}, buy price {watch.money(b['new'] if b else None)}, confidence {goals.points(w.store, c)} of 100.")
    out("\nWhat you've seen is how it works, not how well it picks. docs/METHOD.md says what the tests are worth and what they aren't.")
    return w


# -- only the watch -------------------------------------------------------------------------------------------------------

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
