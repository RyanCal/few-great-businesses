"""Sending what was queued: outside the quiet hours, once, and again if it didn't go through."""
import fcntl
import json
import urllib.parse
import urllib.request
from datetime import time
from zoneinfo import ZoneInfo

from .config import env_file


def quiet(cfg, at):
    a, b = (time.fromisoformat(x) for x in cfg["quiet"])
    t = at.astimezone(ZoneInfo(cfg["timezone"])).time()
    return (t >= a or t < b) if a > b else a <= t < b


def telegram(env, text):
    data = urllib.parse.urlencode({"chat_id": env["TELEGRAM_CHAT_ID"], "text": text if len(text) <= 4000 else text[:3900] + " [...]",
                                   "disable_web_page_preview": "true"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage", data)
    with urllib.request.urlopen(req, timeout=30) as r:
        if not json.load(r).get("ok"):
            raise RuntimeError("not accepted")


def sender(cfg):
    m = cfg["messages"]
    if m["to"] == "telegram":
        env = env_file(m["env"])
        return lambda text: telegram(env, text)
    return lambda text: print(text)


def send_waiting(store, cfg, send=None):
    """Send every queued message that may go now. Returns (sent, still waiting)."""
    at = store.clock()
    lock = open(cfg["data"] / ".messages.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:                 # another run is sending: one message, once
        return 0, store.one("SELECT count(*) n FROM message WHERE sent IS NULL")["n"]
    send = send or sender(cfg)
    sent = 0
    for m in store.all("SELECT * FROM message WHERE sent IS NULL ORDER BY id"):
        if quiet(cfg, at) and not m["urgent"]:
            continue
        try:
            foot = cfg["messages"].get("footer")
            send(m["text"] + (f"\n\n{foot}" if foot else ""))
        except Exception as e:  # never print the error itself: its address holds the bot's key
            store.run("UPDATE message SET tries=tries+1 WHERE id=?", m["id"])
            code = getattr(e, "code", None)
            store.tried("messages", False, type(e).__name__ + (f" {code}" if code else ""))
            if code == 400:         # this one message is refused; the others can still go
                continue
            break
        store.run("UPDATE message SET sent=?, tries=tries+1 WHERE id=?", store.stamp, m["id"])
        store.tried("messages", True)
        sent += 1
    return sent, store.one("SELECT count(*) n FROM message WHERE sent IS NULL")["n"]
