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
MAX_PAGES = 400


def _body(cfg: dict) -> dict:
    c = cfg["center"]
    return {"workloadPercentageMin": 0, "workloadPercentageMax": 100, "permanent": None,
            "companyName": None, "onlineSince": int(cfg.get("max_age_days", 60)),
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


def scan(ctx, full: bool):
    """Yields one page of jobs at a time; sets ctx.complete when the whole listing was read."""
    body = _body(ctx.cfg)
    for page in range(MAX_PAGES):
        data, _ = ctx.http.json(f"{BASE}/_search?page={page}&size={PAGE_SIZE}&sort=date_desc", data=body)
        jobs = [j for j in (parse(x) for x in data or []) if j]
        all_known = all(ctx.known(j["key"]) for j in jobs)
        yield jobs
        if len(data or []) < PAGE_SIZE:
            ctx.complete = True
            return
        if not full and page > 0 and all_known:
            return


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
