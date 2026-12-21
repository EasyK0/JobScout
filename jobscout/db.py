"""SQLite storage. One row per job per source; the same job on several sites shares dup_key."""
from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key TEXT PRIMARY KEY,            -- source:id
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT,
    place TEXT,
    lat REAL, lon REAL, km REAL,
    workload TEXT,
    permanent INTEGER,               -- 1 permanent, 0 temporary, NULL unknown
    url TEXT,
    posted TEXT,
    end_date TEXT,
    description TEXT,
    german_required INTEGER DEFAULT 0,
    german_level INTEGER DEFAULT 0,   -- the ad's own language field asks for good German
    title_ok INTEGER DEFAULT 1,       -- passes the title filters in config
    german_note TEXT,
    best_group TEXT,
    best_score INTEGER DEFAULT 0,
    scores TEXT,                     -- JSON {group: [pct, hits, missing]}
    dup_key TEXT,
    first_seen TEXT, last_seen TEXT, last_checked TEXT,
    missed INTEGER DEFAULT 0,        -- full listings in a row without this job
    closed_at TEXT
);
CREATE INDEX IF NOT EXISTS jobs_dup ON jobs(dup_key);
CREATE INDEX IF NOT EXISTS jobs_closed ON jobs(closed_at);
CREATE TABLE IF NOT EXISTS states (
    dup_key TEXT PRIMARY KEY,
    state TEXT NOT NULL,             -- saved, applied, hidden
    note TEXT,
    changed TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    source TEXT PRIMARY KEY,
    last_run TEXT, last_full TEXT, last_ok TEXT, last_error TEXT, found INTEGER
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    source TEXT, started TEXT, finished TEXT,
    full INTEGER, manual INTEGER,
    found INTEGER, new INTEGER, closed INTEGER,
    error TEXT
);
"""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(data_dir: str) -> sqlite3.Connection:
    os.makedirs(data_dir, exist_ok=True)
    con = sqlite3.connect(os.path.join(data_dir, "jobs.db"), timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(?[mwfd]\s*/\s*[mwfd](\s*/\s*[mwfd])?\)?", " ", s)   # (m/w/d)
    s = re.sub(r"\d+\s*(-|–)?\s*\d*\s*%", " ", s)                      # 80-100%
    s = re.sub(r"\b(ag|gmbh|sa|ltd|inc)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def dup_key(title: str, company: str) -> str:
    return _norm(title) + "|" + _norm(company)


FIELDS = ("source", "title", "company", "place", "lat", "lon", "km", "workload", "permanent", "url",
          "posted", "end_date", "description", "german_required", "german_level", "title_ok", "german_note", "best_group",
          "best_score", "scores")


def upsert(con: sqlite3.Connection, job: dict) -> bool:
    """Insert or refresh a job seen in a listing. Returns True if it is new."""
    t = now()
    job = dict(job)
    # With no company there is nothing to tell two ads with the same title apart: never the same job.
    job["dup_key"] = dup_key(job["title"], job.get("company") or job["key"])
    old = con.execute("SELECT key FROM jobs WHERE key=?", (job["key"],)).fetchone()
    if not old:
        for k, v in (("title_ok", 1), ("german_required", 0), ("german_level", 0), ("best_score", 0)):
            if job.get(k) is None:
                job[k] = v
    vals = [job.get(f) for f in FIELDS]
    if old:
        sets = ", ".join(f"{f}=COALESCE(?, {f})" for f in FIELDS)
        con.execute(f"UPDATE jobs SET {sets}, last_seen=?, missed=0, closed_at=NULL WHERE key=?",
                    (*vals, t, job["key"]))
        return False
    con.execute(f"INSERT INTO jobs (key, {', '.join(FIELDS)}, dup_key, first_seen, last_seen, last_checked)"
                f" VALUES (?, {', '.join('?' * len(FIELDS))}, ?, ?, ?, ?)",
                (job["key"], *vals, job["dup_key"], t, t, t))
    return True


def place_coords(con: sqlite3.Connection, place: str) -> tuple[float, float] | None:
    """Coordinates of a place name ("Baar ZG" or "Baar") taken from jobs of other sites."""
    town = re.sub(r"\s+[A-Z]{2}$", "", (place or "").strip())
    if not town:
        return None
    row = con.execute("SELECT lat, lon FROM jobs WHERE lat IS NOT NULL AND place IN (?, ?) LIMIT 1",
                      (town, place)).fetchone()
    return (row[0], row[1]) if row else None


def known(con: sqlite3.Connection, key: str) -> bool:
    return con.execute("SELECT 1 FROM jobs WHERE key=?", (key,)).fetchone() is not None


def close(con: sqlite3.Connection, key: str) -> None:
    con.execute("UPDATE jobs SET closed_at=?, last_checked=? WHERE key=? AND closed_at IS NULL",
                (now(), now(), key))


def mark_checked(con: sqlite3.Connection, key: str) -> None:
    con.execute("UPDATE jobs SET last_checked=?, missed=0 WHERE key=?", (now(), key))


def purge_closed(con: sqlite3.Connection, days: int) -> int:
    cur = con.execute("DELETE FROM jobs WHERE closed_at IS NOT NULL AND closed_at < "
                      "strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?) AND dup_key NOT IN "
                      "(SELECT dup_key FROM states WHERE state IN ('saved', 'applied'))", (f"-{int(days)} days",))
    return cur.rowcount


def set_run(con, source, **kw):
    con.execute("INSERT OR IGNORE INTO runs (source) VALUES (?)", (source,))
    for k, v in kw.items():
        con.execute(f"UPDATE runs SET {k}=? WHERE source=?", (v, source))
    con.commit()


def get_run(con, source) -> dict:
    row = con.execute("SELECT * FROM runs WHERE source=?", (source,)).fetchone()
    return dict(row) if row else {}


def set_state(con, dkey: str, state: str | None) -> None:
    if state in ("saved", "applied", "hidden"):
        con.execute("INSERT INTO states (dup_key, state, changed) VALUES (?, ?, ?) "
                    "ON CONFLICT(dup_key) DO UPDATE SET state=excluded.state, changed=excluded.changed",
                    (dkey, state, now()))
    else:
        con.execute("DELETE FROM states WHERE dup_key=?", (dkey,))
    con.commit()


KEEP_SCANS = 1000


def add_scan(con, source, started, full, manual, found, new, closed, error=None) -> None:
    con.execute("INSERT INTO scans (source, started, finished, full, manual, found, new, closed, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (source, started, now(), int(full), int(manual), found, new, closed, error))
    con.execute("DELETE FROM scans WHERE id <= (SELECT MAX(id) FROM scans) - ?", (KEEP_SCANS,))
    con.commit()


def get_meta(con, k: str) -> str | None:
    row = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row[0] if row else None


def set_meta(con, k: str, v: str | None) -> None:
    if v is None:
        con.execute("DELETE FROM meta WHERE k=?", (k,))
    else:
        con.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    con.commit()


def request_scan(con, source: str, full: bool) -> None:
    """Asked from the website; the scanner picks it up within a few seconds."""
    set_meta(con, f"scan_request:{source}", "full" if full else "quick")
