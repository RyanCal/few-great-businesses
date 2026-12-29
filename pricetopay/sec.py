"""Reports from the SEC: which ones exist, and every figure a company tagged in them.

The figures come from the report's own data file (XBRL), not from a third party. Each
figure keeps its tag, period, unit and the accession number of the report it stands in.
"""
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from datetime import date

FORMS = ("10-K", "10-Q", "20-F", "40-F", "10-K/A", "10-Q/A", "20-F/A", "10-KT", "10-QT")
ANNUAL = ("10-K", "20-F", "40-F", "10-K/A", "20-F/A", "10-KT")
D = date.fromisoformat


@dataclass(frozen=True)
class Filing:
    cik: int
    accession: str
    form: str
    period_end: str
    filed: str
    accepted: str
    document: str

    @property
    def folder(self):
        return f"https://www.sec.gov/Archives/edgar/data/{self.cik}/{self.accession.replace('-', '')}"

    @property
    def url(self):
        return f"{self.folder}/{self.document}"

    @property
    def annual(self):
        return self.form in ANNUAL

    def asdict(self):
        return asdict(self)


@dataclass(frozen=True)
class Fact:
    tag: str          # "us-gaap:Revenues"
    start: str | None  # None for a balance on one day
    end: str
    value: float
    unit: str
    dims: tuple = ()   # (("us-gaap:StatementClassOfStockAxis", "us-gaap:CommonClassAMember"),)

    @property
    def days(self):
        return (D(self.end) - D(self.start)).days + 1 if self.start else 0


def about(net, cik):
    """What the SEC says of a company: its kind of business, and everything it ever filed."""
    return net.json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")


def listing(net, cik, forms=FORMS, since=None, j=None):
    """All reports of a company, newest first."""
    j = j or about(net, cik)
    pages = [j["filings"]["recent"]]
    if since:
        for f in j["filings"].get("files", []):
            if f["filingTo"] >= since:
                pages.append(net.json("https://data.sec.gov/submissions/" + f["name"]))
    out = []
    for p in pages:
        for i, form in enumerate(p["form"]):
            if form in forms and (not since or p["filingDate"][i] >= since):
                out.append(Filing(cik, p["accessionNumber"][i], form, p["reportDate"][i],
                                  p["filingDate"][i], p["acceptanceDateTime"][i], p["primaryDocument"][i]))
    out.sort(key=lambda f: (f.accepted, f.accession), reverse=True)
    return out


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_instance(xml):
    """Read one XBRL data file. Returns (facts, about), about holding form, period and names."""
    if b"<!DOCTYPE" in xml[:2000] or b"<!ENTITY" in xml[:4000]:
        raise ValueError("data file declares entities, refused")
    prefixes = {}
    contexts, units, raw = {}, {}, []
    root = None
    for event, el in ET.iterparse(__import__("io").BytesIO(xml), events=("start-ns", "start", "end")):
        if event == "start-ns":
            prefixes.setdefault(el[1], el[0])
            continue
        if event == "start":
            root = root if root is not None else el
            continue
        name = _local(el.tag)
        if name == "context":
            start = end = None
            dims = []
            for x in el.iter():
                n = _local(x.tag)
                if n == "startDate":
                    start = x.text.strip()[:10]
                elif n in ("endDate", "instant"):
                    end = x.text.strip()[:10]
                elif n == "explicitMember":
                    dims.append((x.get("dimension"), (x.text or "").strip()))
                elif n == "typedMember":
                    dims.append((x.get("dimension"), "typed:" + "".join(x.itertext()).strip()))
            contexts[el.get("id")] = (start, end, tuple(sorted(dims)))
            el.clear()
        elif name == "unit":
            parts = [(x.text or "").strip().split(":")[-1] for x in el.iter() if _local(x.tag) == "measure"]
            units[el.get("id")] = "/".join(parts)
            el.clear()
        elif el.get("contextRef"):
            ns = el.tag[1:].split("}")[0] if el.tag[0] == "{" else ""
            nil = any(_local(k) == "nil" and v == "true" for k, v in el.attrib.items())
            raw.append((ns, name, el.get("contextRef"), el.get("unitRef"), None if nil else (el.text or "").strip()))
            el.clear()
    facts, about, seen = [], {}, set()
    for ns, name, ctx, unit, text in raw:
        if ctx not in contexts:
            continue
        start, end, dims = contexts[ctx]
        family = re.sub(r"^https?://", "", ns)
        prefix = ("us-gaap" if "us-gaap" in family else "dei" if "/dei/" in family else
                  "ifrs-full" if "ifrs" in family else prefixes.get(ns, "custom"))
        if unit is None:
            if prefix == "dei" and not dims and text:
                about.setdefault(name, text)
            continue
        if text in (None, ""):
            continue
        try:
            value = float(text)
        except ValueError:
            continue
        f = Fact(f"{prefix}:{name}", start, end, value, units.get(unit, unit), dims)
        if f not in seen:
            seen.add(f)
            facts.append(f)
    return facts, about


def instance_name(net, filing):
    """The name of the data file inside a report's folder."""
    idx = net.json(filing.folder + "/index.json")
    names = [x["name"] for x in idx["directory"]["item"]]
    good = [n for n in names if n.endswith("_htm.xml")]
    if not good:
        good = [n for n in names if n.endswith(".xml") and not re.search(
            r"_(cal|def|lab|pre|ref)\.xml$|^R\d+\.xml$|FilingSummary|^(primary_doc|form\d)", n)]
    if not good:
        raise LookupError(f"{filing.accession}: no data file in the report")
    return max(good, key=len) if len(good) > 1 else good[0]


def papers(net, filing, folder=None):
    """The names of the pages sent with a filing, the largest first (pages the SEC draws itself left out)."""
    items = net.json((folder or filing.folder) + "/index.json")["directory"]["item"]
    names = [(int(i.get("size") or 0), i["name"]) for i in items
             if i["name"].lower().endswith((".htm", ".html")) and not re.match(r"(R\d+\.|.*-index)", i["name"])]
    return [n for _, n in sorted(names, reverse=True)]


def figures(net, filing):
    """Every tagged figure of one report."""
    first = re.sub(r"\.html?$", "_htm.xml", filing.document)
    from .net import Gone
    if first != filing.document and filing.filed >= "2019-06-01":
        try:
            return parse_instance(net.get(f"{filing.folder}/{first}"))
        except Gone:
            pass
    return parse_instance(net.get(f"{filing.folder}/{instance_name(net, filing)}"))


def pack(facts):
    return json.dumps([[f.tag, f.start, f.end, f.value, f.unit, f.dims] for f in facts], separators=(",", ":"))


def unpack(text):
    return [Fact(a, b, c, d, e, tuple(tuple(x) for x in g)) for a, b, c, d, e, g in json.loads(text)]
