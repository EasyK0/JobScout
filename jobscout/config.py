"""Settings: one JSON file (default /etc/jobscout/config.json), merged over the defaults below."""
from __future__ import annotations

import copy
import json
import os

DEFAULTS = {
    "data_dir": "/var/lib/jobscout",
    "cv_dir": "/var/lib/jobscout/cv",
    "listen_host": "127.0.0.1",
    "listen_port": 8790,
    "password_hash": "",
    # Who may open the site: "wabot" = logged in as a WaBotEve panel admin (the site runs under
    # base_path on the WaBotEve address), "password" = JobScout's own password.
    "auth": "wabot",
    "wabot_panel": "http://127.0.0.1:8787",
    "base_path": "/jobs",
    "center": {"name": "Zug", "lat": 47.1662, "lon": 8.5155},
    "radius_km": 40,
    "max_age_days": 60,
    "request_delay_s": 5.0,      # pause between two requests to the same site
    "host_delay_s": {"ch.indeed.com": 15},                      # sites that block fast readers get a longer pause, e.g. {"host": 15}
    "keep_closed_days": 30,
    # Same meaning as in cvbot's config.json.
    "keywords": ["IT support", "helpdesk", "service desk", "technical support", "junior developer",
                 "field service technician", "warehouse", "Lagermitarbeiter", "Logistiker",
                 "Disponent", "Spedition", "order processing", "Sachbearbeiter Auftragsabwicklung",
                 "back office", "Verkaufsinnendienst"],
    "title_must_match_any": [],
    "title_exclude_any": ["senior", "lead", "head of", "principal", "manager", "director",
                          "praktikum", "lehrstelle", "lernende", "apprentice"],
    "sources": {
        "jobroom": {"enabled": True, "every_min": 30, "full_every_h": 6},
        "jobsch": {"enabled": True, "every_min": 120,
                   "locations": ["Zug", "Luzern", "Zürich", "Schwyz", "Aargau"]},
        "jobup": {"enabled": True, "every_min": 240,
                  "locations": ["Zug", "Luzern", "Zürich", "Schwyz", "Aargau"]},
        "swissdevjobs": {"enabled": True, "every_min": 360},
        "indeed": {"enabled": True, "every_min": 480, "full_every_h": 24},
        "careerjet": {"enabled": False, "every_min": 240, "api_key": "", "user_ip": "", "locale": "de_CH"},
        "jooble": {"enabled": False, "every_min": 240, "api_key": ""},
        "adzuna": {"enabled": False, "every_min": 180, "app_id": "", "app_key": ""},
        "websearch": {"enabled": False, "button_only": True, "api_key": ""},   # runs only from the Scan buttons
    },
}


def _merge(base: dict, extra: dict) -> dict:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load(path: str | None = None) -> dict:
    path = path or os.environ.get("JOBSCOUT_CONFIG", "/etc/jobscout/config.json")
    cfg = copy.deepcopy(DEFAULTS)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            _merge(cfg, json.load(f))
    cfg["_path"] = path
    return cfg


def save(cfg: dict) -> None:
    data = {k: v for k, v in cfg.items() if not k.startswith("_")}
    tmp = cfg["_path"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, cfg["_path"])
