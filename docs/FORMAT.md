# The files: a company, its goals, the scale, the doors of the screen

One JSON file per company, named TICKER.json. `python3 -m pricetopay add FILE` takes it in; the program works the price out itself. `scale.json` and, if you want your own, `screen.json` lie in the data folder. The funnel writes company files itself; this page is for reading them, and for writing one by hand.

Money per share is in the price's currency. Shares of one are fractions (0.10 is 10%). Dates are YYYY-MM-DD. Every figure says which filing it comes from. "Free cash flow" always means operating cash minus equipment minus software minus share pay.

## The company file

```json
{
  "format": 1,
  "ticker": "EXMP",
  "name": "Example Tools",
  "cik": 9999999999,
  "status": "becoming",
  "model": "free-cash-flow",
  "report_currency": "USD",
  "price_currency": "USD",
  "round_to": 5,
  "why": "One sentence: the moat and the number that shows it.",
  "review": {
    "date": "2026-12-28",
    "by": "you, or an AI",
    "filing": {"form": "10-Q", "accession": "0009999999-26-000123", "period_end": "2026-09-30"},
    "start": 4.10,
    "net": 1.20,
    "start_why": "Last twelve months, without a tariff refund.",
    "adjustments": [
      {"name": "tariff refund", "millions": -39.0, "kind": "one-off", "quarter_end": "2026-06-30", "source": "10-Q June 2026, note 9"},
      {"name": "taxes put off", "millions": -20.0, "kind": "every-year", "source": "10-K 2025, tax note"}
    ]
  },
  "cases": {
    "low":    {"g1": 0.03, "g2": 0.03, "forever": 0.025, "lost": 0.33},
    "middle": {"g1": 0.07, "g2": 0.05, "forever": 0.03,  "lost": 0},
    "high":   {"g1": 0.10, "g2": 0.07, "forever": 0.035, "lost": 0}
  },
  "market_multiple": 23.5,
  "margin": {"rule": "scale"},
  "base_points": 40,
  "goals": [],
  "events": [],
  "tags": {},
  "notes": ""
}
```

| Field | What it means |
| --- | --- |
| `ticker`, `cik` | The share, and the company's number at the SEC. When a company gets a new ticker, add its file again with the new one: everything known of it moves along |
| `status` | `great`, `becoming`, `no-price` (watched, no buy price yet) or `out` |
| `model` | `free-cash-flow` for nearly all. `insurer`, `broker` and `heavy-investor` need extra inputs, see [METHOD.md](METHOD.md) |
| `review.start` | Free cash flow a share in a normal year, the figure the worth starts from. In dollars, also when the company reports in other money: `review.fx` then holds the rate you used |
| `review.net` | Cash minus debt, a share. Negative when it owes more |
| `review.adjustments` | Every step between the reported last twelve months and `start`. In millions of the report currency, after tax (before tax for an `insurer`), minus lowers the start. `one-off` needs `quarter_end`: it drops out by itself when that quarter leaves the last twelve months. `every-year` stays until a reader changes it |
| `cases` | `g1` growth a year in years 1 to 5, `g2` in years 6 to 10, `forever` after that, `lost` the share of free cash flow lost in the first three years |
| `market_multiple` | Share price over free cash flow a share, as the market had it, spare cash and debt included (nothing is added to it), that was cheaper than three quarters of the last ten years. `null` when it can't be measured |
| `margin.rule` | `scale` (from scale.json), `none`, or `fixed` with a `value` |
| `base_points` | Confidence before any goal is met, 0 to 100. Only for `scale` |
| `events` | Known dates: `{"date": "2027-01-07", "kind": "dividend", "amount": 10.25, "note": "the price is for after this"}`, or `"kind": "split"` with `"ratio": 2`. A split counts once the share price shows it, so an announced date may be a few days off. Splits your price source knows of need no entry |
| `tags` | Only when the company uses unusual names in its figures: `{"equipment": ["us-gaap:PaymentsToAcquireProductiveAssets"]}`. An empty list says that it has no such line, and then it counts as zero |

The code works out worth itself: ten years of free cash flow at 9% a year, or the market multiple, whichever is lower; then the margin; then never more than the price at which the low case still earns the 10-year Treasury yield. If you already have a price, put it under `published`: `{"buy": 85, "date": "2026-12-28"}`. The program refuses the file when its own sums say something else, so a price and its reasons can't come apart.

## Goals

```json
{
  "id": "gross-margin-60",
  "say": "Keep 60 cents of each sales dollar after making the product, for four quarters in a row",
  "kind": "number",
  "metric": "gross_margin",
  "over": "quarter",
  "op": ">=", "value": 0.60, "times": 4,
  "by": "2028-12-31",
  "must": true,
  "points": 20,
  "lost_when": {"op": "<", "value": 0.57, "times": 2},
  "now": {"value": 0.583, "period_end": "2026-09-30", "accession": "0009999999-26-000123"},
  "source_of_line": "Why 60% and not 58%: the test on past companies"
}
```

- `kind`: `number` when the code can check it from the reported figures. `read` when it stands only in the text (customers kept, market share). Then leave `metric` out and give `question`, one that has a number or yes/no as answer, and `where` (which report and section says it). A reader answers it with a quote, and the code checks the quote is really in the filing.
- `over`: `quarter`, `ttm` (last twelve months) or `year`. For anything seasonal use `ttm`.
- `times`: how many reports in a row. For `ttm` that is one per quarterly report.
- `by`: a deadline, or null. Passed without being met counts as missed, and you are told.
- `must`: the company can't move up without it.
- `points`: what meeting it adds to the confidence.
- `lost_when`: when a goal once met is lost again. Leave a gap to `value`, so it doesn't flip each quarter.

Metrics the code computes, from filings only:

| metric | meaning |
| --- | --- |
| `sales_growth` | against the same period a year before |
| `sales_growth_3y` | a year, over three years, last twelve months |
| `gross_margin`, `operating_margin` | share of sales |
| `fcf_margin` | free cash flow over sales |
| `fcf_per_share`, `fcf_per_share_growth` | in the report currency; growth against a year before |
| `return_on_capital` | operating profit after tax over (own funds + debt - cash) |
| `return_on_new_money_3y` | rise in operating profit after tax over the money put in, three years |
| `share_count_growth` | diluted shares against a year before, splits taken out |
| `share_pay_to_sales`, `equipment_to_sales`, `research_to_sales` | |
| `net_debt_to_fcf` | negative when it has more cash than debt |
| `proven_tests_met` | how many of the nine tests of a proven business hold, 0 to 9. Yearly reports only |
| `proven_test_1` ... `proven_test_9` | one test, 1 or 0, in the order of the list in `pricetopay/proven.py`. Yearly reports only |
| `tag:us-gaap:SomeName` | any single reported figure, when nothing above fits |

## scale.json

```json
{
  "format": 1,
  "margin_by_points": [[0, 0.60], [40, 0.45], [60, 0.30], [80, 0.15], [100, 0.0]],
  "move_up":   {"points": 80, "all_must": true, "reports_in_a_row": 2},
  "move_down": {"points": 65, "or_must_lost": true, "reports_in_a_row": 2},
  "move_on": "year",
  "goals": [
    {"id": "test-1", "say": "At most one year without free cash flow", "kind": "number", "metric": "proven_test_1",
     "over": "year", "op": ">=", "value": 1, "points": 10},
    {"id": "all-nine-twice", "say": "All nine tests, two yearly reports in a row", "kind": "number",
     "metric": "proven_tests_met", "over": "year", "op": ">=", "value": 9, "times": 2, "points": 5}
  ]
}
```

- `no_price_below` (points) and `no_price_if_failed` (a list of goal ids) are for companies that shouldn't get a buy price at all, for example `"no_price_below": 40, "no_price_if_failed": ["test-8"]`. The price goes at once, and comes back once a report that brings the confidence back has been read. A goal that can't be told is no failure.
- `goals` here are shared: every company whose margin rule is `scale` has them, before its own. A company's own goal with the same `id` replaces the shared one. Change the points here and they change for all.
- `move_on`: `"year"` means only a yearly report moves a company up or down. Without it every report counts.
- From nine months into a business year the nine tests are also read with the running year in it. That early reading shows in `status`, marked as early, and moves nothing.
- **A figure that is missing is never a failed test.** The goal then says "can't be checked in the newest report", a goal met before still counts, and the message says so.
- When a company comes in, its goals are checked against its last reports, each as it was known on its day, so "two in a row" doesn't start from zero.

The numbers above are only an example; `examples/scale.json` is the one the funnel starts with. Between two rows the margin is read off the straight line. Confidence is `base_points` plus the points of the goals met now, at most 100. `move_down` must sit below `move_up`, so a company doesn't jump back and forth.

What happens: every new report updates the figures, then the goals, then the points, then the margin and the buy price. When `move_up` holds, the status becomes `great` by itself, you get one message, and the margin keeps following the points. When `move_down` holds it goes back, with a message.

A smaller margin counts only once the report behind it has been read; a bigger one counts at once.

A goal met on figures that are still held as doubtful counts only after a reader has confirmed them.

## screen.json

The doors of the screen. Without this file the two in `pricetopay/screen.py` count, and [METHOD.md](METHOD.md) explains them. With it, yours replace both. When the file changes, every company goes through again by itself.

```json
[
  {"id": "proven", "say": "Proven over ten years", "sums": "ten years", "need": 9, "tests": [
    {"id": "bad-years",     "say": "years without free cash flow",                    "op": "<=", "value": 1},
    {"id": "return-middle", "say": "return on capital, the middle year",              "op": ">=", "value": 0.15, "as": "%"},
    {"id": "debt",          "say": "net debt in years of free cash flow",             "op": "<=", "value": 4}
  ]}
]
```

- `sums` is `ten years` (8 to 11 business years) or `six years` (4 to 6).
- `need` is how many of the tests have to hold, `must` names those that can't be missed, `sales_from` keeps out companies that sell for less.
- The tests are `bad-years`, `return-middle`, `return-worst`, `sales-growth`, `fcf-growth`, `debt`, `margin-held`, `new-money` and `margin`. Leave out what you don't want.
- A door called `proven` leads to the verdict "great" and to its points; any other leads to "becoming great".

## An answer by hand

`jobs` writes each waiting question as a file. At its top stands what is asked and the form of the answer: one JSON object. Put yours in a file and hand it in with `jobs --id 7 --answer answer.json --by me`. Quotes are checked the same way as an AI's; what doesn't stand in the papers is turned away, with the reason.

## Share prices from a program of your own

`source = "command"` starts your program and gives it one JSON object on its input. It prints one JSON object and ends with 0.

| It gets | It prints |
| --- | --- |
| `{"closes": ["QFEN", "OSTR"], "days": 12}` | `{"closes": {"QFEN": {"2026-12-24": 547.41, "2026-12-28": 547.9}}}` |
| `{"splits": ["QFEN"], "since": "2026-01-01", "until": "2026-12-31"}` | `{"splits": [["QFEN", "2026-06-10", 4]]}`, or `{"splits": []}` when it doesn't know |

Prices are the ones of that day, not adjusted for later splits. The running day may hold the latest price. If the program fails, only that is written down, never what it printed, because that could hold a key.

`python3 -m pricetopay.quotes` is such a program for Alpaca: it takes `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` from its environment, for keys that come out of a key store.

With `[prices.second]` a second source runs beside the first. A price counts when both say about the same (`agree`, 3% if you don't set it), or when only one of them has it. The newer day wins. Where they differ, the price waits, and the daily self-check tells you when that goes on.
