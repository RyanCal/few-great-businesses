# The method, step by step

Two questions, kept strictly apart. **Is this a business one could hold for good?** Steps 1 to 4 answer that, and the price of the share plays no part. **At what price would that still go well if the future is only ordinary?** That's step 5.

"Free cash flow" always means operating cash minus equipment, minus software, minus pay given in shares. Share pay is taken off because it is a cost like any other.

## Step 1. The universe

Every company with a ticker in the SEC's list, and the yearly figures out of its own reports: about fifteen lines a year, back to 2009. Where a company corrected a figure later, the correction counts. Where it uses several names for its sales, the largest counts, because some report only a part of them under the usual name. The last twelve months are the last full year, plus this year so far, minus the same part of last year.

## Step 2. The screen

Two doors with the same nine questions.

| Question | Proven over ten years (8 to 11 years) | Becoming great (last 6 years, 4 at the least) |
| --- | --- | --- |
| Years without free cash flow | at most 1 | at most 1 |
| Return on capital, the middle year | 15% or more | 15% or more |
| Return on capital, a bad year | third worst: 10% or more | second worst: 10% or more |
| Sales growth a year | 5% or more | 5% or more |
| Free cash flow growth a year | 6% or more | 6% or more |
| Net debt | at most 4 years of free cash flow | the same, and this one has to hold |
| Newest operating margin against its own middle | 80% or more | 80% or more |
| Return on new money: rise in operating profit after tax over the money put in | 15% or more | 15% or more |
| Operating margin, the middle year | 8% or more | 8% or more |
| **To pass** | **all nine** | **seven of nine, with sales of 50 million dollars or more** |

Return on capital is operating profit after tax over own funds plus debt minus cash and investments. Goodwill stays in, so money overpaid for other companies counts. Money put in is equipment and software above depreciation plus cash paid for companies; at the second door it's the rise in capital when that is larger, which catches deals paid in shares.

A figure that is missing is never a failed test. The company then can't be checked, and the reason says what is missing. One exception: equipment, software and share pay count as zero when a report has no line for them under a name the code knows, because many companies really have none. So a few come through that shouldn't. Before a price is made, the reader has to find what is missing.

Your own doors go into `data/screen.json`: the same questions with other limits, another number that has to hold, or one door instead of two. All companies go through again by themselves.

### What the tests are worth

We looked back: every company in the SEC's figures with sales of 50 million dollars or more, from the yearly reports for 2014 to 2020, without banks, insurers, trusts and funds. That is 3,157 companies and 15,102 yearly looks, each using only what had been filed by that day. Then the same nine tests on the next five years alone. Companies that were gone by then count as a miss.

| At the look | Passed all nine on the next five years | Return on capital fell under 8% |
| --- | --- | --- |
| Any company | 6 of 100 | 36 of 100 |
| Five tests or fewer | under 3 of 100 | 46 of 100 |
| Six | 8 of 100 | 21 of 100 |
| Seven | 11 of 100 | 13 of 100 |
| Eight | 16 of 100 | 11 of 100 |
| All nine, for the first time | 27 of 100 | 6 of 100 |
| All nine, two years running | 34 of 100 | 8 of 100 |
| All nine, three years running | 37 of 100 | 3 of 100 |
| Proven over nine years or more, and all nine now | 38 of 100 | 5 of 100 |

So the screen makes a good business about six times as likely, and **even its best group fell short more often than not**. That's why it's only the second of seven steps, and why there's a margin.

Three things it showed that we hadn't expected:

- **The direction adds nothing.** Among businesses with seven or eight tests, those with rising returns made it 13 times in 100, and the others 13 times. An earlier screen of ours looked for rising margins and rising returns. It did no better than counting tests, so it's gone.
- **The level does.** With 15% or more on capital in the last year, 15 of 100 made it. Below that, 7.
- **Debt is the worst gap.** Of businesses with six to eight tests that owed more than 4 years of free cash flow, only 4 of 100 made it. That's why the debt test has to hold.

The seven starting years overlap, and the years after them were mostly good ones. The steps between one, two and three years with all nine are likely, but not proven.

## Steps 3 and 4. Two readers

Figures can't say why customers stay. A reader gets the yearly report, the newest quarter, the invitation to the yearly meeting, the company's table of years, and what it had to tell the SEC in between (a new auditor, accounts taken back, managers who left, a report that came late). It answers six questions, and has to show the place in the papers for every yes:

1. **Why customers stay**: a named reason (a network, the cost of leaving, the lowest cost, a brand, a rule that needs it), and a number that shows it. Growth alone, a boom or bought growth is no reason.
2. **Who runs it**: pay that hangs on results a share or on returns, or a real stake; and the money of the last years well used.
3. **New money**: at least 15 cents a year for each dollar put in, and not from a boom or an accounting effect.
4. **Whether it goes on**: growth by itself, without deals, and a reason that isn't a one-time wave.
5. **Limits**: a bad but realistic next ten years can be put into numbers. Not when one customer, drug, licence, commodity, credit cycle or building boom decides it.
6. **Honesty**: no open suit by its own investors, no regulator's case about its books or statements, no named weakness in its bookkeeping, no accounts taken back.

The reader doesn't hand out the verdict. Rules do:

| Answers | Verdict | What happens |
| --- | --- | --- |
| All six yes, through the first door | great | on to the second reader |
| All six yes, through the second door | becoming great | on to the second reader |
| Only "limits" is a no | no limits | no price: whatever we named would be a guess |
| One of the first four is a no, or an open question about honesty | good | turned down, asked again after the next yearly report |
| Two or more | no | turned down, asked again after three yearly reports |

The second reader gets the case and the same papers, and the task to break it. An answer falls only with a quote that shows why. What falls counts as a no, and the rules draw the verdict again. Arguments that turn nothing around are no fall. They're kept as what speaks against owning it. When just one of the first five questions falls, the two readers simply disagree: the company is turned down, and you get a message with both sides and can `overrule`. Doubt goes against the company: when the second reader says that the case falls and can't show the place, nothing goes on by itself, and it's left to you. Past an open question about honesty there is no `overrule`, shown or only claimed.

Banks, lenders, insurers, shells, property and royalty trusts are set aside here without a reading: free cash flow doesn't measure them. So are foreign companies whose shares trade as certificates (ADS), because no figure tells the program how many shares one stands for, and companies that report in a currency for which the European Central Bank gives no rate.

## Step 5. The price

### The starting figure

Free cash flow a share in a **normal** year, from the last twelve months.

A real year is never quite normal. So a reader (you, or an AI you check) names each step from the reported figure to the normal one, with its amount and where the report says it: a refund that won't come back, a tax bill put off. These steps are part of the company file, and the program treats them by kind:

- `one-off`: it falls away by itself when its quarter leaves the last twelve months.
- `every-year`: it stays, and grows with sales.
- `until-next-report`: it counts for one report only.

Steps that move free cash flow by more than half, or debt of more than three years of it that the code didn't see, are left to you. So is a price when the reader names a step or a debt and can't show the amount in the papers, and one where the last twelve months brought no free cash flow at all.

When a report has no line for equipment or for share pay under any name the code knows, the reader has to find the amount. If it can't, there is no price.

Whatever part of the step has no name is carried along with sales, and a reader should ask why it is there.

### The three cases

- **Middle.** Growth fades toward that of the economy. For years 1 to 5 the code proposes 3 points, plus four tenths of the middle of the company's own sales growth over ten, five and three years, never under 4% or over 12%. For years 6 to 10 that comes down by four tenths of the way to 3%. After that 3% for good. The reader can move it by 2 points at most, with a quote that shows why. We took the "four tenths" from the growth we had set by hand for 34 companies; it comes within 1.4 points of those on average.
- **Low.** A bad but realistic ten years, named by the reader with its arithmetic: a part of the free cash flow gone for good within three years, at least a fifth, and little growth after.
- **High.** The middle case with 2 to 2.5 points more. It only shows what's possible and never moves the price.

### What the business is worth

Two ways, and the **lower** one counts.

1. **Free cash flow.** Ten years of it, growing at the middle case, then slow growth for good, in today's money at the yearly return you ask for (9% unless you change it). Cash is added and debt taken off. Free cash flow comes after interest, so with net debt the interest (after tax, less what the spare money earns) goes back in as a step of `adjustments`. Otherwise the debt counts twice: once as interest, once taken off. With net cash it's the other way round.
2. **What the market usually pays.** The multiple that was cheaper than three quarters of the last ten years, times today's free cash flow a share. Spare cash is not added: what the market paid for the whole share already held it. This multiple is paid on free cash flow after interest: when you put interest back in the first way, write the multiple lower by the same share. Leave it out when there's no fair history.

### Margin and floor

- **Margin of safety.** The less sure, the more comes off. Confidence is counted in points: ten for each of the nine tests that holds in the newest yearly report, five more when all nine held two years running, and five more for three. Having come through the ten-year door counts twenty, up to 100 in all.

| Points | Margin | |
| --- | --- | --- |
| 100 | 0% | all nine tests three years running; or proven over ten years, and eight of the nine hold now |
| 95 | 5% | |
| 90 | 10% | all nine for the first time |
| 80 | 15% | eight tests |
| 70 | 20% | seven tests |
| under 70, or the debt test fails | no price | the chance is then close to that of any company |

  The margin pays for one thing only: the chance that the business doesn't make it, taken from the count above. A business that fell short was worth 0.55 of one that made it, five years on. The twenty points for the ten-year door are our judgement: the count speaks only of names that also hold all nine now. The scale is a file, `data/scale.json`, and yours to change.
- **The bad case still has to beat a Treasury.** The price never goes above the one at which your *low* case still earns what the 10-year US Treasury pays. That yield is the only place where the outside world enters, along with exchange rates for companies that report in other money, and the federal funds rate for brokers that live on interest. There are no forecasts.

A price has to survive both: it is never above worth less margin, and never above the one at which the low case still beats the Treasury.

To keep the price calm, a new Treasury yield counts only after it has moved a quarter of a point from the one in use, and an exchange rate after 3%.

## Step 6. On the list

A company arrives with goals: the nine tests, one or two figures of its own that show whether customers still stay, no open question about honesty, and a worst case that can still be put into numbers. Every report updates the figures, then the goals, then the points, then the margin and the price. All of its goals at 100 points, and it counts as great by itself. It also goes back.

### When a new report arrives

1. The program takes the figures from the report's own data file, builds the twelve months as *last full year + this year so far − the same part of last year*, and moves the starting figure by exactly what changed.
2. Until somebody has read the report, it leans low: when free cash flow grew faster than profit, only the growth in profit counts. The price is marked **provisional**.
3. If a figure is missing, looks odd, was changed afterwards by the company, or moves the price by more than a fifth, the old price stays and the new one is **held** until somebody has read it.
4. A reader answers fixed questions about the text and gives a quote for each answer. The program checks that each quote stands in the report. Then the price is **confirmed**, or you get told why not.

### Kinds of business

- `free-cash-flow`: nearly every one.
- `insurer`: earnings from premiums at a normal cost ratio plus investment income, less the own funds it must add to grow.
- `broker`: earnings a share, corrected for how far the federal funds rate is from the one you assume for good.
- `heavy-investor`: a business that spends far more than it takes to stand still. Upkeep and growth are counted apart, and each dollar of growth has to earn something you name.

## Step 7. The loop

Every day the program goes through the SEC's list of new reports. Each company that filed a yearly or quarterly report is fetched again and goes through the screen again, whether you follow it or not.

- **It passes now and didn't before:** it enters the readers' queue. Companies with the most tests held come first.
- **It waited in the queue and no longer passes:** it drops out, and the reason says which test went.
- **It was turned down:** it keeps its verdict until its time has come, one yearly report for "good" and "no limits", three for "no".
- **It is on the list:** the watch moves its price. When in two yearly reports running it neither passes the screen nor misses it by one test, it leaves the list, and you get a message.
- **It is missing from the SEC's list for two weeks:** taken over, or off the exchange. It goes, and you hear about it if it was on your list.

Once a month those in the funnel and on the list go through the screen without a new report too: a company that has stopped reporting leaves the list. A company you put on the list yourself is never taken off; you get a message.

A question waits as long as nobody can read. One that every reader answers in a way that can't be used is yours after six times, and when the papers or share prices of a company can't be fetched for two weeks, you hear of it.

If the SEC's figures don't hold a report yet, it's waited for, two months at the most. If your computer was off for a month, the month is caught up.

## What this can't do

- **It can't know a business.** It finds companies whose figures look like those of a great one, and has somebody check the reasons in the papers. A reader that knows an industry will see things here that this can't.
- **The readers can be wrong, both of them.** Quotes are checked; whether a quote proves the point is not. An AI sounds as sure when it's wrong.
- **It misses good businesses.** One odd year, an unusual name for a figure, a business younger than four years on the exchange, and a company never gets to a reader. `funnel` shows how many missed by one test.
- It can't see what isn't in a report: a rival's product, a law being drafted, a founder who has lost interest.
- Its cases are guesses. `explain` shows what the price would bring in the low, the middle and the high case. Look at all three.
- Small mistakes in growth or in the starting figure move the price a lot. That's why there's a margin.
- Banks don't fit, nor do young firms without free cash flow. If you can't put sensible limits on a business ten years out, give it no price.
