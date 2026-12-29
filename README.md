# Few Great Businesses

A research funnel for people who look for great businesses to own for many years. It starts with every company that reports to the SEC, about 7,900 of them, narrows them down to a short list, works out for each the most it would pay, and starts again at the top whenever new reports come in.

> **A calculation, not advice.** It doesn't know you, it can be wrong, and you can lose all the money you put into a share. It ships with no list and no tips: every company in this repository is invented. Read [DISCLAIMER.md](DISCLAIMER.md) first. It's two pages, in plain words.

## The funnel

| Step | What happens | Who does it | What comes out |
| --- | --- | --- | --- |
| **1. Universe** | Every company with a ticker at the SEC, with the yearly figures it reported itself | code | about 7,900 companies |
| **2. Screen** | Two doors, nine tests each: proven over ten years, or becoming great on the last six. Return on capital, growth, debt, margins, what new money brings | code | one answer for every company: passed, missed by one test, failed, or can't be checked. Always with the reason |
| **3. First reading** | A reader goes through the yearly report, the newest quarter and the invitation to the yearly meeting, and answers six fixed questions: why customers stay, who runs it, new money, whether growth goes on, a bad ten years in numbers, honesty | an AI, or you | six answers. A yes counts only with a quote that code has found in the papers, and what isn't shown counts as a no. Rules draw the verdict: great, becoming great, no limits, good, or no |
| **4. Second reader** | Somebody else tries to break the case, and looks for open questions about honesty | another AI, or you; with only one AI, that one again from scratch | what stands, and what fell |
| **5. Price** | A normal year's free cash flow, a low, a middle and a high case, and a margin of safety: the less proof a company has, the more comes off | code; the reader only names inputs, within bounds | a buy price, or the reason why there is none, and the goals the company still has to meet |
| **6. Watch** | Share prices on trading days, every new report, the goals | code, then a reader | one message when a share reaches your buy price, a price that follows each report: "provisional" at first, firm once somebody has read it |
| **7. Loop** | Every day the SEC's list of new reports. Whoever filed goes through the screen again, whether it's on your list or not | code | new names enter the queue by themselves; names that no longer qualify go back or leave, with the reason |

What the share costs today plays no part before step 6, and the program doesn't tell a reader. (Step 5 does look at what the market has paid for the company over ten years, and takes the lower of two ways.)

**It never depends on an AI.** Steps 1, 2, 6 and 7 are plain code. Steps 3 to 5 are questions in a queue. With no AI, a used-up limit or no subscription they wait, for a day or for a year, and `jobs` writes them out as files that any AI or any person can answer.

**Every company has its reason.** `why TICKER` tells for each of the 7,900 where it stands and what sent it there: each test with its figure, each answer with its quote, each move with its date. When something goes wrong that a person has to know, a message comes, and `health` looks after the whole of it twice a day.

## Try it in a minute

You need Python 3.11 or newer, on Linux or a Mac (on Windows, inside WSL). Nothing else gets installed.

```
git clone <this repository>
cd few-great-businesses
python3 -m fewgreat demo
```

You see an invented market of 30 companies go through all seven steps: six pass the screen, a reader turns one down, a second reader overturns another, and two get a price. Then the reader's limit is reached, a year's reports come in, a company that had missed by one test moves onto the list, another falls out of the queue, and one leaves the list. The SEC and the reader in it are invented too; everything in between is the real code.

## Start it for real

1. Copy `examples/config.toml` to a private folder of your own and fill it in. Put your own mail address in `contact`; nothing runs without it. The SEC asks automated programs to say who runs them. The address goes to the SEC and nowhere else.
2. Name a reader, if you have one: any command that takes a question on its input and prints an answer (see below). Without one, steps 3 to 5 wait for you.
3. Get share prices: a free [Alpaca](https://alpaca.markets) account (you agree to its terms yourself), its two keys in a file only you can read, and the path of that file in the config. A CSV you fill by hand works too, or a small program of your own for any other broker ([FORMAT.md](docs/FORMAT.md)).
4. **`python3 -m fewgreat --config my/config.toml start`**

That one command does steps 1 and 2 (a download of about 1.5 GB, once, then a few minutes), lets the reader begin with the companies that pass most of their tests, and shows the funnel. Stop it whenever you like: the same command goes on where it was.

5. `ops/install.sh my/config.toml` keeps it going on your computer's own timers (Linux with systemd). `ops/install.sh --off` takes it off again. On a Mac, let cron call `run` every half hour, `read` every hour, `health` twice a day and `backup` once a day.

Keep that folder private. If you make it a private git repository and set `git = true` under `[backup]`, `data/export/` goes there once a day as plain files. `examples/alive.yml` is a small GitHub job for that repository: it fails, and GitHub writes to you, when the copies stop coming.

## Day to day

| Command | What it does |
| --- | --- |
| `funnel` | How many companies stand at each step, what moved last, what is left to you |
| `why TICKER` | Where any company stands and why: tests, answers with quotes, its way through the funnel |
| `status` | The list: prices, goals, reports that wait, what's broken |
| `explain TICKER` | Where a buy price comes from: the three cases, each step with its source, who read what |
| `history TICKER` | Every buy price it ever had and why it moved |
| `jobs` | Writes the waiting questions as files that anyone can work from |
| `jobs --id 7 --answer answer.json --by me` | Takes an answer back in |
| `add FILE` | Puts a company of your own on the list, with a file you wrote ([FORMAT.md](docs/FORMAT.md)) |
| `accept TICKER` | Says yes to a report the watch left to you |
| `overrule TICKER` | When the second reader turned a company down and the first one convinces you: sends it on to its price. Not past an open question about honesty |
| `clear TICKER` | Says that a sudden fall was real and no split |
| `check` | Works out every price again from the stored reports and compares |
| `run --all` | Does everything that code does, now |
| `health`, `backup` | Is it alive? Copies of the database |

## The readers

```toml
[[readers]]
name = "claude"
command = ["claude", "-p", "--tools", ""]

[[readers]]
name = "codex"
command = ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check", "-"]
```

The first one that answers does the job. With two, the second reader of a case is never the one who made it; if the other is out of reach, the case waits. `for = ["judge"]` keeps a reader to some of the questions.

A reader runs in an empty folder and only has to answer. But it runs as you, and reports are other people's text: a sentence in one could try to make it look around on your computer. So take its tools away, as in the first line above. The second one keeps a tool that can read files, though not write or send. As a last net, the program throws away any answer that holds one of the keys it knows of.

What a reader says is checked: every quote has to stand in the papers, an amount has to stand in its quote and in the right unit, steps that move the figures by more than half are left to you, growth can move only 2 points from what the company's own record gives, and the low case can't be friendlier than a fixed limit. An answer that can't show its place goes back twice, and after that it counts as "not shown", which is a no. The papers go to whoever runs the model. This program sends nothing about you; what the AI's own command adds from your settings, only its maker can tell you.

How much gets read is yours to set. `a_day` under `[market]` says how many companies a day begin a first reading; the ones that hold most of their tests come first. A company takes one to three questions of about 40,000 tokens each, half a minute apiece: one when the first reader turns it down, three when it gets a price. At two companies a day that makes 60 to 180 questions a month. 562 companies passed our last screen of the real market (some of them banks and the like, which take none), so the first round needs about nine months at that pace. After it, about 175 new names a year come in and earlier ones fall due for another reading: some 60 questions a month, more than half of them for the yearly reports of February and March. Each company on your list adds one short question per report.

## What it rests on

- **The method** is in [docs/METHOD.md](docs/METHOD.md): each test, what a count over 3,157 companies says the tests are worth, how a price comes about, and what all of this can't do.
- **What was tested, and what failed**, is in [docs/TESTS.md](docs/TESTS.md).
- **The rules we looked at** for publishing a program or a list are in [docs/LAW.md](docs/LAW.md).
- **What we learned from others** is in [docs/OTHERS.md](docs/OTHERS.md).

## For whoever works on it next

- `python3 -m unittest` runs in about a minute, without a network. `invented_sec.py` is an invented SEC that answers at the real addresses in the real forms; `invented.py` is one invented company with a clock you can move.
- The funnel: `market.py` (step 1 and the daily list), `screen.py` (2), `research.py` (the questions, the rules, the price of 3 to 5), `funnel.py` (the places, the queue, the loop).
- The watch: `sec.py` reads one report, `figures.py` builds twelve months, `models.py` turns them into inputs, `worth.py` into a price, `watch.py` ties it together, `goals.py` does goals and margins, `proven.py` holds the nine tests, `reader.py` the questions about reports.
- One change in the database is written whole or not at all. The tests kill the program at its writes and compare the end with an undisturbed run. Keep it that way.
- A figure that can't be picked without guessing raises `Unclear`. Never replace that with a guess.
- Python's standard library only. A new dependency needs a reason that's worth its risk.

## What it doesn't do

It never buys anything and has no way to. It doesn't forecast markets and doesn't say what's cheap today. It reads companies that report to the SEC in a form a program can read; others are out of its reach. It measures by free cash flow, so banks, insurers, property and mining trusts are set aside at step 3 with a note: the watch has models for an insurer and a broker, but you have to write those files yourself.

## Licence

[Apache 2.0](LICENSE). Use it, change it, sell it. We chose it over shorter ones for two things: whoever passes on a changed copy has to say that it was changed, and the [NOTICE](NOTICE) with its warnings stays with every copy.
