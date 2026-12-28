# How a buy price comes about

One question: at what price could I hold this for good, and still do well if the future is only ordinary?

## The starting figure

Free cash flow a share in a **normal** year: cash from the business, minus equipment, minus software, minus pay given in shares, over the last twelve months. Share pay is taken off because it is a cost like any other.

A real year is never quite normal. So a reader (you, or an AI you check) names each step from the reported figure to the normal one, with its amount and where the report says it: a refund that won't come back, a tax bill put off. These steps are part of the company file, and the program treats them by kind:

- `one-off`: it falls away by itself when its quarter leaves the last twelve months.
- `every-year`: it stays, and grows with sales.
- `until-next-report`: it counts for one report only.

Whatever part of the step has no name is carried along with sales, and a reader should ask why it is there.

## What the business is worth

Two ways, and the **lower** one counts.

1. **Free cash flow.** Ten years of it, growing at the middle case, then slow growth for good, in today's money at the yearly return you ask for (9% unless you change it). Cash is added and debt taken off. Free cash flow comes after interest, so with net debt the interest (after tax, less what the spare money earns) goes back in as a step of `adjustments`. Otherwise the debt counts twice: once as interest, once taken off. With net cash it's the other way round.
2. **What the market usually pays.** The multiple that was cheaper than three quarters of the last ten years, times today's free cash flow a share. Spare cash is not added: what the market paid for the whole share already held it. This multiple is paid on free cash flow after interest: when you put interest back in the first way, write the multiple lower by the same share. Leave it out when there's no fair history.

## Margin and floor

- **Margin of safety.** The less sure you are, the more you take off. For businesses still becoming great, the margin follows their points on a scale: points come from goals that can be checked in the reports.
- **The bad case still has to beat a Treasury.** The price never goes above the one at which your *low* case still earns what the 10-year US Treasury pays. That yield is the only place where the outside world enters, along with exchange rates for companies that report in other money, and the federal funds rate for brokers that live on interest. There are no forecasts.

To keep the price calm, a new Treasury yield counts only after it has moved a quarter of a point from the one in use, and an exchange rate after 3%.

## When a new report arrives

1. The program takes the figures from the report's own data file, builds the twelve months as *last full year + this year so far − the same part of last year*, and moves the starting figure by exactly what changed.
2. Until somebody has read the report, it leans low: when free cash flow grew faster than profit, only the growth in profit counts. The price is marked **provisional**.
3. If a figure is missing, looks odd, was changed afterwards by the company, or moves the price by more than a fifth, the old price stays and the new one is **held** until somebody has read it.
4. A reader answers fixed questions about the text and gives a quote for each answer. The program checks that each quote stands in the report. Then the price is **confirmed**, or you get told why not.

## Kinds of business

- `free-cash-flow`: nearly every one.
- `insurer`: earnings from premiums at a normal cost ratio plus investment income, less the own funds it must add to grow.
- `broker`: earnings a share, corrected for how far the federal funds rate is from the one you assume for good.
- `heavy-investor`: a business that spends far more than it takes to stand still. Upkeep and growth are counted apart, and each dollar of growth has to earn something you name.

## What this can't do

- It can't tell you whether a business is good. You decide that; the program only holds you to what you wrote down.
- It can't see what isn't in a report: a rival's product, a law being drafted, a founder who has lost interest.
- Its cases are guesses. `explain` shows what the price would bring in the low, the middle and the high case. Look at all three.
- Small mistakes in growth or in the starting figure move the price a lot. That's why there's a margin.
- Banks don't fit, nor do young firms without free cash flow. If you can't put sensible limits on a business ten years out, give it no price.
