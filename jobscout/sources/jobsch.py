"""jobs.ch: the public JSON search its pages load (same calls as cvbot's sources.py).

Read slowly. jobs.ch's terms forbid bots; "enabled": false for jobsch in the config leaves it out.
Location is a region there (the radius is ignored), so the app searches a few regions with
cvbot's keywords and keeps only jobs whose coordinates are within the radius.
"""
from __future__ import annotations

import urllib.parse

from ..geo import km
from ..match import title_passes
from ..net import NotFound
from ..text import html_to_text

NAME = "jobsch"
BASE = "https://www.jobs.ch/api/v1/public"
ROWS = 20
MAX_PAGES = 5


def parse(d: dict, name: str = NAME) -> dict | None:
    jid = d.get("job_id") or d.get("id")
    if not jid:
        return None
    coords = d.get("coordinates") or {}
    if isinstance(coords, list):
        coords = coords[0] if coords else {}
    link = ((d.get("_links") or {}).get("detail_en") or {}).get("href") \
        or ("https://www.jobs.ch/en/vacancies/detail/" if name == NAME else "https://www.jobup.ch/en/jobs/detail/") + f"{jid}/"
    de = next((s.get("level") for s in d.get("language_skills") or [] if s.get("language") == "de"), 0)
    return {
        "key": f"{name}:{jid}",
        "title": (d.get("title") or "").strip(),
        "company": (d.get("company_name") or "").strip(),
        "place": d.get("place") or "",
        "lat": coords.get("lat"), "lon": coords.get("lon"),
        "url": link,
        "posted": (d.get("publication_date") or "")[:10],
        "end_date": (d.get("publication_end_date") or "")[:10],
        "description": d.get("preview") or "",
        "german_level_required": (de or 0) >= 4,
    }


def detail(ctx, jid: str, base: str = BASE) -> dict:
    data, _ = ctx.http.json(f"{base}/search/job/{jid}")
    return data


def scan(ctx, full: bool, name: str = NAME, base: str = BASE):
    """One batch per region. Also used by jobup.ch, which runs the same search."""
    cfg = ctx.cfg
    c = cfg["center"]
    src = cfg["sources"][name]
    found: set[str] = set()
    for loc in src.get("locations", ["Zug"]):
        batch: dict[str, dict] = {}
        for kw in cfg.get("keywords", []):
            for page in range(1, MAX_PAGES + 1):
                q = urllib.parse.urlencode({"query": kw, "location": loc, "rows": ROWS, "page": page,
                                            "publication-date": min(int(cfg.get("max_age_days", 60)), 60)})
                data, _ = ctx.http.json(f"{base}/search?{q}")
                docs = data.get("documents") or []
                for j in (parse(d, name) for d in docs):
                    if not j or j["key"] in found or not title_passes(j["title"], cfg):
                        continue
                    dist = km(c["lat"], c["lon"], j["lat"], j["lon"])
                    if dist is None or dist > cfg["radius_km"]:
                        continue
                    found.add(j["key"])
                    batch[j["key"]] = j
                if len(docs) < ROWS or all(ctx.known(f"{name}:{d.get('job_id')}") for d in docs):
                    break
        out = []
        for j in batch.values():
            if not ctx.known(j["key"]):          # full text only for new jobs
                try:
                    det = detail(ctx, j["key"].split(":", 1)[1], base)
                    raw = det.get("template_text") or det.get("template") or ""
                    j["description"] = html_to_text(raw) or j["description"]
                    j["end_date"] = (det.get("publication_end_date") or "")[:10]
                except NotFound:
                    continue
            else:
                j.pop("description", None)       # keep the full text stored earlier
            out.append(j)
        yield out


def check(ctx, job_id: str, base: str = BASE) -> bool | None:
    try:
        d = detail(ctx, job_id, base)
    except NotFound:
        return False
    return bool(d.get("is_active", True))
