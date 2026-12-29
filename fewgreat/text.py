"""The words of a report: plain text from its HTML, and the passages worth reading."""
import html
import re
from html.parser import HTMLParser

SKIP = {"script", "style", "ix:header", "head"}
BREAK = {"p", "div", "tr", "br", "li", "table", "h1", "h2", "h3", "h4", "h5", "h6"}


class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in BREAK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_startendtag(self, tag, attrs):
        if tag in BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag in BREAK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def plain(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    p = _Plain()
    p.feed(raw)
    p.close()
    t = "".join(p.out).replace("\xa0", " ").replace("\u200b", "")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r" ?\n[ \n]*", "\n", t).strip()


def squash(s):
    """For comparing a quote with a text: case, spacing and typographic signs don't count."""
    s = html.unescape(s).lower()
    s = s.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\xa0": " "}))
    return re.sub(r"\s+", " ", s).strip()


def has_quote(text, quote):
    q = squash(quote)
    return len(q) >= 12 and q in squash(text)


def around(text, pattern, before=200, after=400, most=6):
    out, last = [], -1
    for m in re.finditer(pattern, text, re.I):
        if m.start() < last:
            continue
        a, b = max(0, m.start() - before), min(len(text), m.end() + after)
        out.append(re.sub(r"\s+", " ", text[a:b]))
        last = b
        if len(out) >= most:
            break
    return out
