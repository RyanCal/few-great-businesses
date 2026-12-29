"""Settings from one TOML file. Secrets stay in their own env files, named here by path only."""
import os
import tomllib
from pathlib import Path

from . import checks

DEFAULT = {
    "data": "data",
    "timezone": "Europe/Berlin",
    "quiet": ["21:30", "08:00"],
    "contact": "",          # the address the SEC can reach you at, or the path of a file that holds it
    "yearly_return": 0.09,
    "prices": {"source": "alpaca", "env": "", "file": "", "command": [], "name": "", "agree": 0.03, "second": {}},
    "messages": {"to": "print", "env": "", "footer": "A calculation, not advice."},
    "backup": {"git": False},
    # the whole market: off unless you turn it on
    "market": {"on": False, "a_day": 2, "most": 400, "reader_text": 170000, "margin_without_scale": 0.30, "look_again": {"no": 3, "good": 1, "no limits": 1}},
    "readers": [],
    "reader_text": 70000,
    "limits": {"start": 0.15, "price": 0.20, "restated": 0.02, "shares": 0.08},
}


def env_file(path):
    out = {}
    if path:
        for line in Path(os.path.expanduser(path)).read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.removeprefix("export ").split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    return out


def load(path):
    path = Path(os.path.expanduser(path)).resolve()
    given = tomllib.loads(path.read_text()) if path.exists() else {}
    odd = [k for k in given if k not in DEFAULT] + [f"{a}.{b}" for a in DEFAULT if isinstance(DEFAULT[a], dict) and isinstance(given.get(a), dict)
                                                    for b in given[a] if b not in DEFAULT[a]]
    if odd:
        raise checks.Mistake(f"{path}: I don't know the setting {', '.join(odd)}")
    c = {**DEFAULT, **given}
    for k in ("prices", "messages", "limits", "backup", "market"):
        c[k] = {**DEFAULT[k], **given.get(k, {})}
    base = Path(os.path.expanduser(c["data"]))
    c["data"] = base if base.is_absolute() else path.parent / base
    c["market"]["look_again"] = {**DEFAULT["market"]["look_again"], **c["market"]["look_again"]}
    for p in (c["prices"], c["prices"]["second"]):
        if p.get("file"):
            f = Path(os.path.expanduser(p["file"]))
            p["file"] = str(f if f.is_absolute() else path.parent / f)
    if str(c["contact"]).startswith(("~", "/")):       # an address you'd rather not keep in this file
        f = Path(os.path.expanduser(c["contact"]))
        if not f.exists():
            raise checks.Mistake(f"{path}: contact names the file {c['contact']}, and it isn't there")
        c["contact"] = f.read_text().strip()
    c["data"].mkdir(parents=True, exist_ok=True)
    c["file"] = path
    checks.settings(c)
    return c


def user_agent(c):
    from . import __version__
    return f"few-great-businesses/{__version__} (automated reader of public reports)"
