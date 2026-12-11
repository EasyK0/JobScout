"""Adzuna: official API with a free key (developer.adzuna.com). Off until app_id/app_key are set."""
from __future__ import annotations

import urllib.parse

from ..net import NoKey
from ..text import html_to_text

NAME = "adzuna"
BASE = "https://api.adzuna.com/v1/api/jobs/ch/search"


def parse(d: dict) -> dict | None:
    if not d.get("id"):
        return None
    ct = d.get("contract_type")
    return {
        "key": f"adzuna:{d['id']}",
        "title": (d.get("title") or "").strip(),
        "company": ((d.get("company") or {}).get("display_name") or "").strip(),
        "place": (d.get("location") or {}).get("display_name") or "",
        "lat": d.get("latitude"), "lon": d.get("longitude"),
        "url": d.get("redirect_url") or "",
        "posted": (d.get("created") or "")[:10],
        "description": html_to_text(d.get("description") or ""),
        "permanent": {"permanent": 1, "contract": 0}.get(ct),
    }


def scan(ctx, full: bool):
    cfg = ctx.cfg
    src = cfg["sources"]["adzuna"]
    if not (src.get("app_id") and src.get("app_key")):
        raise NoKey
    found: dict[str, dict] = {}
    for kw in cfg.get("keywords", []):
        q = urllib.parse.urlencode({"app_id": src["app_id"], "app_key": src["app_key"], "what": kw,
                                    "where": cfg["center"]["name"], "distance": cfg["radius_km"],
                                    "max_days_old": cfg.get("max_age_days", 60),
                                    "results_per_page": 50, "content-type": "application/json"})
        data, _ = ctx.http.json(f"{BASE}/1?{q}")
        for j in (parse(d) for d in data.get("results", [])):
            if j:
                found[j["key"]] = j
    yield list(found.values())


def check(ctx, job_id: str) -> bool | None:
    return None      # no detail API: a job not seen for a few days is treated as closed
