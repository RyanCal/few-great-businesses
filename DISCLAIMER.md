# Before you use this

Please read this once, slowly. It is written to be understood, not to protect us.

**It is a calculator, not an adviser.** Nothing here tells you to buy, sell or hold anything. It doesn't know your age, your debts, your savings, or how you sleep after a bad week in the market. The people who wrote it are not licensed advisers.

**You can lose everything you put into a share.** Not in theory. Good companies fail, get copied, get sued, get run badly. A share that reaches its "buy price" got there because it fell, and often it fell for a reason that this program can't see.

**A buy price looks more exact than it is.** It rests on guesses about ten years ahead: how fast a business grows, what it still earns after that, how much could go wrong. Change one growth guess by two points and the price can move by a quarter. The program prints one number because you need one number to act on, not because the future is that clear.

**It has been wrong, and it will be again.** We test it by replaying years of old reports and we write down what failed, in [docs/TESTS.md](docs/TESTS.md). Those tests show whether it copies figures correctly. They do *not* show that its prices make money. Nobody has shown that, and we don't claim it.

**Results on old data prove little.** Whoever sets the assumptions already knows how the old story ended. Never read a replay as a track record.

**An AI may have read the report.** If you switch that on, a language model reads the text of each report and may suggest corrections. Models make mistakes and sound sure while they do. The program checks each quote against the report, refuses large steps and keeps the history, but a wrong reading can still get through. `explain` tells you which steps came from an AI, and from which sentence.

**The data can be wrong or late.** Companies correct their reports. Share prices arrive late or with gaps. The program can stop, and a message can get lost. Silence does not mean that nothing happened.

**No pressure, ever.** There is no hurry in this. If a message from this program makes your heart beat faster, wait a day. Never borrow to buy a share, and never use money you need in the next five years.

**Nobody pays us, and we gain nothing from what you buy.** There are no partner links, no sponsors, no paid mentions, and no company was asked. People who work on this may own shares of companies they watch with it, so this repository names no company as a buy: every example in it is invented.

**Ask a person who has to act in your interest** before you put in money that matters to you: a licensed, independent adviser who is paid by you and by nobody else. In Germany that is a *Honorar-Anlageberater*; in the US ask for a *fiduciary*.

If investing or trading has stopped feeling like a choice, stop here and talk to someone. In Germany: 0800 137 27 00 (Bundesinstitut für Öffentliche Gesundheit, free and anonymous). In the US: 1-800-MY-RESET (1-800-697-3738). Elsewhere, a doctor can tell you where to turn.

## If you publish what it gives you

The program is free to use and to change. A list of real companies with your buy prices is something else than a program:

- **In the EU**, telling the public that a share is worth buying below some price can be an *investment recommendation*, also when a private person does it, and also in a post or a repository. Then you must say who you are, separate facts from opinion, show your method and sources, and tell readers about your own holdings and interests, next to the recommendation itself. "This is not investment advice" does not get you out of it. See [docs/LAW.md](docs/LAW.md).
- **Share prices** from most sources are for your own use only. Don't put them on a public page.
- **Keep your own list private** unless you have read those rules and want to follow them.

This page is not legal advice either.
