"""The commands: `python3 -m pricetopay --help`."""
import argparse
import csv
import fcntl
import json
import os
import subprocess
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, checks, config, funnel, goals, market, messages, quotes, rates, reader, research, screen, watch
from .figures import Unclear
from .net import Offline
from .store import Store

DISCLAIMER = ("This is a calculation, not advice. It can be wrong, and so can the figures and the AI that read them. "
              "You can lose all the money you put into a share. Nothing here says you should buy.")


def scale_of(cfg):
    p = cfg["data"] / "scale.json"
    if not p.exists():
        return None
    scale = json.loads(p.read_text())
    checks.scale_file(scale)
    return scale


def first_scale(cfg):
    """The scale that comes with the program, until you put your own in the data folder."""
    p = cfg["data"] / "scale.json"
    if not p.exists():
        p.write_text((Path(__file__).parent.parent / "examples" / "scale.json").read_text())


def market_of(cfg, store):
    return market.Market(cfg["data"], store.clock)


def once_at_a_time(cfg, name):
    """Two runs of the same command never overlap. The lock goes when the program does, even after a kill."""
    f = open(cfg["data"] / f".{name}.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return f


def cmd_start(cfg, store, a):
    """The funnel from nothing: load every company, screen them, and begin with the reading. Stopped halfway, it goes on where it was."""
    lock = once_at_a_time(cfg, "run")
    if lock is None:
        print("another run is at work")
        return 0
    if not cfg["market"]["on"]:
        print(f"The whole market is off. Set `on = true` under [market] in {cfg['file']}.")
        return 2
    print(DISCLAIMER + "\n")
    first_scale(cfg)
    net, m, scale = watch.net_for(cfg), market_of(cfg, store), scale_of(cfg)
    goals.new_scale(store, cfg, scale)
    if rates.average(store, "treasury_10y", 30) is None:
        rates.fetch(store, net, ("EUR",))
        store.tried("rates", True)
    funnel.start(store, cfg, m, net, lambda x: print(x, flush=True))
    src = _source(net, cfg)
    if isinstance(src, quotes.Closed):
        print(f"Step 5 waits, because there are no share prices yet: {src.why}")
    if cfg["readers"]:
        print("Steps 3 to 5. The readers begin", flush=True)
        for t, what in funnel.work(store, cfg, m, net, scale, a.most, src=src):
            print(f"  {t}: {what}", flush=True)
    else:
        print("Steps 3 to 5 wait: no reader is set up. `jobs` writes the questions as files for any AI or person")
    messages.send_waiting(store, cfg)
    export(cfg, store)
    print()
    return cmd_funnel(cfg, store, a)


def _source(net, cfg):
    """Where share prices come from. One that can't be opened, for want of a key, makes the prices wait, never go without."""
    try:
        return quotes.source(net, cfg["prices"])
    except (Offline, OSError) as e:
        return quotes.Closed(str(e))


def cmd_funnel(cfg, store, a):
    """How many companies stand at each step, and what moved last."""
    n = funnel.counts(store)
    if not sum(n.values()):
        print("Nothing is loaded yet. `start` begins.")
        return 0
    judged, passed = sum(n.values()) - n["unknown"] - n["gone"], sum(n[k] for k in ("other", "judge", "challenge", "price", "yours", "no", "list", "left"))
    rows = [("1  At the SEC", sum(n.values()) - n["gone"], f"{n['unknown']} can't be checked"),
            ("2  Judged by the screen", judged, f"{passed} have passed, {n['near']} missed it by one test, {n['failed']} failed"),
            ("3  First reading", n["judge"], f"waiting; {n['no']} read and turned down; {n['other']} need another sum than free cash flow"),
            ("4  Second reader", n["challenge"], "waiting"),
            ("5  Price", n["price"], f"waiting; {n['yours']} left to you"),
            ("6  On the list", n["list"], f"watched; {n['left']} have left it")]
    for a_, b, c in rows:
        print(f"{a_:26}{b:>6}  {c}")
    last = store.one("SELECT * FROM step WHERE name='market'")
    print(f"7  {'New reports of the market':23}{'':>6}  last looked at {(last['last_ok'] or 'never')[:16] if last else 'never'}"
          + (f", FAILS: {last['note'][:100]}" if last and last["fails"] else ""))
    moves = store.all("SELECT m.*,p.name FROM move m LEFT JOIN place p USING(cik) WHERE m.now IN ('list','left','no','yours') OR m.was IN ('list','judge','challenge','price') "
                      "ORDER BY m.id DESC LIMIT 12")
    if moves:
        print("\nLast moves")
    for r in moves:
        print(f"  {r['at'][:10]}  {r['ticker']:6} {funnel.PLACES.get(r['was'], 'new')} → {funnel.PLACES[r['now']]}. {(r['reason'] or '')[:150]}")
    for r in store.all("SELECT * FROM place WHERE place='yours' ORDER BY since"):
        print(f"\nLeft to you: {r['ticker']}, {r['name']}. {r['reason']}")
    print("\n`why TICKER` tells where any company stands and why.")
    return 0


def cmd_why(cfg, store, a):
    """Where a company stands in the funnel and why: every test, every answer with its quote, every move."""
    p = store.one("SELECT * FROM place WHERE ticker=?", a.ticker)
    if p is None:
        print(f"{a.ticker} isn't in the funnel: the SEC's list of companies has no such ticker" + ("" if store.mark("screened") else ", or `start` hasn't finished"))
        return 1
    print(DISCLAIMER + "\n")
    print(f"{p['name']} ({p['ticker']}): {funnel.PLACES[p['place']]}, since {p['since'][:10]}.\n{p['reason']}\n")
    y, why = market_of(cfg, store).figures(p["cik"])
    if y is None:
        print(f"Its figures: {why}")
    else:
        for d in screen.doors(cfg["data"]):
            x = screen.ask(d, y, store.clock().date().isoformat())
            print(f"{d['say']}: {x['result']}. {x['reason']}")
            for t in x["tests"]:
                print(f"  {'holds ' if t['held'] else 'missed'} {t['say']}: {t['shown']}, {t['line']} asked")
    j = funnel.body_of(p).get("judged")
    if j:
        print(f"\nRead for the year to {j['year_end']}, by {' and then '.join(j['by'].values())}: {research.VERDICTS[j['verdict']]}. {j['what']}")
        for q, x in j["answers"].items():
            print(f"  {q.replace('-', ' '):12}{'yes' if x['ok'] else 'no ' if x['ok'] is False else 'not shown'}{', the second reader says no' if x.get('fell') else ''}: {x['say']}"
                  + (f"\n              “{x['quote']}”" if x["quote"] else ""))
        print(f"  Against it: {j['against']}")
    print("\nIts way so far")
    for r in store.all("SELECT * FROM move WHERE cik=? ORDER BY id", p["cik"]):
        print(f"  {r['at'][:10]}  {funnel.PLACES.get(r['was'], 'new')} → {funnel.PLACES[r['now']]}: {(r['reason'] or '')[:300]}")
    if store.company(a.ticker):
        print(f"\n`explain {a.ticker}` shows how its buy price comes about.")
    return 0


def cmd_run(cfg, store, a):
    """Everything that is due: rates, reports, prices, the whole market, messages. Safe to call as often as you like."""
    lock = once_at_a_time(cfg, "run")
    if lock is None:
        print("another run is at work")
        return 0
    net, scale, bad = watch.net_for(cfg), scale_of(cfg), []
    goals.new_scale(store, cfg, scale)

    def step(name, fn):
        try:
            print(name, fn())
        except Exception as e:
            store.tried(name, False, f"{type(e).__name__}: {e}")
            bad.append(name)
            print(name, "failed:", type(e).__name__, str(e)[:200])
    if a.all or watch.due(store, "rates", 20 * 60):
        step("rates", lambda: watch.look_at_rates(store, cfg, net))
    if a.all or watch.due(store, "reports", 55):
        step("reports", lambda: watch.look_for_reports(store, cfg, net, scale))
    at = store.clock()
    if a.all or watch.market_open(at) or watch.due(store, "prices", 6 * 60):
        step("prices", lambda: len(watch.look_at_prices(store, cfg, quotes.source(net, cfg["prices"]))))
    if cfg["market"]["on"] and store.mark("screened") and (a.all or watch.due(store, "market", 3 * 60)):
        step("market", lambda: funnel.look_at_market(store, cfg, market_of(cfg, store), net, print))
    step("messages", lambda: messages.send_waiting(store, cfg))
    export(cfg, store)
    return 0


def cmd_read(cfg, store, a):
    """Let a reader work through what waits: new reports first, then the companies in the funnel. Without one, all of it keeps waiting."""
    lock = once_at_a_time(cfg, "read")
    if lock is None:
        return 0
    net, scale = watch.net_for(cfg), scale_of(cfg)
    done = reader.read_waiting(store, cfg, net, scale, a.most)
    if cfg["market"]["on"] and len(done) < a.most and not store.one("SELECT 1 FROM job WHERE kind='read' AND state='waiting' AND note='no reader answered'"):
        done += funnel.work(store, cfg, market_of(cfg, store), net, scale, a.most - len(done), src=_source(net, cfg))
    print(done)
    messages.send_waiting(store, cfg)
    export(cfg, store)
    return 0


def cmd_add(cfg, store, a):
    """Take company files into the watch."""
    net, scale, bad = watch.net_for(cfg), scale_of(cfg), 0
    goals.new_scale(store, cfg, scale)
    if rates.average(store, "treasury_10y", 30) is None or a.rates:
        rates.fetch(store, net, ("EUR",))
        store.tried("rates", True)
    for path in a.files:
        for p in sorted(Path(path).glob("*.json")) if Path(path).is_dir() else [Path(path)]:
            try:
                c = json.loads(p.read_text())
                r = watch.add_company(store, cfg, net, c, scale, a.back)
                funnel.added(store, c)
                b = store.buy(c["ticker"])["new"]
                print(f"{p.stem}: " + (f"buy {watch.money(b)}, set by the {r.set_by}" if b is not None else "taken in, without a buy price"))
                hint = checks.debt_twice(c)
                if hint and b is not None:
                    print(f"{p.stem}: look again. {hint}")
            except Exception as e:
                bad += 1
                print(f"{p.stem}: NOT taken in. {type(e).__name__}: {e}")
    export(cfg, store)
    return 1 if bad else 0


def cmd_status(cfg, store, a):
    """What the watch knows now."""
    print(DISCLAIMER + "\n")
    print(f"{'':6}{'buy':>9}  {'state':12}{'price':>9} {'above':>6}  report to    next")
    for c in store.companies():
        t = c["ticker"]
        b, h = store.buy(t), store.held(t)
        q = store.one("SELECT * FROM quote WHERE ticker=? ORDER BY day DESC LIMIT 1", t)
        m = json.loads(b["body"])["period_end"] if b and b["body"] else ""
        buy = b["new"] if b else None
        value = watch.comparable(c, q["day"], q["close"])[0] if q else None
        above = f"{value / buy - 1:+.0%}" if buy and value else ""
        note = "a newer report waits: " + (h["note"] or "") if h else ""
        print(f"{t:6}{watch.money(buy):>9}  {(b['state'] if b else c['status']):12}"
              f"{watch.money(q['close']) if q else '':>9} {above:>6}  {m:12} {note[:90]}")
    on_scale = [c for c in store.companies() if goals.goals_of(store, c)]
    if on_scale:
        print("\nGoals and confidence")
    for c in on_scale:
        st = {r["id"]: r for r in store.all("SELECT * FROM goal_state WHERE ticker=?", c["ticker"])}
        G = goals.goals_of(store, c)
        met = sum(1 for g in G if g["id"] in st and st[g["id"]]["state"] == "met")
        early = store.mark(f"early:{c['ticker']}")
        print(f"{c['ticker']:6}{c['status']:10}{goals.points(store, c):4} of 100, {met} of {len(G)} goals met" + (f"; {early}" if early else ""))
        for g in G:
            r = st.get(g["id"])
            if not r or r["state"] != "met":
                print(f"        {(r['state'] if r else 'open'):7}{g['say'][:90]}  ({r['note'] if r else 'not checked yet'})")
    jobs = store.all("SELECT * FROM job WHERE kind='read' AND state!='done' ORDER BY created")
    yours = [j for j in jobs if j["state"] == "owner"]
    if yours:
        print("\nLeft to you: " + "; ".join(f"{j['ticker']}, {(j['note'] or '')[:80]}" for j in yours)
              + "\n  Look at the report, then `accept TICKER`, or `jobs --id N --answer FILE`, or `add` a new company file")
    print(f"\n{len(jobs) - len(yours)} reports wait to be read")
    for j in jobs:
        if j["state"] == "owner":
            continue
        age = store.clock() - datetime.fromisoformat(j["created"])
        print(f"  {j['ticker']:6}{j['key']}  {age.days}d {age.seconds // 3600}h old, {j['tries']} tries  {(j['note'] or '')[:80]}")
    print()
    for s in store.all("SELECT * FROM step ORDER BY name"):
        if " " in s["name"] and not s["fails"]:
            continue
        print(f"  {s['name']:10} last good {s['last_ok'] or 'never'}  {('FAILS: ' + s['note'][:100]) if s['fails'] else ''}")
    n = store.one("SELECT count(*) n FROM message WHERE sent IS NULL")["n"]
    print(f"  {n} messages wait to be sent")
    return 0


def cmd_history(cfg, store, a):
    """Every buy price a company has had, and why it moved."""
    for r in store.all("SELECT * FROM price WHERE ticker=? ORDER BY id", a.ticker):
        ch = "; ".join(f"{x['say']} {x['old']} → {x['new']}" for x in json.loads(r["moved"] or "[]"))
        print(f"{r['at'][:16]}  {watch.money(r['old']):>8} → {watch.money(r['new']):<8} {r['state']:12}{r['cause']:8}"
              f"{r['accession'] or ''}  {ch}  {r['note'] or ''}")
    return 0


def cmd_jobs(cfg, store, a):
    """Write waiting reports as files any AI or person can work from, or take an answer back in."""
    if a.answer:
        job = store.one("SELECT * FROM job WHERE id=?", a.id)
        if job is None:
            print(f"there is no job {a.id}. `jobs` lists them")
            return 1
        if job["kind"] != "read":
            return _by_hand(cfg, store, a, job)
        body = json.loads(job["body"])
        from . import text
        words = text.plain(watch.net_for(cfg).get(body["report"]["url"]))
        answer, dropped = reader.check_answer(reader.answer_in(Path(a.answer).read_text()), words, body)
        if dropped:
            print("Not taken. Nothing has changed. What's wrong:\n- " + "\n- ".join(dropped))
            return 1
        print(reader.apply(store, cfg, a.id, a.by, answer, [], scale_of(cfg)))
        return 0
    from . import text
    out = cfg["data"] / "jobs"
    out.mkdir(exist_ok=True)
    begun = [r["id"] for r in store.all("SELECT id FROM job WHERE kind IN ('challenge','price') AND state!='done' ORDER BY id")]
    first = [r["id"] for r in store.all("SELECT job.id FROM job JOIN place ON job.key='judge:'||place.cik||':'||place.year_end WHERE kind='judge' AND state!='done' "
                                        "ORDER BY rank LIMIT ?", max(1, cfg["market"]["a_day"]))]
    for i in begun + first:
        j = store.one("SELECT * FROM job WHERE id=?", i)
        net = watch.net_for(cfg)
        try:
            _, _, question = funnel.prepare(store, cfg, market_of(cfg, store), net, j, _source(net, cfg))
        except funnel.Aside as e:
            print(f"{j['ticker']}: no question to write, {e}")
            continue
        except Exception as e:          # one company must not keep the others from being written
            print(f"{j['ticker']}: not now, {type(e).__name__}: {e}")
            continue
        if question:
            p = out / f"{j['id']}-{j['ticker']}-{j['kind']}.md"
            p.write_text(question)
            print(p)
    for j in store.all("SELECT * FROM job WHERE kind='read' AND state!='done' ORDER BY created"):
        body = json.loads(j["body"])
        try:
            words = text.plain(watch.net_for(cfg).get(body["report"]["url"]))
        except Exception as e:
            words = f"(The report could not be fetched, {type(e).__name__}. Open it yourself: {body['report']['url']})"
        p = out / f"{j['id']}-{j['ticker']}.md"
        p.write_text(reader.prompt_of(body, words, cfg["reader_text"]))
        print(p)
    return 0


def _by_hand(cfg, store, a, job):
    """An answer somebody wrote for one of the funnel's own questions."""
    net = watch.net_for(cfg)
    if job["state"] == "done":
        print("that job is done already")
        return 1
    try:
        body, words, _ = funnel.prepare(store, cfg, market_of(cfg, store), net, job, _source(net, cfg))
    except funnel.Aside as e:
        print(f"The funnel sets this company aside by itself: {e}")
        return 1
    body["turned_away"] = []
    store.take_job("by hand", only=job["id"])
    print(funnel.take(store, cfg, net, store.one("SELECT * FROM job WHERE id=?", job["id"]), body, words,
                      reader.answer_in(Path(a.answer).read_text()), a.by, scale_of(cfg)))
    for bad in json.loads(store.one("SELECT body FROM job WHERE id=?", job["id"])["body"]).get("turned_away", []):
        print("- " + bad)
    messages.send_waiting(store, cfg)
    export(cfg, store)
    return 0


def cmd_explain(cfg, store, a):
    """Where a company's buy price comes from: cases, steps, who read what."""
    c = store.company(a.ticker)
    if c is None:
        print(f"{a.ticker} isn't in the watch")
        return 1
    print(DISCLAIMER + "\n")
    r, b = c["review"], store.buy(a.ticker)
    print(f"{c['name']}, {c['status']}. {c['why']}")
    print(f"Buy price {watch.money(b['new'] if b else None)}, {b['state'] if b else 'none'}. Rests on the {r['filing']['form']} to {r['filing']['period_end']}, "
          f"reviewed {r['date']} by {r['by']}.")
    body = json.loads(b["body"]) if b and b["body"] else None
    if body:
        print(f"Set by the {body['set_by']}, after a safety margin of {body['margin']:.0%}. Bought there, a year brings about "
              + ", ".join(f"{v:.1%} in the {k} case" for k, v in body["returns"].items()) + ".")
        print(f"The low case has to bring {body['floor'] or r.get('floor'):.2%}, what the 10-year Treasury paid when that was last counted.")
        print("Starts from " + ", ".join(f"{k.replace('_', ' ')} {v:,.2f}" for k, v in body["inputs"].items() if v is not None) + ".")
    for k, words in (("adjustments", "Steps from the reported to a normal year"), ("net_adjustments", "Steps in cash and debt"),
                     ("own_funds_adjustments", "Steps in own funds")):
        for i, s in enumerate(r.get(k, [])):
            if not i:
                print(words + ", in millions:")
            print(f"  {s.get('millions', s.get('by_quarter'))}  {s['name']}, {s['kind']}. {s.get('source', '')}")
    for g in goals.goals_of(store, c):
        st = store.one("SELECT * FROM goal_state WHERE ticker=? AND id=?", a.ticker, g["id"])
        print(f"Goal {st['state'] if st else 'open'}: {g['say']} ({st['note'] if st else 'not checked yet'})")
    return 0


def cmd_accept(cfg, store, a):
    """Say yes to the newest report of a company, when the watch left the last step to you."""
    print(reader.accept(store, cfg, a.ticker, a.by, scale_of(cfg)))
    export(cfg, store)
    return 0


def cmd_overrule(cfg, store, a):
    """Send a company on to its price although the second reader said no: you have read both sides."""
    print(funnel.overrule(store, a.ticker))
    export(cfg, store)
    return 0


def cmd_clear(cfg, store, a):
    """Tell the watch that a sudden move in a share price was real, and no split."""
    store.mark(f"doubt:{a.ticker}", "")
    print("clear")
    return 0


def cmd_health(cfg, store, a):
    """Is the watch itself alive? Meant to run from its own timer, apart from everything else."""
    trouble = health(cfg, store)
    key = "|".join(sorted(t.split(":")[0] for t in trouble))
    if trouble and store.mark("trouble") != key:
        store.say(f"trouble:{store.stamp}", "The price watch has a problem.\n\n" + "\n".join("- " + t for t in trouble)
                  + "\n\nUntil it's fixed, don't count on hearing when a price is reached.")
        store.mark("trouble", key)
    if not trouble and store.mark("trouble"):
        store.mark("trouble", "")
        store.say(f"well:{store.stamp}", "The price watch works again.")
    messages.send_waiting(store, cfg)
    print("\n".join(trouble) or "well")
    return 1 if trouble else 0


def health(cfg, store):
    now, out = store.clock(), []
    steps = {r["name"]: r for r in store.all("SELECT * FROM step")}
    tickers = [c["ticker"] for c in store.companies("great", "becoming", "no-price")]

    def silent(name, hours):
        r = steps.get(name)
        last = datetime.fromisoformat(r["last_ok"]) if r and r["last_ok"] else None
        return (last is None or now - last > timedelta(hours=hours)), last, (r["note"] if r else "") or ""
    for name, hours, words in (("prices", 100, "share prices"), ("reports", 30, "new reports from the SEC")):
        bad = [t for t in tickers if silent(f"{name} {t}", hours)[0]]
        if bad and len(bad) == len(tickers):
            _, last, note = silent(f"{name} {bad[0]}", hours)
            out.append(f"{words}: nothing fetched since {last.date() if last else 'the start'}" + (f" ({note[:140]})" if note else ""))
        elif bad:
            out.append(f"{words} for {', '.join(bad)}: nothing fetched for a while ({silent(f'{name} {bad[0]}', hours)[2][:140]})")
    for name, r in steps.items():
        if name.startswith("source ") and silent(name, 100)[0] and not out:
            out.append(f"{name[7:]}, one of the two sources for share prices, has given nothing since {(r['last_ok'] or 'the start')[:10]} ({(r['note'] or '')[:140]})")
    no, last, note = silent("rates", 120)
    if no:
        out.append(f"interest rates: nothing fetched since {last.date() if last else 'the start'}" + (f" ({note[:140]})" if note else ""))
    if cfg["market"]["on"] and store.mark("screened"):
        no, last, note = silent("market", 50)
        if no:
            out.append(f"the whole market: nobody has gone through the SEC's new reports since {last.date() if last else 'the start'}" + (f" ({note[:140]})" if note else ""))
        asked = store.one("SELECT count(*) n, min(created) a FROM job WHERE kind IN ('judge','challenge','price') AND state!='done' AND state!='owner'")
        no, last, note = silent("research", 24 * 7)
        if no and cfg["readers"] and cfg["market"]["a_day"] and asked["n"] and asked["a"] < (now - timedelta(days=7)).isoformat():
            out.append(f"the funnel's readers: {asked['n']} companies wait, and no question has been answered since {last.date() if last else 'the start'}" + (f" ({note[:140]})" if note else ""))
    b = store.one("SELECT * FROM step WHERE name='backup'")
    if b and b["fails"] >= 3:
        out.append(f"backups: the last {b['fails']} failed ({(b['note'] or '')[:140]})")
    stuck = store.one("SELECT count(*) n, min(at) a FROM message WHERE sent IS NULL AND at<?", (now - timedelta(hours=26)).isoformat())
    if stuck["n"]:
        out.append(f"messages: {stuck['n']} could not be sent since {stuck['a'][:10]}")
    return out


def cmd_backup(cfg, store, a):
    """Copy the database (the last seven are kept) and, if set, push the plain copies to the settings folder's own git."""
    lock = once_at_a_time(cfg, "backup")
    if lock is None:
        return 0
    try:
        d = cfg["data"] / "copies"
        d.mkdir(exist_ok=True)
        new = d / f"watch-{store.clock():%Y-%m-%d}.db"
        new.unlink(missing_ok=True)
        store.db.execute("VACUUM INTO ?", (str(new),))
        for old in sorted(d.glob("watch-*.db"))[:-7]:
            old.unlink()
        export(cfg, store)
        if cfg["backup"].get("git"):
            _push(cfg)
        store.tried("backup", True)
        print("copied to", new)
    except Exception as e:
        store.tried("backup", False, f"{type(e).__name__}: {str(e)[:300]}")
        print("failed:", type(e).__name__, str(e)[:300])
        return 1
    return 0


def _push(cfg):
    """Commit data/export, and only that, in the repository that holds the settings file."""
    def git(*args):
        r = subprocess.run(["git", "-C", str(cfg["file"].parent), *args], capture_output=True, text=True, timeout=180,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if r.returncode:
            raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[-200:]}")
        return r.stdout
    git("add", "--", str(cfg["data"] / "export"))
    if git("diff", "--cached", "--name-only").strip():
        git("commit", "-q", "-m", "What the watch knows today", "--", str(cfg["data"] / "export"))
    git("pull", "-q", "--rebase", "--autostash")
    git("push", "-q")


def cmd_demo(cfg, store, a):
    """The whole funnel on an invented market. Needs no keys, no network, no settings and no AI."""
    from . import demo
    (demo.play if a.watch else demo.play_funnel)()
    print("\n" + DISCLAIMER)
    return 0


def cmd_check(cfg, store, a):
    """Work every price out again from the stored reports and compare."""
    bad, scale = 0, scale_of(cfg)
    for c in store.companies("great", "becoming"):
        b = store.buy(c["ticker"])
        body = json.loads(b["body"])
        try:
            x, p, m, base, margin = watch.work_out(store, cfg, c, b["accession"], scale, confirmed=b["state"] == "confirmed",
                                                   floor=body.get("floor") or c["review"].get("floor") or watch._floor(store))
        except Unclear as e:
            bad += 1
            print(f"{c['ticker']:6}{watch.money(b['new']):>8} can't be worked out again now: {e}")
            continue
        # after a split the price in use isn't rounded to the usual step
        same = p.buy == b["new"] or b["cause"] == "split" and p.raw and abs(p.raw / b["raw"] - 1) < 0.002
        bad += not same
        print(f"{c['ticker']:6}{watch.money(b['new']):>8} {'same' if same else 'NOW ' + watch.money(p.buy)}")
    return 1 if bad else 0


def export(cfg, store):
    """Plain copies beside the database, for backups and for whoever comes next."""
    d = cfg["data"] / "export"
    d.mkdir(exist_ok=True)

    def table(name, sql):
        rows = store.all(sql)
        tmp = d / f".{name}.{os.getpid()}"
        with open(tmp, "w", newline="") as f:
            w = csv.writer(f)
            if rows:
                w.writerow(rows[0].keys())
            w.writerows([tuple(r) for r in rows])
        tmp.replace(d / name)
    table("prices.csv", "SELECT id,ticker,at,old,new,raw,state,cause,accession,moved,note FROM price ORDER BY id")
    table("queue.csv", "SELECT id,key,ticker,state,tries,created,finished,note FROM job ORDER BY id")
    table("messages.csv", "SELECT id,key,at,sent,text FROM message ORDER BY id")
    table("funnel.csv", "SELECT cik,ticker,name,place,since,reason,door,year_end FROM place ORDER BY place,rank")
    table("moves.csv", "SELECT id,cik,ticker,at,was,now,reason,accession FROM move WHERE was IS NOT NULL OR now IN ('list','judge') ORDER BY id")
    table("goals.csv", "SELECT * FROM goal ORDER BY ticker,id,period_end")
    (d / "alive.json").write_text(json.dumps({"at": store.stamp, "last good": {
        r["name"]: r["last_ok"] for r in store.all("SELECT name,last_ok FROM step ORDER BY name")}}, indent=1))
    (d / "companies").mkdir(exist_ok=True)
    for c in store.companies():
        text = json.dumps(c, indent=1, ensure_ascii=False)
        p = d / "companies" / f"{c['ticker']}.json"
        if not p.exists() or p.read_text() != text:
            tmp = p.with_name(f".{p.name}.{os.getpid()}")
            tmp.write_text(text)
            tmp.replace(p)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pricetopay", description=__doc__, epilog=DISCLAIMER)
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("start", cmd_start), ("funnel", cmd_funnel), ("why", cmd_why), ("run", cmd_run), ("read", cmd_read), ("add", cmd_add), ("status", cmd_status),
                     ("history", cmd_history), ("jobs", cmd_jobs), ("health", cmd_health), ("check", cmd_check),
                     ("explain", cmd_explain), ("accept", cmd_accept), ("overrule", cmd_overrule), ("clear", cmd_clear), ("backup", cmd_backup), ("demo", cmd_demo)):
        p = sub.add_parser(name, help=(fn.__doc__ or "").split("\n")[0], description=fn.__doc__)
        p.set_defaults(fn=fn)
        if name == "run":
            p.add_argument("--all", action="store_true", help="do every step now, due or not")
        if name == "demo":
            p.add_argument("--watch", action="store_true", help="only the watch: two years with one invented company")
        if name in ("read", "start"):
            p.add_argument("--most", type=int, default=3, help="how many questions to put to a reader in one go")
        if name == "add":
            p.add_argument("files", nargs="+")
            p.add_argument("--rates", action="store_true", help="fetch the interest rates again first")
            p.add_argument("--back", action="store_true", help="take a file that stands on an older report than the watch does")
        if name in ("history", "explain", "accept", "overrule", "clear", "why"):
            p.add_argument("ticker", type=str.upper)
        if name == "accept":
            p.add_argument("--by", default="the owner")
        if name == "jobs":
            p.add_argument("--id", type=int)
            p.add_argument("--answer", help="a file with the reader's JSON answer")
            p.add_argument("--by", default="a person")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        return a.fn(None, None, a)
    if not Path(a.config).expanduser().exists():
        ap.error(f"no settings at {a.config}: copy examples/config.toml, or try `demo`, which needs none")
    try:
        cfg = config.load(a.config)
        if a.cmd in ("start", "run", "read", "add"):
            checks.can_ask(cfg)
        return a.fn(cfg, Store(cfg["data"] / "watch.db"), a)
    except (checks.Mistake, watch.Refused, Unclear, Offline, tomllib.TOMLDecodeError, json.JSONDecodeError, FileNotFoundError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
