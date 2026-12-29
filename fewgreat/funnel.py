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
OPEN = (*WAITING, "yours")
GONE_AFTER = 13                              # days a company has to be missing from the SEC's list
KINDS_ASKED = research.KINDS
FRESH = 7                                    # days after which a question that waited is made anew, with the papers of that day
LOOK_OVER = 30                               # days after which those in the funnel and on the list go through the screen without a new report
OFFLINE = 14                                 # days a question may fail to get its papers or prices before you hear of it
BIG_STEPS, BIG_DEBT = .5, 3                  # what a reader may move by itself: half the free cash flow, three years of it in debt


TROUBLE = ("the papers could not be made ready", "no reader gave an answer that can be used", "the answer could not be used")


class Aside(Exception):
    """This company can't be measured here, whatever a reader says. The message says why."""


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
        if was in OPEN:
            _close_jobs(store, cik, "it no longer passes the screen")
            return to(where, f"it was waiting to be read, and that is over: {best['reason']}")
        return to(where, best["reason"], body={"doors": say})
    if was in WAITING:
        if year and old["year_end"] and year > old["year_end"]:              # a whole new year: the reading starts over with it
            _close_jobs(store, cik, "a newer yearly report is in")
            _queue(store, cik, t, year, {"name": name})
            return to("judge", f"{word}: {best['reason']}. A new yearly report came in while it was waiting, so the reading starts again")
        store.run("UPDATE place SET rank=?, door=? WHERE cik=?", rank, door, cik)       # it stays, at its present place in the queue
        return None
    if was == "other" or was == "yours" and (year or "") <= (old["year_end"] or ""):       # a new report alone changes nothing here
        return None
    judged = body.get("judged")
    if was == "yours":
        _close_jobs(store, cik, "a newer yearly report is in")
    if judged and judged["verdict"] in ("no", "good", "no limits") and year and years_between(judged["year_end"], year) < cfg["market"]["look_again"].get(judged["verdict"], 1):
        return to("no", f"{research.VERDICTS[judged['verdict']]}: {judged['reason']}")
    _queue(store, cik, t, year, {"name": name})
    return to("judge", f"{word}: {best['reason']}")


def years_between(a, b):
    return round((D(b) - D(a)).days / 365.25)


def _listed(store, cfg, who, c, best, answers, year, body, to, accession):
    """A company on the list. The watch moves its price; the screen says whether it still belongs there."""
    old = place(store, who["cik"])
    if c is None:                       # taken off by hand
        return to("left", "you took it off the list")
    ours = str(c.get("notes", "")).startswith("funnel")
    if old and old["place"] == "price" and ours:
        return None                     # it has just come onto the list, and the job that put it there still has to end
    if old and old["place"] in OPEN:
        _close_jobs(store, who["cik"], "it is on the list already")
    result = None if old and old["place"] == "list" else "list"
    if answers and all(a.get("old") for a in answers):          # it has stopped reporting: no price can be trusted any more
        reason = f"{best['reason']}, and none has come since"
        if ours:
            c["status"] = "out"
            store.save_company(c)
            _off(store, c, reason, f"silent:{who['cik']}:{store.stamp[:10]}")
            return to("left", reason)
        store.say(f"silent:{who['cik']}:{best['reason'][-10:]}", f"{c['name']}: {reason}. Its buy price rests on old figures.\nIt stays on the list, because you put it there.")
    seen = body.get("weak", [])
    weak = best["result"] == screen.FAILED
    if year and weak and year not in seen:
        seen = (seen + [year])[-2:]
    elif year and best["result"] in (screen.PASSED, screen.NEAR):
        seen = []
    if len(seen) >= 2 and not ours:     # you put it there, so you take it off
        if c.get("model") == "free-cash-flow":
            store.say(f"weak:{who['cik']}:{year}", f"{c['name']} has failed the screen in two yearly reports running: {best['reason']}.\nIt stays on the list, because you put it there.")
    elif len(seen) >= 2:
        reason = f"in two yearly reports running it neither passes the screen nor misses it by one test: {best['reason']}"
        c["status"] = "out"
        store.save_company(c)
        _off(store, c, reason, f"left:{who['cik']}:{store.stamp[:10]}")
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
    """What is new at the SEC, for the whole market. Safe to stop anywhere: a report stays noted until its company went through.
    One company that can't be fetched or read never stops the others."""
    out, most, trouble, fresh = {"reports": 0, "looked at": 0, "moved": 0}, cfg["market"]["most"], [], set()
    if (market.mark("companies") or "") < (store.clock() - timedelta(days=7)).isoformat():
        market.companies(net)
        _gone(store, market)
    out["reports"] = market.new_days(net)
    doors = screen.doors(cfg["data"])
    if store.mark("screened") != json.dumps(doors) + (market.mark("loaded") or ""):
        screen_all(store, cfg, market, say)

    def look(cik, reports=()):
        try:
            if not market.refresh(net, cik, reports):
                return                  # the SEC's figures don't hold the report yet
            out["moved"] += bool(screen_one(store, cfg, market, doors, cik, reports[-1][0] if reports else None))
            market.seen(cik, reports)
            out["looked at"] += 1
            fresh.add(cik)
        except Exception as e:
            trouble.append(f"{type(e).__name__}: {e}")
            if reports:
                market.later(cik)
            if len(trouble) >= 5 and not out["looked at"]:
                raise                   # not one company but the SEC, or this program
    stands = {r["cik"]: r["place"] for r in store.all("SELECT cik,place FROM place")}
    for r in [r for r in market.all("SELECT cik FROM company ORDER BY size") if stands.get(r["cik"], "gone") == "gone"][:most]:
        look(r["cik"])                  # new at the SEC, back again, or left halfway the last time
    for cik, reports in list(market.waiting().items())[:most]:
        look(cik, reports)
    if (store.mark("looked over") or "") < (store.clock() - timedelta(days=LOOK_OVER)).isoformat():
        for cik in [c for c, p in stands.items() if p in (*OPEN, "list", "near", "no") and c not in fresh]:
            out["moved"] += bool(screen_one(store, cfg, market, doors, cik))       # time alone changes something: who no longer reports gets old
        store.mark("looked over", store.stamp)
    store.tried("market", True, "; ".join(trouble)[:300])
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
        begun = store.one("SELECT count(*) n FROM move WHERE was='judge' AND now IN ('challenge','no','yours') AND at>=?", (store.clock() - timedelta(hours=24)).isoformat())["n"]
        if begun >= cfg["market"]["a_day"]:
            return None
        r = store.one("SELECT job.id FROM job LEFT JOIN place ON job.key='judge:'||place.cik||':'||place.year_end WHERE kind='judge' AND "
                      "(state='waiting' AND (next_try IS NULL OR next_try<=?) OR state='running' AND lease_until<=?) ORDER BY coalesce(rank,0), job.id LIMIT 1", t, t)
    return store.take_job("research", only=r["id"]) if r else None


def prepare(store, cfg, market, net, job, src=None):
    """Everything a reader needs for a job: (the job's body with the facts filled in, the papers' words, the question). What was made
    more than a week ago is made anew: a question may have waited for months."""
    body = json.loads(job["body"])
    cik, today = body["cik"], store.clock().date().isoformat()
    y, why = market.figures(cik)
    if y is None:
        raise Unclear(why)

    def stale(stamp):
        return not stamp or stamp < (store.clock() - timedelta(days=FRESH)).isoformat()
    if stale(body.get("looked")):
        body["papers"], body["about"] = research.papers(net, cik, today)
        _, answers = screen.company(screen.doors(cfg["data"]), y, today)
        body.update(company=place(store, cik)["name"], currency=y["currency"], facts=research.facts(y, answers), key=job["key"], looked=store.stamp)
        _write(store, job, body)
    why = research.aside(body)
    if not why and body["currency"] != "USD" and rates.latest(store, body["currency"] + "USD") is None:
        rates.fetch(store, net, {body["currency"], "EUR"})
        if rates.latest(store, body["currency"] + "USD") is None:
            why = f"it reports in {body['currency']}, and the European Central Bank gives no exchange rate for that"
    if why:
        raise Aside(why)
    if job["kind"] == "price" and stale(body.get("sums", {}).get("made")):
        c = {"ticker": job["ticker"], "cik": cik, "model": "free-cash-flow", "report_currency": body["currency"], "price_currency": "USD",
             "margin": {"rule": "scale"}, "goals": [], "splits": [], "tags": {}}
        body["sums"] = research.sums(store, cfg, net, c, y, src)
        body.pop("checked", None)
        _write(store, job, body)
    papers = [p for p in body["papers"] if job["kind"] != "price" or p["paper"] != "proxy"]
    words = research.Words({p["paper"]: research.words_of(net, p) for p in papers})
    why = research.aside(body, words)
    if why:
        raise Aside(why)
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
            k: v for k, v in body["sums"].items() if k not in ("multiple", "growth", "accession", "tags", "splits", "fx", "made")}, "what_customers_stay_for": body["judge"]["answers"]["moat"]["say"],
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
    if kind == "price" and not a["unsure"] and a.get("unshown"):
        a["unsure"] = f"the reader names {', '.join(a['unshown'])} and can't show the amount in the papers"
    if kind == "price" and not a["unsure"] and a.get("unfound"):
        a["unsure"] = f"the report has no line for {', '.join(a['unfound']).replace('_', ' ')} that the code knows, and the reader couldn't show one"
    body.pop("turned_away", None)
    body.setdefault("by", {})[kind] = who
    cik, t = body["cik"], job["ticker"]
    p = place(store, cik)
    if kind == "price":
        body["checked"] = a             # an answer that passed isn't asked for again, whatever goes wrong from here on
        _write(store, job, body)
        return _priced(store, cfg, net, job, body, a, p, scale)
    with store.whole():
        if _settled(store, job, kind):
            return "settled before"
        if kind == "challenge" and a["unshown"] and not a["falls"]:
            body[kind] = a
            _write(store, job, body)
            return _yours(store, job, p, f"the second reader doesn't let the case stand and can't show why in the papers: {'; '.join(a['unshown'])[:400]}", a)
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
            store.add_job(f"{nxt}:{cik}:{year}", nxt, t, _onward(body))
            reason = body["judge"]["reason"] if kind == "challenge" else a["reason"]
            note["judged"]["reason"] = reason
            move(store, cik, t, p["name"], nxt, f"{research.VERDICTS[v]} to the {'first' if kind == 'judge' else 'second'} reader too: {reason}".replace("first reader too", "first reader"), body=note)
            return nxt
        blank = [q.replace("-", " ") for q in no if answers[q]["ok"] is None or not answers[q]["say"]]
        reason = "; ".join([f"{q.replace('-', ' ')}: {answers[q]['say']}" for q in no if q.replace("-", " ") not in blank] + ([f"not shown in the papers: {', '.join(blank)}"] if blank else []))
        note["judged"]["reason"] = reason
        move(store, cik, t, p["name"], "no", f"{research.VERDICTS[v]}. {reason}", body=note)
        unshown = f"\nIt also said, without a place in the papers: {'; '.join(a['unshown'])[:400]}" if kind == "challenge" and a["unshown"] else ""
        if kind == "challenge" and len(no) == 1 and _may_overrule(a):
            store.say(f"split:{cik}:{year}", f"{p['name']}: the two readers don't agree. The first would own it, the second says no to one question of six, {reason}{unshown}\n"
                      f"It counts as turned down until its next yearly report. `why {t}` shows both sides. If the first one convinces you, `overrule {t}` sends it on to its price.")
        return "turned down: " + v


def _onward(body):
    """What the next question takes over from this one: not its sums, and not what went wrong on the way."""
    return {k: x for k, x in body.items() if k not in ("sums", "checked", "turned_away", "offline", *TROUBLE)}


def _may_overrule(second):
    """Nobody goes past an open question about honesty, shown in the papers or only claimed."""
    return all(f["question"] != "honest" for f in second["falls"]) and not any(x.startswith("honest") for x in second.get("unshown", []))


def overrule(store, ticker):
    """You have read both sides and take the first reader's: the company goes on to its price. Returns what happened, in words."""
    p = store.one("SELECT * FROM place WHERE ticker=?", ticker)
    j = p and store.one("SELECT * FROM job WHERE key=? AND state='done'", f"challenge:{p['cik']}:{p['year_end']}")
    judged = body_of(p).get("judged") or {}
    if not j or p["place"] != "no" or judged.get("year_end") != p["year_end"] or not json.loads(j["body"]).get("judge"):
        return f"{ticker} hasn't been turned down by a second reader this year, so there is nothing to overrule"
    body, result = json.loads(j["body"]), json.loads(j["result"] or "{}")
    if not result.get("falls") or not any(a.get("fell") for a in judged["answers"].values()):
        return f"{ticker} was turned down by the first reader, so there is nothing to overrule"
    if not _may_overrule(result):
        return f"{ticker} fell over an open question about honesty. This program doesn't go past that: write its file by hand if you want to follow it (docs/FORMAT.md)"
    body.update(challenge={k: result[k] for k in ("falls", "reason", "against")}, by={**body.get("by", {}), "challenge": f"{result['by']}, overruled by you"})
    with store.whole():
        store.add_job(f"price:{p['cik']}:{p['year_end']}", "price", ticker, _onward(body))
        move(store, p["cik"], ticker, p["name"], "price", f"you overruled the second reader, who said: {'; '.join(f['say'] for f in result['falls'])}")
    return f"{p['name']} waits for its price"


def _settled(store, job, kind):
    """Has the company moved on while somebody was reading? Then its answer comes too late, and the job is over."""
    j, p = store.one("SELECT state FROM job WHERE id=?", job["id"]), place(store, json.loads(job["body"])["cik"])
    if j["state"] != "done" and p["place"] in (kind, "yours"):
        return False
    if j["state"] != "done":
        store.leave_job(job["id"], "done", {}, "settled before: the company had moved on")
    return True


def _not_ours(there, body):
    return bool(there) and there["status"] != "out" and there.get("notes") != f"funnel {body['key']}"


def _priced(store, cfg, net, job, body, a, p, scale):
    if _settled(store, job, "price"):
        return "settled before"
    if _not_ours(store.company(job["ticker"]), body):
        store.leave_job(job["id"], "done", {}, "you put a file of your own on the list")
        return "settled before"
    if a["unsure"]:
        return _yours(store, job, p, f"the reader doesn't trust the figures for a price: {a['unsure']}", a)
    fcf, moved, debt = body["sums"]["free_cash_flow"], sum(x["millions"] for x in a["steps"]), sum(x["millions"] for x in a["debt"])
    if fcf <= 0 and (moved or debt):
        return _yours(store, job, p, f"the last twelve months brought no free cash flow ({fcf:,.0f} million), so all of a normal year would come from the reader's steps", a)
    if fcf > 0 and (abs(moved) > BIG_STEPS * fcf or abs(debt) > BIG_DEBT * fcf):
        what = f"steps that move free cash flow by {moved / fcf:+.0%}" if abs(moved) > BIG_STEPS * fcf else f"debt or money of {debt:,.0f} million that the code didn't see"
        return _yours(store, job, p, f"the reader found {what}. That is too much to take without a second look", a)
    try:
        c = research.company_file(store, cfg, p, body, a, scale)
        watch.add_company(store, cfg, net, c, scale, unless=lambda there: _not_ours(there, body))
    except watch.Taken:
        store.leave_job(job["id"], "done", {}, "you put a file of your own on the list")
        return "settled before"
    except (Unclear, watch.Refused, ZeroDivisionError) as e:
        return _yours(store, job, p, f"the sum doesn't work out: {e}", a)
    return _arrived(store, job, body, scale, {"by": body["by"]["price"], **a, "asked": body.get("asked")})


def _arrived(store, job, body, scale, result):
    """The company is in the watch. The rest is one change: its first answers, its status, its place and the message."""
    cik, t = body["cik"], job["ticker"]
    with store.whole():
        p, c = place(store, cik), store.company(t)
        if _settled(store, job, "price"):       # the screen threw it out while the sum was made
            c["status"] = "out"
            store.save_company(c)
            _off(store, c, "it had left the funnel before its price was ready", f"late:{cik}:{store.stamp[:10]}")
            return "settled before"
        _answered(store, c, body)
        if scale and c["status"] == "becoming" and goals.points(store, c) >= scale["move_up"]["points"]:
            c["status"] = "great"               # it has already proven what the scale asks for
            store.save_company(c)
        last = store.buy(t)
        price = watch.money(last["new"]) if last and last["new"] is not None else None
        why = json.loads(last["body"]).get("no") if last and last["body"] else ""
        words = f"buy price {price}" if price else f"no buy price: {why or 'the sums give none above zero'}"
        if not c.get("market_multiple"):
            words += ", from the first way alone: there are no five years of share prices to compare with"
        store.leave_job(job["id"], "done", result)
        move(store, cik, t, p["name"], "list", f"{research.VERDICTS[c['status']]}, {words}. {c['why']}")
        store.say(f"new:{cik}:{store.stamp[:10]}", f"{p['name']} is new on the list, as {research.VERDICTS[c['status']]}: {words}.\n\n{c['why']}\n"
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
        store.say(f"yours:{job['key']}:{store.stamp[:10]}", f"{p['name']} can't go on by itself: {reason}. `why {p['ticker']}` shows what is there.")
    return "left to you"


def work(store, cfg, market, net, scale=None, most=3, ask=None, src=None):
    """Take jobs until there is none, the day's share is done or nobody answers. Whatever goes wrong, a job stays in the queue."""
    done, secret = [], reader.secrets(cfg)
    while len(done) < most:
        job = next_job(store, cfg)
        if job is None:
            break
        job = _renamed(store, market, job)
        t, kind, was = job["ticker"], job["kind"], json.loads(job["body"])
        wait = min(24 * 60, 30 * 2 ** min(job["tries"], 6))
        p = place(store, was["cik"])

        def failed(what, e):
            """Something went wrong that says so by itself. After six times of the same kind it is yours."""
            reader._log(cfg, t, f"{what}, {type(e).__name__}: {e}")
            now = json.loads(store.one("SELECT body FROM job WHERE id=?", job["id"])["body"])
            n = now.get(what, 0) + 1
            if n >= reader.GIVE_UP:
                done.append((t, _yours(store, job, p, f"{what} {n} times, the last time with {type(e).__name__}: {str(e)[:200]}")))
                return
            with store.whole():
                _write(store, job, {**now, what: n})
                store.give_back(job["id"], f"{what} ({type(e).__name__})", wait)
            done.append((t, f"later: {what}"))

        def offline(e):
            """Nobody's fault, and it passes: it doesn't count. But when it lasts, you hear of it."""
            now, today = json.loads(store.one("SELECT body FROM job WHERE id=?", job["id"])["body"]), store.clock().date().isoformat()
            since = now.setdefault("offline", today)
            with store.whole():
                _write(store, job, now)
                store.give_back(job["id"], "offline", wait)
                store.tried("research", False, f"Offline: {e}")
                if (D(today) - D(since)).days >= OFFLINE:
                    store.say(f"offline:{job['key']}:{since}", f"{p['name']} waits since {since}, because something it needs can't be fetched: {str(e)[:300]}. "
                              f"It goes on trying. `why {t}` shows what is there.")
            reader._log(cfg, t, f"Offline: {e}")
            done.append((t, "later: offline"))
        try:
            made = _made(store, job, scale)
            if made:
                done.append((t, made))
                continue
            body, words, question = prepare(store, cfg, market, net, job, src)
            if body.pop("offline", None) and not body.get("checked"):
                _write(store, job, body)            # it got through again
            who = raw = None
            if not body.get("checked"):
                readers = [r for r in cfg["readers"] if kind in r.get("for", KINDS_ASKED)]
                if kind == "challenge" and len(readers) > 1:    # nobody checks its own case, if there is somebody else: then it waits for them
                    readers = [r for r in readers if r["name"] != body["by"]["judge"]]
                who, raw = ask(readers, question) if ask else reader.ask(readers, question, log=lambda line, t=t: reader._log(cfg, t, line), secret=secret)
        except reader.NoUse as e:           # they are there, and can't do this one: the next question may go better
            failed(TROUBLE[1], e)
            continue
        except reader.NoReader as e:
            store.give_back(job["id"], "no reader answered", min(wait, 180))
            store.tried("reader", False, "no reader answered")
            reader._log(cfg, t, str(e))
            break
        except Aside as e:
            with store.whole():
                store.leave_job(job["id"], "done", {}, "free cash flow doesn't measure it")
                move(store, p["cik"], t, p["name"], "other", f"it passes the screen, but {e}")
            done.append((t, "another kind of business"))
            continue
        except Unclear as e:
            done.append((t, _yours(store, job, p, str(e))))
            continue
        except Offline as e:
            offline(e)
            continue
        except Exception as e:
            failed(TROUBLE[0], e)
            store.tried("research", False, f"{type(e).__name__}: {e}")
            continue
        try:
            if raw is None:
                done.append((t, _priced(store, cfg, net, job, body, body["checked"], p, scale)))
            else:
                body.setdefault("asked", {})[kind] = len(question)
                done.append((t, take(store, cfg, net, job, body, words, raw, who, scale)))
                store.tried("reader", True)
            store.tried("research", True)
        except Offline as e:
            offline(e)
        except Exception as e:
            failed(TROUBLE[2], e)
    return done


def _renamed(store, market, job):
    """A company may change its ticker while it waits. Prices and the list go by the new one."""
    cik = json.loads(job["body"])["cik"]
    now = market.one("SELECT ticker,name FROM company WHERE cik=?", cik)
    if now is None or now["ticker"] == job["ticker"]:
        return job
    with store.whole():
        if not store.company(now["ticker"]) and not store.company(job["ticker"]):
            store.rename(job["ticker"], now["ticker"])            # its reports are kept under the ticker
        store.run("UPDATE job SET ticker=? WHERE id=?", now["ticker"], job["id"])
        store.run("UPDATE place SET ticker=?, name=? WHERE cik=?", now["ticker"], now["name"], cik)
    return store.one("SELECT * FROM job WHERE id=?", job["id"])


def _made(store, job, scale):
    """Stopped between the list and the end of the job: only the end is left to do."""
    c, body = store.company(job["ticker"]), json.loads(job["body"])
    if job["kind"] != "price" or not c or c.get("notes") != f"funnel {body.get('key')}" or c["status"] == "out" or place(store, body["cik"])["place"] not in ("price", "yours"):
        return None
    return _arrived(store, job, body, scale, {})


def added(store, c):
    """You put a file of your own on the list: what the funnel had begun with this company is over."""
    p = place(store, c["cik"])
    if p and p["place"] != "list":
        with store.whole():
            _close_jobs(store, c["cik"], "you put a file of your own on the list")
            move(store, c["cik"], c["ticker"], c["name"], "list", "you put it on the list with a file of your own")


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
