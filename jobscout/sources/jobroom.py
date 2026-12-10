"""job-room.ch (SECO, public employment service): the JSON search the website itself uses.

Read gently (Dawid's decision 2026-12-10): one request every few seconds, newest first.
It also carries most agency ads (Adecco, Manpower, Gi Group, Randstad) because of the
Swiss job reporting rules.
"""
from __future__ import annotations

from datetime import UTC, datetime

from ..net import NotFound

NAME = "jobroom"
BASE = "https://www.job-room.ch/jobadservice/api/jobAdvertisements"
PAGE_SIZE = 100
MAX_PAGES = 10_000 // PAGE_SIZE   # job-room answers 412 past the first 10,000 hits of one search
WINDOW_DAYS = 7                   # full listing: read in windows of this many days, each under 10,000 hits


def _body(cfg: dict, days: int | None = None) -> dict:
    c = cfg["center"]
    return {"workloadPercentageMin": 0, "workloadPercentageMax": 100, "permanent": None,
            "companyName": None, "onlineSince": days or int(cfg.get("max_age_days", 60)),
            "displayRestricted": False, "professionCodes": [], "keywords": [], "communalCodes": [],
            "cantonCodes": [],
            "radiusSearchRequest": {"geoPoint": {"lat": c["lat"], "lon": c["lon"]},
                                    "distance": max(10, int(cfg["radius_km"]))}}


def parse(item: dict) -> dict | None:
    ad = item.get("jobAdvertisement") or item
    content = ad.get("jobContent") or {}
    descs = content.get("jobDescriptions") or []
    if not ad.get("id") or not descs:
        return None
    d = next((x for x in descs if x.get("languageIsoCode") == "en"), descs[0])
    loc = content.get("location") or {}
    coords = loc.get("coordinates") or {}
    emp = content.get("employment") or {}
    pub = ad.get("publication") or {}
    lo, hi = emp.get("workloadPercentageMin"), emp.get("workloadPercentageMax")
    workload = f"{lo}%" if lo and lo == hi else (f"{lo}-{hi}%" if lo or hi else "")
    de_level = next((s.get("spokenLevel") for s in content.get("languageSkills") or []
                     if s.get("languageIsoCode") == "de"), None)
    apply = content.get("applyChannel") or {}
    return {
        "key": f"jobroom:{ad['id']}",
        "title": (d.get("title") or "").strip(),
        "description": (d.get("description") or "").replace("<br />", "\n"),
        "company": ((content.get("company") or {}).get("name") or "").strip(),
        "place": loc.get("city") or "",
        "lat": coords.get("lat"), "lon": coords.get("lon"),
        "workload": workload,
        "permanent": None if emp.get("permanent") is None else int(bool(emp.get("permanent"))),
        "url": f"https://www.job-room.ch/job-search/{ad['id']}",
        "apply_url": content.get("externalUrl") or apply.get("formUrl") or "",
        "posted": (pub.get("startDate") or ad.get("createdTime") or "")[:10],
        "end_date": pub.get("endDate") or "",
        "german_level_required": de_level == "PROFICIENT",
    }


def _search(ctx, body: dict, page: int, sort: str) -> tuple[list, dict]:
    data, hdrs = ctx.http.json(f"{BASE}/_search?page={page}&size={PAGE_SIZE}&sort={sort}", data=body)
    return data or [], {k.lower(): v for k, v in hdrs.items()}


def _id(item: dict) -> str:
    return str((item.get("jobAdvertisement") or item).get("id"))


def scan(ctx, full: bool):
    """Yields one page of jobs at a time; sets ctx.complete when the whole listing was read."""
    cfg = ctx.cfg
    if not full:                                  # newest first until a page holds only known jobs
        body = _body(cfg)
        for page in range(MAX_PAGES):
            data, _ = _search(ctx, body, page, "date_desc")
            jobs = [j for j in (parse(x) for x in data) if j]
            all_known = all(ctx.known(j["key"]) for j in jobs)
            yield jobs
            if len(data) < PAGE_SIZE:
                ctx.complete = True
                return
            if page > 0 and all_known:
                return
        return
    # Full listing. One search serves only 10,000 hits, so the last max_age_days are read in growing
    # windows (7, 14, 21... days), each oldest first, until it reaches jobs the window before already read.
    days = int(cfg.get("max_age_days", 60))
    _, hdrs = ctx.http.json(f"{BASE}/_search?page=0&size=1&sort=date_desc", data=_body(cfg, days))
    ctx.total = int({k.lower(): v for k, v in hdrs.items()}.get("x-total-count") or 0) or None
    seen: set[str] = set()
    capped = False
    for since in range(WINDOW_DAYS, days + WINDOW_DAYS, WINDOW_DAYS):
        body = _body(cfg, min(since, days))
        for page in range(MAX_PAGES):
            data, _ = _search(ctx, body, page, "date_asc")
            fresh = [x for x in data if _id(x) not in seen]
            seen.update(_id(x) for x in data)
            yield [j for j in (parse(x) for x in fresh) if j]
            if len(data) < PAGE_SIZE or not fresh:
                break
        else:
            capped = True                         # this window had over 10,000 new hits: listing not complete
    ctx.complete = not capped


def check(ctx, job_id: str) -> bool | None:
    try:
        data, _ = ctx.http.json(f"{BASE}/{job_id}")
    except NotFound:
        return False
    if not str(data.get("status", "")).startswith("PUBLISHED"):
        return False
    end = (data.get("publication") or {}).get("endDate")
    today = datetime.now(UTC).date().isoformat()
    return not (end and end < today)
