"""From the tagged figures of a few reports to the last twelve months.

Rules that keep the figures honest:
- A period is taken by its dates, never by its position in a table.
- Last twelve months = last full year + this year so far - the same part of last year.
  "This year so far" and "the same part of last year" both come from the newest report.
- When the newest report shows last year differently from how it was first reported, the
  figure is marked as restated.
- Every number keeps the tag, the dates and the report it came from.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

D = date.fromisoformat

# What to look for, in this order. A company file can replace any line under "tags".
# A list means "the first one that is there"; {"sum": [...]} adds what is there.
FLOWS = {
    "sales": ["us-gaap:Revenues", "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
              "us-gaap:RevenueFromContractWithCustomerIncludingAssessedTax", "us-gaap:SalesRevenueNet",
              "ifrs-full:Revenue"],
    "cost_of_sales": ["us-gaap:CostOfRevenue", "us-gaap:CostOfGoodsAndServicesSold",
                      "us-gaap:CostOfGoodsSold", "ifrs-full:CostOfSales"],
    "gross_profit": ["us-gaap:GrossProfit", "ifrs-full:GrossProfit"],
    "operating_profit": ["us-gaap:OperatingIncomeLoss", "ifrs-full:ProfitLossFromOperatingActivities"],
    "before_tax": ["us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                   "us-gaap:IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                   "ifrs-full:ProfitLossBeforeTax"],
    "tax": ["us-gaap:IncomeTaxExpenseBenefit", "ifrs-full:IncomeTaxExpenseContinuingOperations"],
    "net_profit": ["us-gaap:NetIncomeLoss", "ifrs-full:ProfitLossAttributableToOwnersOfParent", "us-gaap:ProfitLoss"],
    "profit_with_partners": ["us-gaap:ProfitLoss", "us-gaap:NetIncomeLoss", "ifrs-full:ProfitLoss"],
    "operating_cash": ["us-gaap:NetCashProvidedByUsedInOperatingActivities",
                       "us-gaap:NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
                       "ifrs-full:CashFlowsFromUsedInOperatingActivities"],
    "equipment": ["us-gaap:PaymentsToAcquirePropertyPlantAndEquipment", "us-gaap:PaymentsToAcquireProductiveAssets",
                  "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
    "software": ["us-gaap:PaymentsToAcquireSoftware", "us-gaap:PaymentsToDevelopSoftware", "us-gaap:PaymentsForSoftware",
                 "ifrs-full:PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"],
    "share_pay": ["us-gaap:ShareBasedCompensation", "ifrs-full:AdjustmentsForSharebasedPayments"],
    "wear": ["us-gaap:DepreciationDepletionAndAmortization", "us-gaap:DepreciationAmortizationAndAccretionNet",
             "us-gaap:DepreciationAndAmortization", "us-gaap:Depreciation",
             "ifrs-full:AdjustmentsForDepreciationAndAmortisationExpense"],
    "deals": ["us-gaap:PaymentsToAcquireBusinessesNetOfCashAcquired"],
    "research": ["us-gaap:ResearchAndDevelopmentExpense"],
    "interest": ["us-gaap:InterestExpense", "us-gaap:InterestExpenseNonoperating", "us-gaap:InterestExpenseDebt"],
}
BALANCES = {
    "own_funds": ["us-gaap:StockholdersEquity", "ifrs-full:EquityAttributableToOwnersOfParent"],
    "debt_long": ["us-gaap:LongTermDebtNoncurrent", "us-gaap:LongTermDebt", "us-gaap:LongTermDebtAndCapitalLeaseObligations"],
    "debt_short": ["us-gaap:LongTermDebtCurrent", "us-gaap:DebtCurrent", "us-gaap:ShortTermBorrowings"],
    "cash": ["us-gaap:CashAndCashEquivalentsAtCarryingValue", "ifrs-full:CashAndCashEquivalents"],
    "securities_short": ["us-gaap:ShortTermInvestments", "us-gaap:MarketableSecuritiesCurrent",
                         "us-gaap:AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "securities_long": ["us-gaap:MarketableSecuritiesNoncurrent", "us-gaap:AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
}
# Taken only where a report gives none of the names above. The first of these may hold money that is set aside.
LAST_RESORT = {
    "cash": ["us-gaap:CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "us-gaap:Cash"],
}
SHARES = ["us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding", "ifrs-full:AdjustedWeightedAverageShares"]
MAY_BE_MISSING = {"software", "deals", "research", "interest", "gross_profit", "cost_of_sales", "debt_short",
                  "securities_short", "securities_long", "debt_long", "wear", "new_leases", "overhead",
                  "other_debt"}


class Unclear(Exception):
    """A figure can't be picked without guessing."""


def _rounded(full, short):
    """Is `short` just `full` with fewer digits?"""
    if abs(full - short) > 0.05 * abs(full):
        return False
    digits = str(int(abs(short)))
    zeros = len(digits) - len(digits.rstrip("0"))
    return full == short or abs(full - short) <= 0.5 * 10 ** zeros + 0.5


@dataclass
class Report:
    """One filing and its figures."""
    filing: object
    facts: list
    about: dict = field(default_factory=dict)

    def __post_init__(self):
        self.end = self.about.get("DocumentPeriodEndDate", self.filing.period_end)[:10]
        self.by_tag = {}
        for f in self.facts:
            self.by_tag.setdefault(f.tag, []).append(f)

    @property
    def id(self):
        return self.filing.accession

    def pick(self, tag, dims=(), *, end=None, days=None, near=6, unit=None):
        """The one value of a tag for a period. days=None asks for a balance on a day."""
        end = end or self.end
        found = {}
        for f in self.by_tag.get(tag, ()):
            if tuple(f.dims) != tuple(dims) or (unit and f.unit != unit):
                continue
            if abs((D(f.end) - D(end)).days) > near:
                continue
            if (days is None) != (f.start is None):
                continue
            if days is not None and abs(f.days - days) > 8:
                continue
            found[(f.start, f.end, f.value)] = f
        if not found:
            return None
        exact = [f for f in found.values() if f.end == end] or list(found.values())
        if days is not None:   # of two nearly equal periods, the one with the length asked for
            best = min(abs(f.days - days) for f in exact)
            exact = [f for f in exact if abs(f.days - days) == best]
        values = sorted({f.value for f in exact})
        if len(values) > 1:
            # the same figure given twice, once in full and once rounded in a sentence (1,778,196,000 and 1.8 billion)
            best = max(exact, key=lambda f: len(repr(f.value).rstrip("0").rstrip(".").rstrip("0")))
            if not all(_rounded(best.value, v) for v in values):
                raise Unclear(f"{self.id}: {tag} has {len(values)} different values for the period to {end}")
            return best
        return exact[0]


@dataclass
class Number:
    value: float
    parts: list            # [(sign, tag, start, end, value, accession)]
    restated: float = 0.0  # how far last year's part moved since it was first reported, as a share of the twelve months
    absent: bool = False   # not in the report at all, counted as zero
    other: bool = False    # taken from a name of LAST_RESORT
    gap: float = 0.0       # this year's part is there and last year's isn't, or the other way round: the lone part


def _choices(rule):
    if isinstance(rule, dict) and "sum" in rule:
        return [rule["sum"]], True
    if isinstance(rule, (str, dict)):
        rule = [rule]
    return [[r] for r in rule], False


def _tag(t):
    if isinstance(t, dict):
        return t["tag"], tuple(tuple(x) for x in sorted(t.get("dims", {}).items())), t.get("sign", 1)
    return t, (), 1


class Book:
    """The reports of one company, as known on one day."""

    def __init__(self, reports, tags=None, currency=None):
        # an amendment without the statements (a 10-K/A with only part III) holds no figures
        self.reports = sorted((r for r in reports if len(r.facts) > 50),
                              key=lambda r: (r.end, r.filing.accepted), reverse=True)
        self.tags = tags or {}
        self.currency = currency      # figures in any other money are not taken
        if not self.reports:
            raise Unclear("no report with figures")
        self.now = self.reports[0]
        self.year = next((r for r in self.reports if r.filing.annual), None)
        if self.year is None:
            raise Unclear("no yearly report")

    def rule(self, key):
        if key in self.tags:
            return self.tags[key]
        return FLOWS.get(key) or BALANCES.get(key) or (SHARES if key == "shares" else [key])

    def older(self, back, near=25):
        """The same book as it stood `back` years before the newest report."""
        want = D(self.now.end) - timedelta(days=round(365.25 * back))
        older = [r for r in self.reports if (D(r.end) - want).days <= near]
        if not older or (want - D(older[0].end)).days > near:
            raise Unclear(f"no report from {back} year{'s' if back > 1 else ''} before {self.now.end}")
        return Book(older, self.tags, self.currency)

    def unit(self, key):
        if key == "shares":
            return "shares"
        if key == "earnings_a_share":
            return f"{self.currency}/shares" if self.currency else None
        return self.currency if key in FLOWS or key in BALANCES or key in self.tags else None

    # -- pieces ---------------------------------------------------------------

    def _year_days(self, r):
        """How many days the business year in a yearly report has."""
        best = None
        for tag in ("us-gaap:NetIncomeLoss", "us-gaap:ProfitLoss", "ifrs-full:ProfitLoss",
                    "us-gaap:NetCashProvidedByUsedInOperatingActivities", "ifrs-full:Revenue"):
            for f in r.by_tag.get(tag, ()):
                if not f.dims and f.start and f.end == r.end and 340 <= f.days <= 385:
                    best = max(best or 0, f.days)
        return best or 365

    def _get(self, r, key, last_resort=False, **kw):
        """Value of a key in one report: (value, facts used) or None."""
        if last_resort and (key in self.tags or key not in LAST_RESORT):
            return None
        options, add = _choices(LAST_RESORT[key] if last_resort else self.rule(key))
        for option in options:
            got = []
            for t in option:
                tag, dims, sign = _tag(t)
                f = r.pick(tag, dims, unit=self.unit(key), **kw)
                if f is not None:
                    got.append((sign, f))
            if got and (add or len(got) == len(option)):
                return sum(s * f.value for s, f in got), [(s, f) for s, f in got]
        return None

    def so_far(self):
        """Days of the business year covered by the newest report, 0 for a yearly one."""
        if self.now.filing.annual:
            return 0
        return (D(self.now.end) - D(self.year.end)).days

    # -- twelve months -----------------------------------------------------------

    def twelve(self, key, back=0):
        """Last twelve months. back=1 gives the twelve months a year earlier, where the reports allow it."""
        if back:
            return self.older(back).twelve(key)
        y = self.year
        whole = self._get(y, key, days=self._year_days(y))
        if whole is None:
            if key in MAY_BE_MISSING or self.tags.get(key) == []:          # an empty list in the file says: it has no such line
                return Number(0.0, [], absent=True)
            raise Unclear(f"{y.id}: no yearly figure for {key}")
        value, used = whole
        parts = [(s, f.tag, f.start, f.end, f.value, y.id) for s, f in used]
        days = self.so_far()
        if days == 0:
            return Number(value, parts)
        n = self.now
        cur = self._get(n, key, days=days)
        last_end = _year_before(n.end)
        old = self._get(n, key, end=last_end, days=days, near=8)
        if cur is None and old is None and key in MAY_BE_MISSING:
            return Number(value, parts)        # small lines often stand in the yearly report only
        gap = 0.0
        if cur is None or old is None:
            if key in MAY_BE_MISSING:
                cur, old = cur or (0.0, []), old or (0.0, [])
                gap = cur[0] + old[0]
            else:
                raise Unclear(f"{n.id}: no {'current' if cur is None else 'year-ago'} figure for {key}")
        total = value + cur[0] - old[0]
        parts += [(s, f.tag, f.start, f.end, f.value, n.id) for s, f in cur[1]]
        parts += [(-s, f.tag, f.start, f.end, f.value, n.id) for s, f in old[1]]
        moved = 0.0
        for r in self.reports:
            if r is not n and abs((D(r.end) - D(last_end)).days) <= 8 and not r.filing.annual:
                first = self._get(r, key, days=days)
                if first is not None and total:
                    moved = (old[0] - first[0]) / abs(total)
                break
        return Number(total, parts, moved, gap=gap)

    def quarter(self, key, r=None):
        """The three months of the newest (or a given) report."""
        r = r or self.now
        got = self._get(r, key, days=91) if not r.filing.annual else None
        if got:
            return Number(got[0], [(s, f.tag, f.start, f.end, f.value, r.id) for s, f in got[1]])
        before = [x for x in self.reports if 80 <= (D(r.end) - D(x.end)).days <= 104]
        if not before:
            return None
        b = before[0]
        end_of_year = next((x for x in self.reports if x.filing.annual and x.end < r.end), None)
        if r.filing.annual:
            whole, start = self._get(r, key, days=self._year_days(r)), D(r.end) - timedelta(days=self._year_days(r))
        else:
            if end_of_year is None:
                return None
            start = D(end_of_year.end)
            whole = self._get(r, key, days=(D(r.end) - start).days)
        prior = self._get(b, key, days=(D(b.end) - start).days)
        if whole is None or prior is None:
            return None
        parts = [(s, f.tag, f.start, f.end, f.value, r.id) for s, f in whole[1]]
        parts += [(-s, f.tag, f.start, f.end, f.value, b.id) for s, f in prior[1]]
        return Number(whole[0] - prior[0], parts)

    def balance(self, key, r=None):
        r = r or self.now
        got, other = self._get(r, key), False
        if got is None:
            got = self._get(r, key, last_resort=True)
            other = got is not None
        if got is None:
            if key in MAY_BE_MISSING:
                return Number(0.0, [], absent=True)
            raise Unclear(f"{r.id}: no figure for {key}")
        return Number(got[0], [(s, f.tag, f.start, f.end, f.value, r.id) for s, f in got[1]], other=other)

    def shares(self, r=None):
        """Diluted shares, average of the newest quarter (of the year in a yearly report)."""
        r = r or self.now
        for days in ((91,) if not r.filing.annual else (91, self._year_days(r))):
            got = self._get(r, "shares", days=days)
            if got:
                return Number(got[0], [(s, f.tag, f.start, f.end, f.value, r.id) for s, f in got[1]])
        got = self._get(r, "shares")
        if got:
            return Number(got[0], [(s, f.tag, f.start, f.end, f.value, r.id) for s, f in got[1]])
        raise Unclear(f"{r.id}: no diluted share count")


def _year_before(day):
    d = D(day)
    try:
        return d.replace(year=d.year - 1).isoformat()
    except ValueError:
        return (d - timedelta(days=366)).isoformat()
