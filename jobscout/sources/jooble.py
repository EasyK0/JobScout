"""Jooble (ch.jooble.org): read from its own search pages, no API key (Dawid's decision 2026-12-10).

A search page like /jobs-it-support/Zug-ZG carries its jobs, full text included, as JSON in
window.__INITIAL_STATE__. ?p=N returns pages 1..N, so only the jobs of page N are taken.
Jooble's robots.txt allows these pages; the job pages (/desc/) are not opened, so a job not
seen for a few days is treated as closed. No coordinates: the scanner takes them from the place name.
"""
from __future__ import annotations

import json
import urllib.parse

from ..net import NotFound
from ..text import html_to_text

NAME = "jooble"
BASE = "https://ch.jooble.org"
MAX_PAGES = 5               # 20 jobs per page


def state(page_html: str) -> dict:
    start = page_html.find("__INITIAL_STATE__ = ")
    if start < 0:
        return {}
    start += len("__INITIAL_STATE__ = ")
    raw = page_html[start:page_html.find("</script>", start)].strip().rstrip(";")
    return json.loads(raw)


def parse(d: dict) -> dict | None:
    if not d.get("uid") or d.get("isDeleted"):
        return None
    place = (d.get("location") or {}).get("name") or ""
    return {
        "key": f"jooble:{d['uid']}",
        "title": html_to_text(d.get("position") or ""),
        "company": ((d.get("company") or {}).get("name") or "").strip(),
        "place": place,
        "url": f"{BASE}/desc/{d['uid']}",
        "posted": (d.get("dateUpdated") or "")[:10],
        "description": html_to_text(d.get("fullContent") or d.get("content") or ""),
    }


def page_jobs(st: dict, page: int) -> tuple[list[dict], int]:
    sj = st.get("serpJobs") or {}
    items = next((p.get("items") or [] for p in sj.get("jobs") or [] if p.get("page") == page), [])
    return [j for j in (parse(x) for x in items if isinstance(x, dict)) if j], int(sj.get("jobsAmount") or 0)


def scan(ctx, full: bool):
    cfg = ctx.cfg
    src = cfg["sources"][NAME]
    for region in src.get("regions", ["Zug-ZG"]):
        for kw in cfg.get("keywords", []):
            slug = urllib.parse.quote("jobs-" + "-".join(kw.lower().split()))
            found: dict[str, dict] = {}
            for page in range(1, MAX_PAGES + 1):
                try:
                    raw, _ = ctx.http.request(f"{BASE}/{slug}/{urllib.parse.quote(region)}"
                                              + (f"?p={page}" if page > 1 else ""))
                except NotFound:
                    break
                jobs, amount = page_jobs(state(raw.decode("utf-8", "replace")), page)
                new = [j for j in jobs if j["key"] not in found]
                found.update((j["key"], j) for j in new)
                if not new or page * 20 >= amount or all(ctx.known(j["key"]) for j in new):
                    break
            yield list(found.values())


def check(ctx, job_id: str) -> bool | None:
    return None      # job pages are not opened: a job not seen for a few days is treated as closed
