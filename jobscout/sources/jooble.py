"""Jooble: official REST API with a free key (jooble.org/api/about). Off until api_key is set.

Jooble's own search pages are behind Cloudflare, which answers a server with 403, so only the API
works from the VPS. No coordinates: Jooble itself limits the search to the radius around the center.
"""
from __future__ import annotations

from ..net import NoKey
from ..text import html_to_text

NAME = "jooble"
PER_PAGE = 50
MAX_PAGES = 3
RADII = (0, 4, 8, 16, 26, 40, 80)       # the only values Jooble accepts


def parse(d: dict) -> dict | None:
    if not d.get("id"):
        return None
    kind = (d.get("type") or "").lower()
    return {
        "key": f"jooble:{d['id']}",
        "title": html_to_text(d.get("title") or "").strip(),
        "company": (d.get("company") or "").strip(),
        "place": d.get("location") or "",
        "url": d.get("link") or "",
        "posted": (d.get("updated") or "")[:10],
        "description": html_to_text(d.get("snippet") or ""),
        "workload": "part-time" if "part" in kind else "",
    }


def scan(ctx, full: bool):
    cfg = ctx.cfg
    src = cfg["sources"]["jooble"]
    if not src.get("api_key"):
        raise NoKey
    url = f"https://{src.get('host', 'ch.jooble.org')}/api/{src['api_key']}"
    radius = next((r for r in RADII if r >= cfg["radius_km"]), RADII[-1])
    for kw in cfg.get("keywords", []):
        found: dict[str, dict] = {}
        for page in range(1, MAX_PAGES + 1):
            data, _ = ctx.http.json(url, data={"keywords": kw, "location": cfg["center"]["name"],
                                               "radius": str(radius), "page": page, "ResultOnPage": PER_PAGE})
            jobs = data.get("jobs") or []
            for j in (parse(d) for d in jobs):
                if j:
                    found[j["key"]] = j
            if len(jobs) < PER_PAGE:
                break
        yield list(found.values())


def check(ctx, job_id: str) -> bool | None:
    return None      # no detail API: a job not seen for a few days is treated as closed
