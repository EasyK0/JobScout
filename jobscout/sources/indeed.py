"""ch.indeed.com search pages, read directly (owner's decision 2026-12-15, like jobs.ch).

The search page carries its job cards as JSON (window.mosaic.providerData["mosaic-provider-jobcards"]),
so no HTML scraping. Indeed may answer a server address with a bot check (403): then this site
fails on its own and the others go on. The LinkedIn + Indeed search (websearch) stays as a fallback.
No coordinates: the place ("Baar, ZG") gets them from jobs of other sites.
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime

from ..text import html_to_text

NAME = "indeed"
BASE = "https://ch.indeed.com"
MARK = 'window.mosaic.providerData["mosaic-provider-jobcards"]='
PER_PAGE = 10                 # Indeed's own page size
MAX_PAGES = 3


def cards(page: str) -> list[dict]:
    i = page.find(MARK)
    if i < 0:
        raise ValueError("no job cards in the page (bot check?)")
    data, _ = json.JSONDecoder().raw_decode(page, i + len(MARK))
    model = (data.get("metaData") or {}).get("mosaicProviderJobCardsModel") or {}
    return model.get("results") or []


def parse(d: dict) -> dict | None:
    jk = d.get("jobkey")
    if not jk or d.get("expired"):
        return None
    pub = d.get("pubDate")
    city, canton = d.get("jobLocationCity") or "", d.get("jobLocationState") or ""
    kinds = " ".join(d.get("jobTypes") or []).lower()
    return {
        "key": f"{NAME}:{jk}",
        "title": (d.get("displayTitle") or d.get("title") or "").strip(),
        "company": (d.get("company") or "").strip(),
        "place": f"{city} {canton}".strip() if city else (d.get("formattedLocation") or ""),
        "url": f"{BASE}/viewjob?jk={jk}",
        "posted": _day(pub),
        "description": html_to_text(d.get("snippet") or ""),
        "workload": "part-time" if "teilzeit" in kinds or "part" in kinds else "",
    }


def _day(ms) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000, UTC).date().isoformat()


def scan(ctx, full: bool):
    cfg = ctx.cfg
    days = 14 if full else 3
    for kw in cfg.get("keywords", []):
        for page in range(MAX_PAGES):
            q = urllib.parse.urlencode({"q": kw, "l": cfg["center"]["name"], "radius": cfg["radius_km"],
                                        "fromage": days, "sort": "date", "start": page * PER_PAGE})
            raw, _ = ctx.http.request(f"{BASE}/jobs?{q}", headers={"Accept": "text/html"})
            found = cards(raw.decode("utf-8", "replace"))
            yield [j for j in (parse(d) for d in found) if j]
            if len(found) < PER_PAGE:
                break


def check(ctx, job_id: str) -> bool | None:
    return None      # job pages sit behind the same bot check: not seen for a few days = closed
