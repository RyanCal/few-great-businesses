# Price to Pay

Watches good businesses for you, keeps a buy price for each one up to date from the companies' own reports, and tells you when a share gets there.

> **A calculation, not advice.** It doesn't know you, it can be wrong, and you can lose all the money you put into a share. It ships with no list and no tips: every company in this repository is invented. Read [DISCLAIMER.md](DISCLAIMER.md) first. It's one page, in plain words.

## Try it in a minute

You need Python 3.11 or newer. Nothing else gets installed.

```
git clone <this repository>
cd price-to-pay
python3 -m pricetopay demo
```

You see two years in the life of an invented company: reports arrive, the AI is switched off for a while, a goal is met, the margin of safety shrinks, a goal is lost, and it grows again.

## What it does

- **Watches the price** of each share on trading days, and writes to you once when one reaches your buy price.
- **Updates your buy price** when a quarterly or yearly report comes in, straight from the figures the company filed with the SEC, and tells you which figure moved it.
- **Checks goals** you set for businesses that aren't great yet ("keep 60 cents of each sales dollar, four quarters in a row"). Goals met raise the confidence, more confidence means a smaller margin of safety, and with enough of both the company moves up by itself. It also moves back.
- **Keeps every price it ever had**, with date, report and reason.
- **Tells you when it stops working itself.** Otherwise it's quiet: nothing when nothing happened, and nothing at night.

## How it's built

Two layers, so that it never depends on an AI:

1. **Plain code** does prices, reports, interest rates, sums and messages. No AI, no server, no subscription.
2. **A reader** reads the text of new reports for what figures don't say, like a one-off refund. The reader is any command that takes a prompt and prints an answer: Claude, Codex, a model on your own computer, or you. Every report waits in a queue until somebody has read it, for a day or for a year. Until then its price is marked provisional and leans low.

The method is in [docs/METHOD.md](docs/METHOD.md), the test results with everything that failed in [docs/TESTS.md](docs/TESTS.md).

## Set it up

1. Copy `examples/config.toml` to a private folder of your own and fill it in. Put your own mail address in `contact`; nothing runs without it. The SEC asks automated programs to say who runs them, and turned us away on the first day for not doing so. The address goes to the SEC and nowhere else.
2. Get share prices: a free [Alpaca](https://alpaca.markets) account (you agree to its terms yourself), its two keys in a file only you can read, and the path of that file in the config. Or fill a CSV by hand. Any other broker or a key store works too: a small program of your own prints the prices (`source = "command"`, see [FORMAT.md](docs/FORMAT.md)). With two sources, a price counts only when both say about the same.
3. Write a file for each company you know well. [docs/FORMAT.md](docs/FORMAT.md) explains it, `examples/companies/` has invented ones. This is the real work: deciding what a normal year looks like and how things could go wrong.
4. `python3 -m pricetopay --config my/config.toml add my/companies`
5. `ops/install.sh my/config.toml` puts it on your computer's own timers (Linux with systemd). `ops/install.sh --off` takes it off again. On other systems, let cron call `run` every half hour, `read` every hour, `health` twice a day and `backup` once a day.

Keep that folder private. If you make it a private git repository and set `git = true` under `[backup]`, `data/export/` goes there once a day as plain files. `examples/alive.yml` is a small GitHub job for that repository: it fails, and GitHub writes to you, when the copies stop coming. That's how you hear about it when the whole computer is down.

## Day to day

| Command | What it does |
| --- | --- |
| `status` | All companies, their prices, what waits, what's broken |
| `explain TICKER` | Where a buy price comes from: the three cases, each step with its source, who read the report, how far each goal is |
| `history TICKER` | Every buy price it ever had and why it moved |
| `accept TICKER` | Says yes to a report the watch left to you |
| `clear TICKER` | Says that a sudden fall was real and no split |
| `jobs` | Writes the waiting reports as files that anyone can work from |
| `jobs --id 7 --answer answer.json --by me` | Takes an answer back in |
| `check` | Works out every price again from the stored reports and compares |
| `run --all` | Does everything now |
| `health` | Is the watch itself alive? |
| `backup` | Copies the database, and pushes the plain copies to your own private git if you set that |

## The reader

```toml
[[readers]]
name = "claude"
command = ["claude", "-p", "--tools", ""]
```

It runs in an empty folder, without your keys in its environment. It is asked once per report, and again when it can't show the place it quotes. Its answer is checked: every quote must stand in the report and hold the amount, and a step that would move the price too far comes to you instead. The company's report and your notes on that company go to whoever runs the model.

## For whoever works on it next

- `python3 -m unittest` runs in seconds, without a network. `pricetopay/invented.py` is the invented world the tests live in, with a clock you can move.
- `sec.py` fetches reports and reads their figures, `figures.py` builds twelve months, `models.py` turns them into inputs, `worth.py` into a price. `watch.py` ties it together, `goals.py` does goals and margins, `proven.py` holds the nine tests, `checks.py` finds mistakes in files, `reader.py` the queue's questions and answers, `store.py` the database, `cli.py` the commands.
- One change in the database is written whole or not at all. The tests kill the program after every single write and compare the end with an undisturbed run. Keep it that way.
- A figure that can't be picked without guessing raises `Unclear`. Never replace that with a guess.
- Python's standard library only. A new dependency needs a reason that's worth its risk.

## What it doesn't do

It never buys anything and has no way to. It doesn't find companies, doesn't forecast, and doesn't say what's cheap. It reads US filings and foreign companies' yearly reports to the SEC; companies that don't file there are out of its reach.

## Licence

[Apache 2.0](LICENSE). Use it, change it, sell it. We chose it over shorter ones for two things: whoever passes on a changed copy has to say that it was changed, and the [NOTICE](NOTICE) with its warnings stays with every copy.
