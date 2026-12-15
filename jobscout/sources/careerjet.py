"""Careerjet: official search API v4 with a free publisher key (careerjet.ch/partners).

Its website shows a browser check first, so only the API works from the VPS. The API wants the
IP and browser of the person behind the search: that is the VPS itself (user_ip in the config,
looked up once when empty). It collects ads from many Swiss sites, also company career pages.
"""
from __future__ import annotations

import base64
import hashlib
import urllib.parse
from email.utils import parsedate_to_datetime

from ..net import UA, NoKey
from ..text import html_to_text

NAME = "careerjet"
URL = "https://search.api.careerjet.net/v4/query"
PAGE_SIZE = 100
MAX_PAGES = 2


def parse(d: dict) -> dict | None:
    title = (d.get("title") or "").strip()
    if not title or not d.get("url"):
        return None
    company = (d.get("company") or "").strip()
    place = (d.get("locations") or "").split(",")[0].strip()
    jid = hashlib.sha1(f"{title}|{company}|{place}".lower().encode()).hexdigest()[:16]   # the link changes per search
    try:
        posted = parsedate_to_datetime(d["date"]).date().isoformat()
    except (KeyError, TypeError, ValueError):
        posted = ""
    text = html_to_text(d.get("description") or "")
    if d.get("salary"):
        text = f"Salary: {d['salary']}\n\n{text}"
    return {"key": f"{NAME}:{jid}", "title": title, "company": company, "place": place,
            "url": d["url"], "posted": posted, "description": text}


def _ip(ctx) -> str:
    src = ctx.cfg["sources"][NAME]
    if not src.get("user_ip"):
        raw, _ = ctx.http.request("https://api.ipify.org")
        src["user_ip"] = raw.decode().strip()
    return src["user_ip"]


def scan(ctx, full: bool):
    cfg = ctx.cfg
    src = cfg["sources"][NAME]
    if not src.get("api_key"):
        raise NoKey
    auth = "Basic " + base64.b64encode(f"{src['api_key']}:".encode()).decode()
    ip = _ip(ctx)
    for kw in cfg.get("keywords", []):
        for page in range(1, MAX_PAGES + 1):
            q = urllib.parse.urlencode({"locale_code": src.get("locale", "de_CH"), "keywords": kw,
                                        "location": cfg["center"]["name"], "radius": cfg["radius_km"],
                                        "sort": "date", "page": page, "page_size": PAGE_SIZE,
                                        "fragment_size": 500, "user_ip": ip, "user_agent": UA})
            data, _ = ctx.http.json(f"{URL}?{q}", headers={"Authorization": auth})
            if data.get("type") != "JOBS":
                break                               # location not understood: nothing to read
            yield [j for j in (parse(d) for d in data.get("jobs") or []) if j]
            if page >= int(data.get("pages") or 0):
                break


def check(ctx, job_id: str) -> bool | None:
    return None      # no detail API: a job not seen for a few days is treated as closed
