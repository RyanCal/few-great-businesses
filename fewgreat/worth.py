"""From a starting figure and three cases to a price. No network, no files, no opinions."""
from dataclasses import dataclass, field

YEARS = 10


def present_value(start, case, rate, last_share=1.0):
    """Ten years of free cash flow, then slow growth for good, in today's money.

    `lost` is the share of free cash flow that goes in the first three years.
    `last_share` is what part of the flow is left to owners after year ten, for a
    business that then needs less (or more) capital to grow than in the ten years.
    """
    f, total = start, 0.0
    for year in range(1, YEARS + 1):
        f *= 1 + (case["g1"] if year <= 5 else case["g2"])
        if year <= 3:
            f *= (1 - case.get("lost", 0)) ** (1 / 3)
        total += f / (1 + rate) ** year
    end = f * last_share * (1 + case["forever"]) / (rate - case["forever"])
    return total + end / (1 + rate) ** YEARS


def yearly_return(price, value_at):
    """The rate at which value_at(rate) equals the price."""
    low, high = 0.0, 0.60
    for _ in range(100):
        mid = (low + high) / 2
        try:
            v = value_at(mid)
        except (ZeroDivisionError, ValueError):
            v = float("inf")
        if v > price:
            low = mid
        else:
            high = mid
    return low


def _return_for(price, start, net, case, last_share=1.0):
    def value(rate):
        if rate <= case["forever"] + 0.0005:
            return float("inf")
        return present_value(start, case, rate, last_share) + net
    return yearly_return(price, value)


# ---- a business that keeps spending far more than it takes to stand still -------------------

def heavy_value(x, case, rate):
    """Worth per share when growth spending is counted apart from upkeep. Millions or billions,
    as long as every figure uses the same unit; `shares` in the same unit too."""
    upkeep_per_growth = case["short"] / case["life"] + (1 - case["short"]) / case["long"]
    fades = bool(case.get("fades"))
    core = x["operating"]
    upkeep = x["upkeep_short"] * 5 / case["life"] + x["upkeep"] - x["upkeep_short"] - upkeep_per_growth * x["growth"]
    spent = [x["growth"]]
    added = extra = total = 0.0
    base = upkeep
    for year in range(1, YEARS + 1):
        core *= 1 + (case["g1"] if year <= 5 else case["g2"])
        if year <= 3:
            core *= (1 - case.get("lost", 0)) ** (1 / 3)
        if fades:
            added = case["earns"] * sum(spent[-5:])
        else:
            added += case["earns"] * spent[-1]
            extra += upkeep_per_growth * spent[-1]
        base *= 1.03
        upkeep = base + extra
        growth = case["growth_spending"][year - 1]
        total += (core + added - upkeep - growth) / (1 + rate) ** year
        spent.append(growth)
    g = case["forever"]
    if fades:
        after = (core - upkeep) * (1 + g)
    else:
        after = core * (1 + g) + added + case["earns"] * spent[-1] - upkeep - upkeep_per_growth * spent[-1]
    end = after * (1 - g / case["return_after"]) / (rate - g)
    total += end / (1 + rate) ** YEARS
    return (total + x["net"] + case.get("stakes", 0)) / x["shares"]


# ---- the price -------------------------------------------------------------------------------

@dataclass
class Price:
    buy: float | None            # what to pay, rounded
    raw: float                   # before rounding
    cash_route: float
    market_route: float | None
    low_limit: float             # the most at which the low case still earns the Treasury yield
    worth: float                 # the lower of the two routes
    margin: float
    set_by: str                  # "cash route", "market route" or "low case"
    no: str = ""                 # why there is no buy price, although the sums give one
    returns: dict = field(default_factory=dict)


def round_to(value, step):
    return round(round(value / step) * step, 2)


def price(inputs, cases, *, rate, floor, margin=0.0, multiple=None, step=5, model="free-cash-flow"):
    """inputs: start, net (a share), last_share; or, for heavy-investor, the totals heavy_value needs.
    rate: the yearly return asked for. floor: what the low case must still earn."""
    if model == "heavy-investor":
        def value(case, r):
            return heavy_value(inputs, cases[case], r)
        market = multiple * inputs["market_base"] if multiple else None
    else:
        # the multiple is what the market paid for the whole share, spare cash and debt included: nothing is added to it
        s, n, k = inputs["start"], inputs["net"], inputs.get("last_share", 1.0)

        def value(case, r):
            return present_value(s, cases[case], r, k) + n
        base = inputs.get("market_base", s)
        market = multiple * base if multiple else None
    cash = value("middle", rate)
    worth = cash if market is None else min(cash, market)
    # a Treasury yield at or below the growth that never ends puts no limit on the price
    limit = value("low", floor) if floor > cases["low"]["forever"] + 0.0005 else float("inf")
    after_margin = worth * (1 - margin)
    raw = min(after_margin, limit)
    by = "low case" if limit < after_margin else ("market route" if market is not None and market < cash else "cash route")
    p = Price(None, raw, cash, market, limit, worth, margin, by)
    if raw > 0:
        p.buy = round_to(raw, step)
        # rounding up must not break the promise about the low case by more than a hair
        while p.buy > limit * 1.01 and p.buy - step > 0:
            p.buy = round(p.buy - step, 2)
        lowest = {c: cases[c]["forever"] + 0.0005 for c in cases}
        for c in cases:
            p.returns[c] = yearly_return(
                p.buy, lambda r, c=c: float("inf") if r <= lowest[c] else value(c, r))
    return p
