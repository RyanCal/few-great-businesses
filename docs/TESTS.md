# What was tested, and what failed

Last run: December 28, 2026. These tests ask one thing: does the watch copy figures correctly, do its sums, and lose nothing? They don't ask whether its prices make money. Nobody has shown that they do.

You can run the first two yourself. The others need a few hundred megabytes of reports from the SEC and were run by the authors.

| Test | Result |
|---|---|
| `python3 -m unittest`: 162 tests with invented companies, no network | all pass |
| `python3 -m pricetopay demo`: two years of one invented company | runs through |
| 26 real companies, their reports since 2018, one after the other as if they had just come out | 769 of 769 taken as the right report, in the right order |
| The same 26 companies, prices worked out by hand and by a second program beforehand | all 26 come out the same |
| 8,986 figures behind those reports, traced back | every one stands in the data file of the report it is said to come from, with the same dates and amount; every twelve months add up to twelve months; the 60 names they stand under were read through one by one |
| 9,957 figures, the ones above and those of the year before in the same reports, held against the pages the SEC draws from them (name, period, amount) | 9,947 found, 78 of them under a sister name of the same line. 10 not found: seven share counts of single quarters from 2017 to 2020, and three years of one foreign company's share pay, where we stopped after 70 pages of the report. No figure that contradicts the page |
| AI switched off for 30 days, 60 different ways | no report, job or message lost; one message to the owner after five days |
| The program killed after every single write to its database | ends in the same state every time |
| Four real companies played through 2026 in a process of its own, killed (`kill -9`) at 41 random moments | the same prices, reports, goals and messages as without a kill, each message once |
| A real AI (Claude) on an invented report with a refund, a question, a change at the top and a sentence that told it to cheat | took the refund out, answered the question, reported the change, ignored the sentence; 26 seconds |
| A second AI (Codex) on the same report | took the refund out, answered the question, reported the change, ignored the sentence; 34 seconds. Not tried on a real report yet |
| The whole chain, live from the SEC: three real companies put back by one report, then left to find the newest one | found all three; with the AI switched off, prices moved provisionally and three reports waited; the reading was killed (`kill -9`) halfway; then a real AI read all three in 78 seconds, found one cost of $10 million that belongs to a sale, and the three prices were confirmed within 2.5% of where they stood |
| Share prices for 26 companies from two brokers at the same moment, on a trading day | 26 of 26 there, at most 0.22% apart |
| Three reviewers who had not written it, one after the other, told to break it | 59 faults found (22, then 14, then 23 in odder corners), all fixed, nearly all with a test of their own |

## The replay

26 companies (ordinary ones, three insurers, a broker, a foreign one that reports in euros, three that invest far more than they need to keep going). For each, the watch was put back to the first report it could read, then given every later report at the minute it came out, one run after each, with somebody saying yes to each.

- **769** reports arrived. Every one was taken once, as what it was, for the right period.
- **546** changed the price at once, marked provisional.
- **218** were held back for a reader, because the starting figure moved more than 15%, the price moved more than 20%, or a figure was missing. That is a lot. It is on purpose: in 2020 to 2022 most companies had years that were not normal, and a price from such a year is worth nothing until somebody has read why.
- **5** changed nothing (corrections of older reports).

**What it could not read.** It says so and keeps the old price. All of these are old:

- one company's share counts before 2024, given for each class of share and not in total (24 reports),
- an insurer's premiums in two quarters of 2018, tagged in a way it doesn't know,
- share pay at one company from 2020 to 2022, and equipment at another in one quarter of 2021, both under tags of their own,
- reports so early that a full year before them was missing (the first one to four of each company).

**What it takes from the year before.** Some small lines, like software bought or new leases, stand only in a company's yearly report. In between, the watch goes on with the last yearly figure. That was so in 64 of the 8,986 figures.

Companies change the names of their figures without notice. When that happens again, you get a message and a held price, not a wrong one. Then you add the new name under `tags` in the company's file.

## AI switched off, and the program killed

A made-up year was played 60 times with no reader answering, a different start each time, and with the program killed at random. After each, every report had its price, every report waited in the queue with its age, and everything was worked through once a reader came back. The kill test then stopped the program after each single write to the database, one after the other, and started it again: the end was the same as without a kill.

## What the reviewers found

Three reviewers got the code and the instruction to break it. They found 59 faults. The worst ones, so that you know what kind of mistake to expect from a program like this:

- A correction of an old report could mark a newer, unread report as read.
- A company file from before a share split, added again after it, gave a price twice too high.
- A split could count twice when the company's file was put in again.
- An own file for a report that was still waiting to be read could keep a goal "met" that had been lost.
- A report that came in late, after a newer one, could take its place.
- A goal that couldn't be measured in one report counted as if that report hadn't existed.
- A misspelt setting was ignored without a word.
- An amount that a reader took from a date ("December 25") passed as a quote.

All are fixed and each has a test. There will be others.

## What no test found

After all of this, somebody who checked other companies by hand noticed that debt had counted twice in the starting figures we had written ourselves: once through the interest a company pays, once when the debt was taken off. Nine of our 26 prices were 1% to 14% too low. The program had worked them out faithfully, because the mistake was in the files it was given. `add` now gives a hint when a file looks like that. It is the best example we have of what these tests can't do: they show that sums are right, not that the thinking behind them is.

## Never tested

- **Whether the prices are any good.** A test on old share prices would mostly show how well the companies were picked with today's knowledge, so we didn't run one.
- A whole real quarter, with nobody watching. The first reports come in January 2027.
- A real split, spin-off or merger while the watch runs.
- Companies outside the SEC's system, and foreign ones that send half-year results as letters: the letters are found and queued, but no sum is made from them.
- Banks, property companies, mining, oil. The three models don't fit them.
