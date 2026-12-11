"""LinkedIn and Indeed ads found with the Tavily search API (free key, 1000 searches a month).

LinkedIn and Indeed do not allow programs to read their sites, so their pages are never opened:
only the search engine's result (title, link, short snippet) is stored. One search per keyword
and press of Scan now / Scan all (never on a timer), both sites at once, so the free limit is not reached.
"""
from __future__ import annotations

import re
import urllib.parse

from ..net import NoKey

NAME = "websearch"
URL = "https://api.tavily.com/search"
SITES = ["linkedin.com", "ch.indeed.com"]
SUFFIX = re.compile(r"\s*[|\u2014\u2013-]\s*(LinkedIn( Jobs)?|Indeed(\.com)?)\s*$", re.IGNORECASE)
PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    r"^(?P<company>.+?) (?:hiring|sucht|recrute|cerca) (?P<title>.+?)(?: in (?P<place>.+))?$",  # Acme hiring X in Zug
    r"^(?P<title>.+?) (?:bei|at|chez|presso) (?P<company>.+?)\s+[\u2014\u2013-]\s+(?P<place>.+)$",   # X bei Acme — Zug
    r"^(?P<title>.+?)\s+[\u2014\u2013-]\s+(?P<company>.+?)\s+[\u2014\u2013-]\s+(?P<place>.+)$",   # X - Acme - Zug (Indeed)
)]
SWISS = re.compile(r"(?i:schweiz|switzerland|suisse|svizzera)|\b(AG|AI|AR|BE|BL|BS|FR|GE|GL|GR|JU|LU|NE|NW|OW|SG|SH|SO|SZ|"
                   r"TG|TI|UR|VD|VS|ZG|ZH)\b")


def job_id(url: str) -> str | None:
    """LinkedIn /jobs/view/<slug>-<id> or Indeed ?jk=<id>; other pages (lists, profiles) give None."""
    u = urllib.parse.urlsplit(url)
    if "linkedin.com" in u.netloc and "/jobs/view/" in u.path:
        m = re.search(r"(\d{6,})/?$", u.path)
        return f"linkedin-{m.group(1)}" if m else None
    if "indeed.com" in u.netloc:
        jk = urllib.parse.parse_qs(u.query).get("jk")
        return f"indeed-{jk[0]}" if jk else None
    return None


def parse(r: dict) -> dict | None:
    jid = job_id(r.get("url") or "")
    if not jid:
        return None
    raw = SUFFIX.sub("", (r.get("title") or "").strip())
    title, company, place = raw, "", ""
    for p in PATTERNS:
        if m := p.match(raw):
            title, company, place = m["title"].strip(), m["company"].strip(), (m["place"] or "").strip()
            break
    if "linkedin.com" in r["url"] and not SWISS.search(place):
        return None                                       # LinkedIn search also finds ads abroad
    place = place.split(",")[0].strip()                   # "Zug, Zug, Schweiz" -> "Zug" for the coordinates
    return {"key": f"websearch:{jid}", "title": title, "company": company, "place": place,
            "url": r["url"], "posted": (r.get("published_date") or "")[:10],
            "description": (r.get("content") or "").strip()}


def scan(ctx, full: bool):
    cfg = ctx.cfg
    key = cfg["sources"][NAME].get("api_key")
    if not key:
        raise NoKey
    for kw in cfg.get("keywords", []):
        data, _ = ctx.http.json(URL, data={"query": f'"{kw}" job {cfg["center"]["name"]} Switzerland',
                                           "include_domains": SITES, "time_range": "week", "max_results": 20,
                                           "country": "switzerland"},
                                headers={"Authorization": f"Bearer {key}"})
        yield [j for j in (parse(r) for r in data.get("results") or []) if j]


def check(ctx, job_id: str) -> bool | None:
    return None      # the ad pages are not opened: a job not seen for a few days is treated as closed
