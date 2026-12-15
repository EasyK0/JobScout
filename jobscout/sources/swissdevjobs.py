"""swissdevjobs.ch: IT jobs in Switzerland, mostly in English, with salary ranges.

The site's own list API (/api/jobsLight) gives every open job with coordinates in one request,
so it is a complete listing. The full text is read once per new job from the job page's
schema.org JobPosting block. The ad's "language" field says which language the job needs.
"""
from __future__ import annotations

import json
import re
import urllib.parse

from ..geo import km
from ..net import NotFound
from ..text import html_to_text

NAME = "swissdevjobs"
BASE = "https://swissdevjobs.ch"
LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)


def parse(d: dict) -> dict | None:
    if not d.get("jobUrl") or d.get("isPaused"):
        return None
    lo, hi = d.get("annualSalaryFrom"), d.get("annualSalaryTo")
    return {
        "key": f"{NAME}:{d['jobUrl']}",
        "title": (d.get("name") or "").strip(),
        "company": (d.get("company") or "").strip(),
        "place": (d.get("actualCity") or d.get("cityCategory") or "").strip(),
        "lat": d.get("latitude"), "lon": d.get("longitude"),
        "url": f"{BASE}/jobs/{urllib.parse.quote(d['jobUrl'])}",
        "posted": (d.get("activeFrom") or "")[:10],
        "workload": "part-time" if "part" in (d.get("jobType") or "").lower() else "",
        "salary": f"CHF {lo:,}-{hi:,}".replace(",", "'") if lo and hi else "",
        "german_level_required": (d.get("language") or "").lower() == "german",
    }


def description(page: str) -> str:
    """Job text from the page's JobPosting block."""
    for block in LD.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return html_to_text(data.get("description") or "")
    return ""


def scan(ctx, full: bool):
    cfg = ctx.cfg
    c = cfg["center"]
    data, _ = ctx.http.json(f"{BASE}/api/jobsLight")
    jobs = [j for j in (parse(d) for d in data or []) if j]
    near = [j for j in jobs if j["lat"] is not None
            and km(c["lat"], c["lon"], j["lat"], j["lon"]) <= cfg["radius_km"]]
    ctx.total = len(near)
    for j in near:
        salary = j.pop("salary")                 # not a stored field: put on top of the ad text
        if not ctx.known(j["key"]):
            try:
                raw, _ = ctx.http.request(j["url"])
                text = description(raw.decode("utf-8", "replace"))
                j["description"] = f"Salary: {salary} a year\n\n{text}" if salary else text
            except NotFound:
                continue
        yield [j]
    ctx.complete = True


def check(ctx, job_id: str) -> bool | None:
    try:
        ctx.http.request(f"{BASE}/jobs/{urllib.parse.quote(job_id)}")
    except NotFound:
        return False
    return True
