"""Everything the watch knows, in one SQLite file. Every step is written whole or not at all."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS company(
  ticker TEXT PRIMARY KEY, body TEXT NOT NULL, status TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS filing(
  accession TEXT PRIMARY KEY, ticker TEXT NOT NULL, form TEXT, period_end TEXT, filed TEXT, accepted TEXT,
  body TEXT NOT NULL, state TEXT NOT NULL, note TEXT, seen TEXT NOT NULL, facts BLOB, about TEXT);
CREATE INDEX IF NOT EXISTS filing_ticker ON filing(ticker, accepted);
CREATE TABLE IF NOT EXISTS measure(
  accession TEXT PRIMARY KEY, ticker TEXT NOT NULL, period_end TEXT, body TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS price(
  id INTEGER PRIMARY KEY, ticker TEXT NOT NULL, at TEXT NOT NULL, old REAL, new REAL, raw REAL,
  state TEXT NOT NULL, cause TEXT NOT NULL, accession TEXT, moved TEXT, body TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS price_ticker ON price(ticker, id);
CREATE TABLE IF NOT EXISTS quote(
  ticker TEXT, day TEXT, close REAL, source TEXT, at TEXT, PRIMARY KEY(ticker, day));
CREATE TABLE IF NOT EXISTS rate(name TEXT, day TEXT, value REAL, source TEXT, PRIMARY KEY(name, day));
CREATE TABLE IF NOT EXISTS job(
  id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, ticker TEXT, body TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting', tries INTEGER NOT NULL DEFAULT 0, next_try TEXT, lease_until TEXT,
  worker TEXT, created TEXT NOT NULL, finished TEXT, result TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS message(
  id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, at TEXT NOT NULL, text TEXT NOT NULL,
  urgent INTEGER NOT NULL DEFAULT 0, sent TEXT, tries INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS step(name TEXT PRIMARY KEY, last_try TEXT, last_ok TEXT, note TEXT, fails INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS goal(
  ticker TEXT, id TEXT, accession TEXT, period_end TEXT, value REAL, ok INTEGER, note TEXT,
  PRIMARY KEY(ticker, id, accession));
CREATE TABLE IF NOT EXISTS goal_state(
  ticker TEXT, id TEXT, state TEXT NOT NULL, since TEXT, note TEXT, PRIMARY KEY(ticker, id));
CREATE TABLE IF NOT EXISTS mark(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS place(
  cik INTEGER PRIMARY KEY, ticker TEXT NOT NULL, name TEXT, place TEXT NOT NULL, since TEXT NOT NULL, reason TEXT NOT NULL,
  door TEXT, year_end TEXT, rank INTEGER, body TEXT);
CREATE INDEX IF NOT EXISTS place_place ON place(place, rank);
CREATE TABLE IF NOT EXISTS move(
  id INTEGER PRIMARY KEY, cik INTEGER NOT NULL, ticker TEXT, at TEXT NOT NULL, was TEXT, now TEXT NOT NULL, reason TEXT, accession TEXT);
CREATE INDEX IF NOT EXISTS move_cik ON move(cik, id);
"""


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def clean(text):
    """Broken characters from a report must not stop a message."""
    return text.encode("utf-8", "replace").decode()


class Store:
    def __init__(self, path, clock=now):
        self.clock = clock
        self.db = sqlite3.connect(path, timeout=60, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)
        self._depth = 0

    @property
    def stamp(self):
        return self.clock().isoformat()

    @contextmanager
    def whole(self):
        """One change: all of it is written, or none of it."""
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self.db.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        finally:
            self._depth = 0

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()

    def all(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def run(self, sql, *a):
        return self.db.execute(sql, a)

    # -- companies ---------------------------------------------------------------

    def company(self, ticker):
        r = self.one("SELECT body FROM company WHERE ticker=?", ticker)
        return json.loads(r["body"]) if r else None

    def companies(self, *status):
        q = "SELECT body FROM company"
        if status:
            q += " WHERE status IN (%s)" % ",".join("?" * len(status))
        return [json.loads(r["body"]) for r in self.all(q + " ORDER BY ticker", *status)]

    def save_company(self, c):
        self.run("INSERT INTO company VALUES(?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET "
                 "body=excluded.body, status=excluded.status, updated=excluded.updated",
                 c["ticker"], json.dumps(c, ensure_ascii=False), c["status"], self.stamp)

    def rename(self, old, new):
        """A company has a new ticker. Everything known of it moves along."""
        with self.whole():
            for table in ("filing", "measure", "price", "quote", "job", "goal", "goal_state"):
                self.run(f"UPDATE {table} SET ticker=? WHERE ticker=?", new, old)
            for m in self.all("SELECT name FROM mark"):
                p = m["name"].split(":")
                if len(p) > 1 and p[1] == old:
                    self.run("UPDATE OR REPLACE mark SET name=? WHERE name=?", ":".join([p[0], new, *p[2:]]), m["name"])
            for k in ("prices", "reports"):
                self.run("UPDATE OR REPLACE step SET name=? WHERE name=?", f"{k} {new}", f"{k} {old}")
            c = self.company(old)
            if c:                   # one that still waits in the funnel has no file yet
                self.run("DELETE FROM company WHERE ticker=?", old)
                self.save_company({**c, "ticker": new})

    # -- buy prices -----------------------------------------------------------------

    def buy(self, ticker):
        """The buy price that counts now. A held one doesn't."""
        return self.one("SELECT * FROM price WHERE ticker=? AND state!='held' AND state!='dropped' "
                        "ORDER BY id DESC LIMIT 1", ticker)

    def held(self, ticker):
        last = self.buy(ticker)
        return self.one("SELECT * FROM price WHERE ticker=? AND state='held' AND id>? ORDER BY id DESC LIMIT 1",
                        ticker, last["id"] if last else 0)

    def add_price(self, ticker, new, raw, state, cause, *, accession=None, moved=None, body=None, note=None):
        last = self.buy(ticker)
        cur = self.run("INSERT INTO price(ticker,at,old,new,raw,state,cause,accession,moved,body,note) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?)", ticker, self.stamp, last["new"] if last else None, new, raw,
                       state, cause, accession, json.dumps(moved, ensure_ascii=False) if moved else None,
                       json.dumps(body, ensure_ascii=False) if body else None, note)
        return cur.lastrowid

    # -- messages ---------------------------------------------------------------------

    def say(self, key, text, urgent=False):
        """Queue a message. The same key is never said twice."""
        return self.run("INSERT OR IGNORE INTO message(key,at,text,urgent) VALUES(?,?,?,?)",
                        key, self.stamp, clean(text), int(urgent)).rowcount == 1

    def say_more(self, key, start, text):
        """Add to a message that hasn't gone out yet. Without one, make a new message that begins with `start`."""
        if self.run("UPDATE message SET text=text||? WHERE key=? AND sent IS NULL", "\n\n" + clean(text), key).rowcount:
            return True
        return self.say(key + ":more", start + "\n\n" + text)

    # -- jobs --------------------------------------------------------------------------

    def add_job(self, key, kind, ticker, body):
        return self.run("INSERT INTO job(key,kind,ticker,body,created) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                        "body=excluded.body, created=excluded.created, state='waiting', tries=0, next_try=NULL, finished=NULL, result=NULL, "
                        "note='asked once more' WHERE state='done'", key, kind, ticker, json.dumps(body, ensure_ascii=False), self.stamp).rowcount == 1

    def leave_job(self, job_id, state, result, note=None):
        """'done', or 'owner' when only the owner can settle it. An owner's job stays on the list."""
        self.run("UPDATE job SET state=?, finished=?, lease_until=NULL, worker=NULL, result=?, note=? WHERE id=?",
                 state, self.stamp if state == "done" else None, json.dumps(result, ensure_ascii=False), note, job_id)

    def take_job(self, worker, minutes=40, kind=None, only=None):
        """Hand out the oldest job that is due, or the one asked for by number. A worker that dies loses it when its time is up."""
        t, more = self.clock(), [(" AND kind=?", kind), (" AND id=?", only)]
        with self.whole():
            r = self.one(
                "SELECT * FROM job WHERE (state='waiting' AND (next_try IS NULL OR next_try<=?) "
                "OR state='running' AND lease_until<=?)" + "".join(q for q, v in more if v) +
                " ORDER BY created, id LIMIT 1", t.isoformat(), t.isoformat(), *[v for _, v in more if v])
            if r is None:
                return None
            self.run("UPDATE job SET state='running', worker=?, tries=tries+1, lease_until=? WHERE id=?",
                     worker, (t + timedelta(minutes=minutes)).isoformat(), r["id"])
            return self.one("SELECT * FROM job WHERE id=?", r["id"])

    def give_back(self, job_id, note, wait_minutes):
        """Not done: it stays in the queue, however often it fails."""
        self.run("UPDATE job SET state='waiting', worker=NULL, lease_until=NULL, next_try=?, note=? WHERE id=? AND state='running'",
                 (self.clock() + timedelta(minutes=wait_minutes)).isoformat(), note[:500], job_id)

    # -- steps ---------------------------------------------------------------------------

    def tried(self, name, ok, note=""):
        self.run("INSERT INTO step(name,last_try,last_ok,note,fails) VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET "
                 "last_try=excluded.last_try, last_ok=coalesce(excluded.last_ok,last_ok), note=excluded.note, "
                 "fails=CASE WHEN ? THEN 0 ELSE fails+1 END",
                 name, self.stamp, self.stamp if ok else None, note[:500], 0 if ok else 1, int(ok))

    def mark(self, name, value=None):
        if value is None:
            r = self.one("SELECT value FROM mark WHERE name=?", name)
            return r["value"] if r else None
        self.run("INSERT INTO mark VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", name, str(value))
