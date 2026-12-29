"""The funnel itself: where every company stands, why, and what moves it on. Step 7, the loop, lives here too.

A company is always at exactly one place, with the reason in words. It changes place and gets its next job in one change of
watch.db, so stopped at any moment nothing is lost and nothing is asked twice. New reports send companies through the screen
again, all of them and not only the ones on the list: who passes now goes to the readers, who no longer does goes back.
"""
import json
from datetime import date, timedelta

from . import goals, models, rates, reader, research, screen, watch
from .figures import Unclear
from .net import Offline
from .store import clean

D = date.fromisoformat

PLACES = {              # in the order of the funnel, with the words for the overview
    "unknown": "can't be checked", "failed": "failed the screen", "near": "missed the screen by one test",
    "other": "passed, but free cash flow doesn't measure this kind of business", "judge": "waits for its first reading",
    "challenge": "waits for the second reader", "price": "waits for its price", "yours": "left to you", "no": "read and turned down",
    "list": "on the list", "left": "left the list", "gone": "no longer at the SEC"}
WAITING = ("judge", "challenge", "price")
GONE_AFTER = 13                              # days a company has to be missing from the SEC's list


# -- places --------------------------------------------------------------------------------------------------------------

def place(store, cik):
    return store.one("SELECT * FROM place WHERE cik=?", cik)


def body_of(p):
    return json.loads(p["body"]) if p and p["body"] else {}


def move(store, cik, ticker, name, to, reason, *, door=None, year_end=None, rank=None, body=None, accession=None):
    """Put a company somewhere, with the reason. A change of place is written down for good; a new reason alone isn't."""
    old = place(store, cik)
    reason = clean(reason)[:900]
    if old is None or old["place"] != to:
        store.run("INSERT INTO move(cik,ticker,at,was,now,reason,accession) VALUES(?,?,?,?,?,?,?)", cik, ticker, store.stamp,
                  old["place"] if old else None, to, reason, accession)
    keep = {**body_of(old), **(body or {})}
    store.run("INSERT INTO place(cik,ticker,name,place,since,reason,door,year_end,rank,body) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(cik) DO UPDATE SET "
              "ticker=excluded.ticker, name=excluded.name, since=CASE WHEN place!=excluded.place THEN excluded.since ELSE since END, "
              "place=excluded.place, reason=excluded.reason, door=coalesce(excluded.door,door), year_end=coalesce(excluded.year_end,year_end), "
              "rank=coalesce(excluded.rank,rank), body=excluded.body",
              cik, ticker, name, to, store.stamp, reason, door, year_end, rank, json.dumps(keep, ensure_ascii=False) if keep else None)


def _close_jobs(store, cik, note):
    store.run(f"UPDATE job SET state='done', finished=?, lease_until=NULL, worker=NULL, note=? WHERE state!='done' AND kind IN {research.KINDS} AND key LIKE ?",
              store.stamp, note[:300], f"%:{cik}:%")


def _queue(store, cik, ticker, year_end, body=None):
    key = f"judge:{cik}:{year_end}"
    store.add_job(key, "judge", ticker, {"cik": cik, "company": (body or {}).get("name"), "year_end": year_end, **(body or {})})


# -- steps 1 and 2: the market through the screen ---------------------------------------------------------------------------

def screen_one(store, cfg, market, doors, cik, accession=None):
    """One company's figures through the screen, and to where the answer sends it. Returns the place it was sent to, or None if it stayed."""
    who = market.one("SELECT * FROM company WHERE cik=?", cik)
    if who is None:
        return None
    y, why = market.figures(cik)
    today = store.clock().date().isoformat()
    if y is None:
        best, answers = {"result": screen.UNKNOWN, "reason": why, "door": None, "ends": [], "held": 0, "tests": []}, []
    else:
        best, answers = screen.company(doors, y, today)
    with store.whole():
        return _send(store, cfg, who, best, answers, accession, doors)


def _on_list(store, cik):
    r = store.one("SELECT body FROM company WHERE status!='out' AND json_extract(body,'$.cik')=?", cik)
    return json.loads(r["body"]) if r else None


def _send(store, cfg, who, best, answers, accession, doors):
    cik, t, name = who["cik"], who["ticker"], who["name"]
    old = place(store, cik)
    was, body = (old["place"] if old else None), body_of(old)
    listed = _on_list(store, cik)
    ends, door = best["ends"], best["door"]
    year = ends[-1] if ends else None
    passed = best["result"] == screen.PASSED
    say = {a["door"]: a["reason"] for a in answers}
    where = {screen.UNKNOWN: "unknown", screen.FAILED: "failed", screen.NEAR: "near"}.get(best["result"])
    rank = (who["size"] or 0) - 100_000 * sum(a["held"] for a in answers)
    word = next((d["say"] for d in doors if d["id"] == door), "")

    def to(p, reason, **kw):
        move(store, cik, t, name, p, reason, door=door if passed else None, year_end=year, rank=rank, accession=accession, **kw)
        return p if p != was else None
    if listed or was == "list":
        return _listed(store, cfg, who, listed, best, answers, year, body, to, accession)
    if was == "left" and (year or "") <= (old["year_end"] or ""):       # it left for a reason, and that stands until the next yearly report
        return None
    if not passed:
        if was in WAITING:
            _close_jobs(store, cik, "it no longer passes the screen")
            return to(where, f"it was waiting for the readers, and its new report changes that: {best['reason']}")
        return to(where, best["reason"], body={"doors": say})
    if was in WAITING:
        if year and old["year_end"] and year > old["year_end"]:              # a whole new year: the reading starts over with it
            _close_jobs(store, cik, "a newer yearly report is in")
            _queue(store, cik, t, year, {"name": name})
            return to("judge", f"{word}: {best['reason']}. A new yearly report came in while it was waiting, so the reading starts again")
        return None
    if was == "other" or was == "yours" and (year or "") <= (old["year_end"] or ""):       # a new report alone changes nothing here
        return None
    judged = body.get("judged")
    if judged and year and years_between(judged["year_end"], year) < cfg["market"]["look_again"].get(judged["verdict"], 1):
        return to("no", f"{research.VERDICTS[judged['verdict']]}: {judged['reason']}")
    _queue(store, cik, t, year, {"name": name})
    return to("judge", f"{word}: {best['reason']}")


def years_between(a, b):
    return round((D(b) - D(a)).days / 365.25)


def _listed(store, cfg, who, c, best, answers, year, body, to, accession):
    """A company on the list. The watch moves its price; the screen says whether it still belongs there."""
    if c is None:                       # taken off by hand
        return to("left", "you took it off the list")
    result = None if place(store, who["cik"]) else "list"
    seen = body.get("weak", [])
    weak = best["result"] == screen.FAILED
    if year and weak and year not in seen:
        seen = (seen + [year])[-2:]
    elif year and best["result"] in (screen.PASSED, screen.NEAR):
        seen = []
    if len(seen) >= 2:
        reason = f"in two yearly reports running it neither passes the screen nor misses it by one test: {best['reason']}"
        c["status"] = "out"
        store.save_company(c)
        _off(store, c, reason, f"left:{who['cik']}:{year}")
        return to("left", reason, body={"weak": seen})
    proven = next((a for a in answers if a["door"] == "proven"), None)
    if proven and proven["result"] in (screen.FAILED, screen.NEAR) and c.get("base_points") == research.PROVEN_POINTS and str(c.get("notes", "")).startswith("funnel"):
        c["base_points"] = 0            # ten years of proof no longer hold: the confidence, and with it the margin, follow
        store.save_company(c)
        scale = json.loads(store.mark("scale") or "null")
        if scale:
            goals.settle(store, cfg, c["ticker"], scale, f"proof:{who['cik']}:{year}")
    to("list", f"{best['reason']}" if best["door"] else best["reason"], body={"weak": seen})
    return result


def _off(store, c, reason, key):
    store.run("UPDATE job SET state='done', finished=?, note='it left the list' WHERE ticker=? AND kind='read' AND state!='done'", store.stamp, c["ticker"])
    last = store.buy(c["ticker"])
    if last and last["new"] is not None:
        store.add_price(c["ticker"], None, None, "confirmed", "screen", note=reason)
    store.say(key, f"{c['name']} leaves the list: {reason}.")


def screen_all(store, cfg, market, say=lambda *a: None):
    """Every company through the screen, after the first load or when the doors have changed."""
    doors = screen.doors(cfg["data"])
    mark = json.dumps(doors) + (market.mark("loaded") or "")
    if store.mark("screening") != mark:
        with store.whole():
            store.mark("screening", mark)
            store.run("UPDATE place SET rank=NULL")
    done = {r["cik"] for r in store.all("SELECT cik FROM place WHERE rank IS NOT NULL")}
    todo = [r["cik"] for r in market.all("SELECT cik FROM company ORDER BY size") if r["cik"] not in done]
    for n in range(0, len(todo), 100):          # a hundred at a time are one change
        with store.whole():
            for cik in todo[n:n + 100]:
                screen_one(store, cfg, market, doors, cik)
        if n and n % 2000 == 0:
            say(f"{n} companies through the screen")
    store.mark("screened", mark)
    return len(todo)


# -- step 7: the loop ------------------------------------------------------------------------------------------------------------

def look_at_market(store, cfg, market, net, say=lambda *a: None):
    """What is new at the SEC, for the whole market. Safe to stop anywhere: a report stays noted until its company went through."""
    out = {"reports": 0, "looked at": 0, "moved": 0}
    if (market.mark("companies") or "") < (store.clock() - timedelta(days=7)).isoformat():
        market.companies(net)
        _gone(store, market)
        new = market.all("SELECT cik FROM company WHERE cik NOT IN (SELECT cik FROM figures)")
        for r in new[:cfg["market"]["most"]]:
            market.refresh(net, r["cik"])
            screen_one(store, cfg, market, screen.doors(cfg["data"]), r["cik"])
    out["reports"] = market.new_days(net)
    doors = screen.doors(cfg["data"])
    if store.mark("screened") != json.dumps(doors) + (market.mark("loaded") or ""):
        screen_all(store, cfg, market, say)
    for cik, reports in list(market.waiting().items())[:cfg["market"]["most"]]:
        if not market.refresh(net, cik, reports):
            continue                    # the SEC's figures don't hold the report yet
        if screen_one(store, cfg, market, doors, cik, reports[-1][0]):
            out["moved"] += 1
        market.seen(cik, reports)
        out["looked at"] += 1
    store.tried("market", True)
    return out


def _gone(store, market):
    """Who is missing from the SEC's list: taken over, bankrupt or off the exchange. After two weeks it counts."""
    there, today = {r["cik"] for r in market.all("SELECT cik FROM company")}, store.clock().date()
    for p in store.all("SELECT * FROM place WHERE place!='gone'"):
        key = f"missing:{p['cik']}"
        since = store.mark(key)
        if p["cik"] in there:
            if since:
                store.mark(key, "")
            continue
        if not since:
            store.mark(key, today.isoformat())
        elif (today - D(since)).days >= GONE_AFTER:
            with store.whole():
                reason = f"it has been missing from the SEC's list of companies since {since}: taken over, or off the exchange"
                _close_jobs(store, p["cik"], reason)
                for c in store.companies():
                    if c["cik"] == p["cik"] and c["status"] != "out":
                        c["status"] = "out"
                        store.save_company(c)
                        _off(store, c, reason, f"gone:{p['cik']}:{since}")
                move(store, p["cik"], p["ticker"], p["name"], "gone", reason)


# -- steps 3 to 5: the readers' work --------------------------------------------------------------------------------------------------

def next_job(store, cfg):
    """What to read next. What has begun is finished first; of those waiting for a first reading, the one with the most tests held."""
    t = store.stamp
    r = store.one("SELECT id FROM job WHERE kind IN ('challenge','price') AND (state='waiting' AND (next_try IS NULL OR next_try<=?) OR state='running' AND lease_until<=?) "
                  "ORDER BY kind DESC, created, id LIMIT 1", t, t)
    if r is None:
        begun = store.one("SELECT count(*) n FROM move WHERE was='judge' AND at>=?", (store.clock() - timedelta(hours=24)).isoformat())["n"]
        if begun >= cfg["market"]["a_day"]:
            return None
        r = store.one("SELECT job.id FROM job LEFT JOIN place ON job.key='judge:'||place.cik||':'||place.year_end WHERE kind='judge' AND "
                      "(state='waiting' AND (next_try IS NULL OR next_try<=?) OR state='running' AND lease_until<=?) ORDER BY coalesce(rank,0), job.id LIMIT 1", t, t)
    return store.take_job("research", only=r["id"]) if r else None


def prepare(store, cfg, market, net, job, src=None):
    """Everything a reader needs for a job: (the job's body with the facts filled in, the papers' words, the question)."""
    body = json.loads(job["body"])
    cik, today = body["cik"], store.clock().date().isoformat()
    y, why = market.figures(cik)
    if y is None:
        raise Unclear(why)
    if job["kind"] == "judge" and not body.get("papers"):
        body["papers"], body["about"] = research.papers(net, cik, today)
        _, answers = screen.company(screen.doors(cfg["data"]), y, today)
        body.update(company=place(store, cik)["name"], currency=y["currency"], facts=research.facts(y, answers), key=job["key"])
        _write(store, job, body)
    if job["kind"] == "price" and not body.get("sums"):
        if body["currency"] != "USD" and rates.latest(store, body["currency"] + "USD") is None:
            rates.fetch(store, net, {body["currency"], "EUR"})
        c = {"ticker": job["ticker"], "cik": cik, "model": "free-cash-flow", "report_currency": body["currency"], "price_currency": "USD",
             "margin": {"rule": "scale"}, "goals": [], "splits": [], "tags": {}}
        body["sums"] = research.sums(store, cfg, net, c, y, src)
        _write(store, job, body)
    if job["kind"] == "judge" and research.other_kind(body["about"]["sic"]):
        return body, None, None
    papers = [p for p in body["papers"] if job["kind"] != "price" or p["paper"] != "proxy"]
    words = research.Words({p["paper"]: research.words_of(net, p) for p in papers})
    return body, words, prompt_of(job["kind"], body, words, cfg["market"]["reader_text"])


def _write(store, job, body):
    store.run("UPDATE job SET body=? WHERE id=? AND state!='done'", json.dumps(body, ensure_ascii=False), job["id"])


SHARE = {"judge": {"annual": .62, "quarter": .13, "proxy": .25}, "challenge": {"annual": .62, "quarter": .20, "proxy": .18}, "price": {"annual": .55, "quarter": .45}}


def prompt_of(kind, body, words, room):
    """The whole question as text. Any AI, or a person, can answer it without this program."""
    head = {"company": body["company"], "kind_of_business": body["about"]["kind"], "told_the_sec_in_the_last_year": body["about"]["told_the_sec"],
            "papers": [{k: p[k] for k in ("paper", "form", "period_end", "url")} for p in body["papers"]]}
    if kind == "judge":
        rules, given = research.JUDGE, {**head, **body["facts"]}
    elif kind == "challenge":
        asks = research.JUDGE[research.JUDGE.index("moat        "):research.JUDGE.index("goals: one or two")]
        rules, given = research.CHALLENGE + asks, {**head, **body["facts"], "first_reader": {k: body["judge"][k] for k in ("what", "reason", "answers")}}
    else:
        g1, g2 = body["sums"]["growth"]
        rules = research.PRICE.replace("{end}", body["sums"]["period_end"]).replace("{g1:.0%}", f"{g1:.0%}").replace("{g2:.0%}", f"{g2:.0%}")
        given = {**head, "in_millions_by_year": body["facts"]["in_millions_by_year"], "last_twelve_months_in_millions": {
            k: v for k, v in body["sums"].items() if k not in ("multiple", "growth", "accession", "tags")}, "what_customers_stay_for": body["judge"]["answers"]["moat"]["say"],
            "how_it_goes_on": body["judge"]["answers"]["goes-on"], "limits": body["judge"]["answers"]["limits"], "second_reader": body["challenge"]["against"]}
    if body.get("turned_away"):
        given["turned_away"] = body["turned_away"]
    look = research.FOR_PRICE if kind == "price" else research.LOOK
    text = "".join(f"\n\nTHE {'YEARLY REPORT' if p == 'annual' else 'NEWEST QUARTER' if p == 'quarter' else 'INVITATION TO THE YEARLY MEETING'} (parts of it)\n<<<\n"
                   + research.parts(w, int(room * SHARE[kind][p]), look[p], 24000 if p == "annual" and kind != "price" else 0) + "\n>>>" for p, w in words.by_paper.items())
    return rules + "\n\nWHAT THE CODE HAS\n" + json.dumps(given, indent=1, ensure_ascii=False) + text + "\n\nThe JSON object, nothing else:"


def take(store, cfg, net, job, body, words, raw, who, scale):
    """Check an answer and move the company on. Returns a word for the log. Faults send the question back, twice at most."""
    kind = job["kind"]
    if kind == "judge":
        a, faults = research.check_judge(raw, words)
    elif kind == "challenge":
        a, faults = research.check_challenge(raw, words)
    else:
        a, faults = research.check_price(raw, words, body)
    bad = body.get("turned_away", [])
    if faults and len(bad) < 2:
        body["turned_away"] = bad + ["; ".join(faults)[:900]]
        with store.whole():
            _write(store, job, body)
            store.give_back(job["id"], "the answer was turned away: " + "; ".join(faults)[:300], 0)
        return "asked again"
    if kind == "price" and "worst" not in a:
        raise ValueError("no worst case that can be used")
    body.pop("turned_away", None)
    body.setdefault("by", {})[kind] = who
    cik, t = body["cik"], job["ticker"]
    p = place(store, cik)
    if kind == "price":
        return _priced(store, cfg, net, job, body, a, p, scale)
    with store.whole():
        if store.one("SELECT state FROM job WHERE id=?", job["id"])["state"] == "done" or p["place"] != kind:
            return "settled before"
        proven = p["door"] == "proven"
        answers = {**(a if kind == "judge" else body["judge"])["answers"]}
        if kind == "challenge":
            for f in a["falls"]:
                answers[f["question"]] = {**answers[f["question"]], "ok": False, "say": f["say"], "quote": f["quote"], "fell": True}
        v, no = research.verdict(answers, proven)
        body[kind] = a
        store.leave_job(job["id"], "done", {"by": who, **a, "faults": faults, "verdict": v, "asked": body.get("asked")})
        year = body["year_end"]
        note = {"judged": {"verdict": v, "year_end": year, "reason": "", "by": body["by"], "answers": answers, "what": body["judge"]["what"] if kind != "judge" else a["what"],
                           "against": a["against"]}}
        if v in ("great", "becoming"):
            nxt = "challenge" if kind == "judge" else "price"
            store.add_job(f"{nxt}:{cik}:{year}", nxt, t, {k: x for k, x in body.items() if k != "sums"})
            reason = body["judge"]["reason"] if kind == "challenge" else a["reason"]
            note["judged"]["reason"] = reason
            move(store, cik, t, p["name"], nxt, f"{research.VERDICTS[v]} to the {'first' if kind == 'judge' else 'second'} reader too: {reason}".replace("first reader too", "first reader"), body=note)
            return nxt
        blank = [q.replace("-", " ") for q in no if answers[q]["ok"] is None or not answers[q]["say"]]
        reason = "; ".join([f"{q.replace('-', ' ')}: {answers[q]['say']}" for q in no if q.replace("-", " ") not in blank] + ([f"not shown in the papers: {', '.join(blank)}"] if blank else []))
        note["judged"]["reason"] = reason
        move(store, cik, t, p["name"], "no", f"{research.VERDICTS[v]}. {reason}", body=note)
        return "turned down: " + v


def _priced(store, cfg, net, job, body, a, p, scale):
    if a["unsure"]:
        return _yours(store, job, p, f"the reader doesn't trust the figures for a price: {a['unsure']}", a)
    try:
        c = research.company_file(store, cfg, p, body, a, scale)
        watch.add_company(store, cfg, net, c, scale)
    except (Unclear, watch.Refused, ZeroDivisionError) as e:
        return _yours(store, job, p, f"the sum doesn't work out: {e}", a)
    return _arrived(store, job, body, scale, {"by": body["by"]["price"], **a, "asked": body.get("asked")})


def _arrived(store, job, body, scale, result):
    """The company is in the watch. The rest is one change: its first answers, its status, its place and the message."""
    cik, t = body["cik"], job["ticker"]
    with store.whole():
        p, c = place(store, cik), store.company(t)
        _answered(store, c, body)
        if scale and c["status"] == "becoming" and goals.points(store, c) >= scale["move_up"]["points"]:
            c["status"] = "great"               # it has already proven what the scale asks for
            store.save_company(c)
        last = store.buy(t)
        price = watch.money(last["new"]) if last and last["new"] is not None else None
        why = json.loads(last["body"]).get("no") if last and last["body"] else ""
        words = f"buy price {price}" if price else f"no buy price: {why or 'the sums give none above zero'}"
        store.leave_job(job["id"], "done", result)
        move(store, cik, t, p["name"], "list", f"{research.VERDICTS[c['status']]}, {words}. {c['why']}")
        store.say(f"new:{cik}:{body['year_end']}", f"{p['name']} is new on the list, as {research.VERDICTS[c['status']]}: {words}.\n\n{c['why']}\n"
                  f"Against it: {body['challenge']['against'] or body['judge']['against']}\nAll of it: `why {t}`")
    return "on the list"


def _answered(store, c, body):
    """What the first reader showed counts as the first answer to the questions the watch will ask with every report from now on."""
    f = c["review"]["filing"]
    quote = {**{q: body["judge"]["answers"][q]["quote"] for q in ("honest", "limits")}, **{f"own-{i + 1}": g["quote"] for i, g in enumerate(body["judge"]["goals"])}}
    for g in goals.goals_of(store, c):
        if g["kind"] == "read" and g["id"] in quote:
            store.run("INSERT OR REPLACE INTO goal VALUES(?,?,?,?,?,?,?)", c["ticker"], g["id"], f["accession"], f["period_end"], None, 1,
                      f"“{quote[g['id']][:200]}”" if quote[g["id"]] else "nothing found when it came in")
    goals.update(store, c, None)


def _yours(store, job, p, reason, result=None):
    with store.whole():
        store.leave_job(job["id"], "owner", result or {}, reason)
        move(store, p["cik"], p["ticker"], p["name"], "yours", reason)
        store.say(f"yours:{job['key']}", f"{p['name']} can't go on by itself: {reason}. `why {p['ticker']}` shows what is there.")
    return "left to you"


def work(store, cfg, market, net, scale=None, most=3, ask=None, src=None):
    """Take jobs until there is none, the day's share is done or nobody answers. Whatever goes wrong, a job stays in the queue."""
    done = []
    while len(done) < most:
        job = next_job(store, cfg)
        if job is None:
            break
        t = job["ticker"]
        wait = min(24 * 60, 30 * 2 ** min(job["tries"], 6))
        p = place(store, json.loads(job["body"])["cik"])
        try:
            made = _made(store, job, scale)
            if made:
                done.append((t, made))
                continue
            body, words, question = prepare(store, cfg, market, net, job, src)
            if question is None:
                kind = research.other_kind(body["about"]["sic"])
                with store.whole():
                    store.leave_job(job["id"], "done", {}, "another kind of business")
                    move(store, p["cik"], t, p["name"], "other", f"it passes the screen, but it is {kind}, and free cash flow doesn't measure one. "
                         "To follow it, write its file by hand: docs/FORMAT.md, models insurer and broker")
                done.append((t, "another kind of business"))
                continue
            readers = [r for r in cfg["readers"] if job["kind"] in r.get("for", research.KINDS)]
            if job["kind"] == "challenge":            # somebody else, if there is somebody else
                readers = sorted(readers, key=lambda r: r["name"] == body["by"]["judge"])
            who, raw = ask(readers, question) if ask else reader.ask(readers, question, log=lambda line, t=t: reader._log(cfg, t, line))
        except reader.NoReader as e:
            store.give_back(job["id"], "no reader answered", min(wait, 180))
            store.tried("reader", False, "no reader answered")
            reader._log(cfg, t, str(e))
            break
        except Unclear as e:
            done.append((t, _yours(store, job, p, str(e))))
            continue
        except Exception as e:
            store.give_back(job["id"], type(e).__name__, wait)
            store.tried("research", False, f"{type(e).__name__}: {e}")
            reader._log(cfg, t, f"{type(e).__name__}: {e}")
            done.append((t, f"later: {type(e).__name__}"))
            continue
        try:
            body.setdefault("asked", {})[job["kind"]] = len(question)
            done.append((t, take(store, cfg, net, job, body, words, raw, who, scale)))
            store.tried("reader", True)
            store.tried("research", True)
        except Exception as e:
            reader._log(cfg, t, f"answer not usable, {type(e).__name__}: {e}")
            if job["tries"] >= reader.GIVE_UP:
                done.append((t, _yours(store, job, p, f"the reader has answered {job['tries']} times and none of it can be used")))
            else:
                store.give_back(job["id"], f"the answer could not be used ({type(e).__name__})", wait)
                done.append((t, "not usable"))
    return done


def _made(store, job, scale):
    """Stopped between the list and the end of the job: only the end is left to do."""
    c, body = store.company(job["ticker"]), json.loads(job["body"])
    if job["kind"] != "price" or not c or c.get("notes") != f"funnel {body.get('key')}" or c["status"] == "out" or place(store, body["cik"])["place"] != "price":
        return None
    return _arrived(store, job, body, scale, {})


# -- what to show --------------------------------------------------------------------------------------------------------------------------

def counts(store):
    have = {r["place"]: r["n"] for r in store.all("SELECT place,count(*) n FROM place GROUP BY place")}
    return {p: have.get(p, 0) for p in PLACES}


def start(store, cfg, market, net, say=print):
    """Steps 1 and 2 from nothing. Stopped halfway, the same call goes on where it was."""
    if not market.mark("companies"):
        market.companies(net)
    n = market.one("SELECT count(*) n FROM company")["n"]
    if not market.mark("loaded"):
        say(f"Step 1. {n} companies at the SEC")
        market.load(net, say)
    if store.mark("screened") in (None, "") or store.mark("screened") != json.dumps(screen.doors(cfg["data"])) + (market.mark("loaded") or ""):
        say("Step 2. All of them through the screen")
        screen_all(store, cfg, market, say)
    return n
