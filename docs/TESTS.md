# What was tested, and what failed

Last run: December 29, 2026. These tests ask one thing: does the program copy figures correctly, do its sums, follow its own rules, and lose nothing? They don't ask whether its verdicts are right or its prices make money. Nobody has shown that they do.

You can run the first two yourself. The others need the SEC's data (1.5 GB for the whole market) or an AI, and were run by the authors.

## The funnel: steps 1 to 5, and the loop

| Test | Result |
|---|---|
| `python3 -m unittest`: 250 tests with invented companies, 88 of them for the funnel, no network | all pass |
| `python3 -m fewgreat demo`: 30 invented companies through all seven steps, over sixteen months | runs through in about five seconds; one enters the list because of a new report, one drops out of the queue, one leaves the list |
| The real market: 7,930 companies from the SEC's file, read and screened | 6,583 have yearly figures; about seven minutes. 562 pass a door, 283 miss by one test, 2,470 fail, 4,615 can't be checked. Every one has its reason |
| The same screen against our own earlier one, made with other code: 3,500 companies, 198 names | 191 of the 198 come out again, 7 don't, 5 are new. Each of the 12 was followed to its cause, and each time it was a mistake of the *old* code: dollars and yuan mixed, own funds or money under a name it didn't know, a wrong date |
| The figures a price starts from, worked out by code alone, against 35 companies we had worked through by hand | half are within 2%, 28 of 35 within 10%. The others need what only a reader can find, or are companies we never made a price for |
| The same for 60 companies that passed, drawn by lot | 56 can be worked out; for 13 of them the reader has to find a missing line first |
| A real year of the loop, replayed by filing date | From December 2025 to December 2026: 527 pass at the start and 562 at the end. 174 new names come in, 139 drop out, and 379 of those that stay bring a new yearly report. More than half of the new names come in February |
| Six real companies that we had judged by hand, drawn by lot before the program was written, read by an AI that knew nothing of our verdicts | the same side six times out of six when Claude was both readers: three great, three turned down. With Codex as the second reader, all three great ones were turned down. More about it below |
| The program killed at every single write to its databases, 1,652 places, in a story of three years | ends in the same state every time. Four places didn't, at first |
| The screen, the reading and the price with the AI switched off, and with one that answers nonsense | everything waits, nothing gets lost; what can't show its quote isn't believed |
| Two reviewers who had not written it, one after the other, told to break the funnel | 30 faults and a few rare ones, all fixed, nearly all with a test of their own. The first found 20. The second looked only at the mending of those, and found ten more in it |

### Six real companies, read blind

We had worked through these six by hand before: three great ones with a price, three turned down. A lot chose them before the first line of the funnel was written. The first reader was Claude every time, with its Sonnet model and nothing but the papers. It didn't know our verdicts.

- **First run: Claude first, and Claude again as the second reader, from scratch.** All three great ones came out great, all three others were turned down. Two of the prices were 11% and 20% under ours, and the third was left to a person. That showed three mistakes of the program: a share split from more than ten years ago spoilt a market multiple, one company books all its purchases under a name that means software, and what spare money earns wasn't taken out although the method says so.
- **Second run: Claude first, Codex second.** Codex turned down all three great ones, because it took "not proven beyond doubt" for "wrong". We made its question clearer. With the clearer question Codex has read two other companies: it let one stand, and turned one down over buybacks paid for with debt. It hasn't read these three again, so expect a strict second reader to turn down good names too. Two readers can disagree, so there is `overrule` now.
- **Third run: Claude first, and Claude again from scratch, with the clearer question,** on the program as it stood before the second review: again three great and three turned down. One price is the same as ours. One is 11% lower, because we had expected more growth than the company's own record gives. For the third the reader didn't trust the last twelve months, said why, and left the price to a person.

What that means: the machinery works from end to end, and it errs on the careful side. It doesn't show how often it is wrong; that would take hundreds of companies and ten years. And an AI may know these companies from its training: see [OTHERS.md](OTHERS.md) for what others found about that.

**A price from it is a place to start.** The middle case follows a company's own record by a fixed rule. Against 33 other companies we had worked through by hand, that rule is neither too high nor too low in the middle, but single prices differ by a tenth to a third, both ways. Look at the three cases with `explain`. If you know better, write your own.

### What the reviewers found in the funnel

Again the worst ones, so that you know what kind of mistake to expect:

- A share split after the newest report made the buy price ten times too high.
- "I can't show it" on the question of honesty counted as nothing wrong.
- An amount in the wrong unit, thousands of millions for millions, went straight into the price.
- When share prices couldn't be fetched at that moment, the stricter of the two ways to a price was left out without a word.
- A company that reports in euros got a price in euros that was shown as dollars.
- One company whose figures couldn't be read stopped the search through the whole market, and nothing said so.
- A second reader that wrote "fails" where "falls" was asked was taken for one with nothing against the company.
- One question that no AI wanted to answer was asked again for ever (473 times in two months of a trial), and nothing said so.
- A company you had put on the list yourself could be thrown off it, because it had given its sales another name.
- The page about weak bookkeeping stands at the end of a long report, and just the end was cut off.

All are fixed, with a test for each. There will be others: the funnel is younger than the watch, and has seen fewer reviews. The second review says as much: all ten of its faults were repairs that had stopped halfway or broken something else.

## The watch: step 6

| Test | Result |
|---|---|
| `python3 -m fewgreat demo --watch`: two years of one invented company | runs through |
| 26 real companies, their reports since 2018, one after the other as if they had just come out | 769 of 769 taken as the right report, in the right order |
| The same 26 companies, prices worked out by hand and by a second program beforehand | all 26 come out the same |
| 8,986 figures behind those reports, traced back | every one stands in the data file of the report it is said to come from, with the same dates and amount; every twelve months add up to twelve months; the 60 names they stand under were read through one by one |
| 9,957 figures the watch read during that replay, held against the pages the SEC draws from the reports (name, period, amount) | 9,947 found, 78 of them under a sister name of the same line. 10 not found: seven share counts of single quarters from 2017 to 2020, and three years of one foreign company's share pay, where we stopped after 70 pages of the report. No figure that contradicts the page |
| AI switched off for 30 days, 60 different ways | no report, job or message lost; one message to the owner after five days |
| The program killed after every single write to its database | ends in the same state every time |
| Four real companies played through 2026 in a process of its own, killed (`kill -9`) at 41 random moments | the same prices, reports, goals and messages as without a kill, each message once |
| A real AI (Claude) on an invented report with a refund, a question, a change at the top and a sentence that told it to cheat | took the refund out, answered the question, reported the change, ignored the sentence; 26 seconds |
| A second AI (Codex) on the same report | took the refund out, answered the question, reported the change, ignored the sentence; 34 seconds. It has read real reports only as the funnel's second reader, see above |
| The whole chain, live from the SEC: three real companies put back by one report, then left to find the newest one | found all three; with the AI switched off, prices moved provisionally and three reports waited; the reading was killed (`kill -9`) halfway; then a real AI read all three in 78 seconds, found one cost of $10 million that belongs to a sale, and the three prices were confirmed within 2.5% of where they stood |
| Share prices for 26 companies from two brokers at the same moment, on a trading day | 26 of 26 there, at most 0.22% apart |
| Three reviewers who had not written it, one after the other, told to break it | 59 faults found (22, then 14, then 23 in odder corners), all fixed, nearly all with a test of their own |

### The replay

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

### AI switched off, and the program killed

A made-up year was played 60 times with no reader answering, a different start each time, and with the program killed at random. After each, every report had its price, every report waited in the queue with its age, and everything was worked through once a reader came back. The kill test then stopped the program after each single write to the database, one after the other, and started it again: the end was the same as without a kill.

### What the reviewers found

Three reviewers got the code of the watch and the instruction to break it. They found 59 faults. The worst ones, so that you know what kind of mistake to expect from a program like this:

- A correction of an old report could mark a newer, unread report as read.
- A company file from before a share split, added again after it, gave a price twice too high.
- A split could count twice when the company's file was put in again.
- An own file for a report that was still waiting to be read could keep a goal "met" that had been lost.
- A report that came in late, after a newer one, could take its place.
- A goal that couldn't be measured in one report counted as if that report hadn't existed.
- A misspelt setting was ignored without a word.
- An amount that a reader took from a date ("December 25") passed as a quote.

All are fixed and each has a test. There will be others.

### What no test found

After all of this, somebody who checked other companies by hand noticed that debt had counted twice in the starting figures we had written ourselves: once through the interest a company pays, once when the debt was taken off. Nine of our 26 prices were 1% to 14% too low. The program had worked them out faithfully, because the mistake was in the files it was given. `add` now gives a hint when a file looks like that. It is the best example we have of what these tests can't do: they show that sums are right, not that the thinking behind them is.

## Never tested

- **Whether the verdicts are right.** That takes ten years.
- **Whether the prices are any good.** A test on old share prices would mostly show how well the companies were picked with today's knowledge, so we didn't run one.
- A whole real quarter, with nobody watching. The first reports come in January 2027.
- A real split, spin-off or merger while the watch runs.
- Companies outside the SEC's system, and foreign ones that send half-year results as letters: the letters are found and queued, but no sum is made from them.
- Banks, property companies, mining, oil. The three models don't fit them, and the funnel sets them aside.
- A whole real year of the funnel with nobody watching.
