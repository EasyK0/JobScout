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
LINKEDIN = re.compile(r"^(?P<company>.+?) hiring (?P<title>.+?)(?: in (?P<place>.+?))?\s*\|\s*LinkedIn", re.IGNORECASE)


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
    title, company, place = (r.get("title") or "").strip(), "", ""
    if m := LINKEDIN.match(title):
        title, company, place = m["title"], m["company"], m["place"] or ""
    elif " - " in title:                                  # Indeed: "Title - Company - Place - Indeed.com"
        parts = [p.strip() for p in title.split(" - ") if "indeed" not in p.lower()]
        title, company, place = (parts + ["", ""])[:3]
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
                                           "include_domains": SITES, "time_range": "week", "max_results": 20},
                                headers={"Authorization": f"Bearer {key}"})
        yield [j for j in (parse(r) for r in data.get("results") or []) if j]


def check(ctx, job_id: str) -> bool | None:
    return None      # the ad pages are not opened: a job not seen for a few days is treated as closed
