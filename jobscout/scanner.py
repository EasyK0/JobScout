"""The 24/7 loop: run each source when it is due, store and score jobs, recheck the ones that went missing."""
from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime, timedelta

from . import db
from .geo import km
from .match import evaluate, load_groups, title_passes
from .net import Http
from .sources import ALL

log = logging.getLogger("jobscout.scan")
MISSED_BEFORE_CHECK = 2        # full listings in a row without a job before it gets a direct check
STALE_DAYS = 1                 # open jobs not seen for this long get a direct check (sources without full listing)
CHECKS_PER_RUN = 60
NO_DETAIL_CLOSE_DAYS = 4       # sources without a detail API: not seen this long = closed


class Ctx:
    def __init__(self, cfg: dict, con, http: Http, groups: dict):
        self.cfg, self.con, self.http, self.groups = cfg, con, http, groups
        self.lock = threading.Lock()
        self.complete = False
        self.total: int | None = None     # jobs the listing holds, when the source knows it
        self.progress: dict = {}

    def report(self, **changes) -> None:
        """Live scan progress for the website (meta 'progress', JSON)."""
        self.progress.update(changes, requests=getattr(self.http, "count", 0) - self.progress.get("_req0", 0))
        with self.lock:
            db.set_meta(self.con, f"progress:{self.progress['source']}", json.dumps(self.progress))

    def known(self, key: str) -> bool:
        with self.lock:
            return db.known(self.con, key)


def _ago(stamp: str | None, **delta) -> bool:
    if not stamp:
        return True
    t = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return datetime.now(UTC) - t >= timedelta(**delta)


def store(ctx: Ctx, source: str, jobs: list[dict]) -> int:
    c = ctx.cfg["center"]
    new = 0
    with ctx.lock:
        for j in jobs:
            j["source"] = source
            if j.get("lat") is None and (xy := db.place_coords(ctx.con, j.get("place", ""))):
                j["lat"], j["lon"] = xy
                if km(c["lat"], c["lon"], *xy) > ctx.cfg["radius_km"]:
                    continue                  # site without coordinates: outside the radius
            j["km"] = km(c["lat"], c["lon"], j.get("lat"), j.get("lon"))
            j["german_level"] = int(bool(j.pop("german_level_required", False)))
            j["title_ok"] = int(title_passes(j["title"], ctx.cfg))
            if "description" in j:
                evaluate(j, ctx.groups, bool(j["german_level"]))
            j.pop("apply_url", None)
            new += db.upsert(ctx.con, j)
        ctx.con.commit()
    return new


def run_source(ctx: Ctx, name: str, full: bool, manual: bool = False) -> None:
    mod = ALL[name]
    started = db.now()
    seen: set[str] = set()
    new = 0
    error = None
    ctx.complete, ctx.total = False, None
    ctx.progress = {"source": name, "kind": "full" if full else "quick", "started": started, "phase": "list",
                    "_req0": getattr(ctx.http, "count", 0), "seen": 0, "new": 0, "checked": 0, "to_check": 0,
                    "closed": 0}
    ctx.report()
    try:
        for batch in mod.scan(ctx, full):
            new += store(ctx, name, batch)
            seen.update(j["key"] for j in batch)
            ctx.report(seen=len(seen), new=new, total=ctx.total)
        complete = ctx.complete
        if complete:
            with ctx.lock:
                rows = ctx.con.execute("SELECT key FROM jobs WHERE source=? AND closed_at IS NULL",
                                       (name,)).fetchall()
                for r in rows:
                    if r["key"] not in seen:
                        ctx.con.execute("UPDATE jobs SET missed=missed+1 WHERE key=?", (r["key"],))
                ctx.con.commit()
        fields = {"last_run": started, "last_ok": db.now(), "last_error": None, "found": len(seen)}
        if full:
            fields["last_full"] = started
        db.set_run(ctx.con, name, **fields)
        log.info("%s: %d jobs, %d new%s", name, len(seen), new, " (full listing)" if complete else "")
    except Exception as e:  # noqa: BLE001  one broken source must never stop the others
        log.warning("%s failed: %s: %s", name, e.__class__.__name__, str(e)[:200])
        error = f"{e.__class__.__name__}: {str(e)[:200]}"
        db.set_run(ctx.con, name, last_run=started, last_error=error)
    closed = recheck(ctx, name)
    with ctx.lock:
        db.add_scan(ctx.con, name, started, full, manual, len(seen), new, closed, error)
        db.set_meta(ctx.con, f"progress:{name}", None)


def recheck(ctx: Ctx, name: str) -> int:
    """Direct checks of jobs that went missing or were not seen for a while. Returns how many closed."""
    mod = ALL[name]
    closed = 0
    with ctx.lock:
        rows = ctx.con.execute(
            "SELECT key, missed, last_seen, last_checked FROM jobs WHERE source=? AND closed_at IS NULL "
            "AND (missed >= ? OR last_checked < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)) "
            "ORDER BY missed DESC, last_checked LIMIT ?",
            (name, MISSED_BEFORE_CHECK, f"-{STALE_DAYS} days", CHECKS_PER_RUN)).fetchall()
    if ctx.progress:
        ctx.report(phase="check", to_check=len(rows))
    for i, r in enumerate(rows, 1):
        if ctx.progress and i % 5 == 0:
            ctx.report(checked=i, closed=closed)
        if r["missed"] < MISSED_BEFORE_CHECK and not _ago(r["last_seen"], days=STALE_DAYS):
            with ctx.lock:
                db.mark_checked(ctx.con, r["key"])
                ctx.con.commit()
            continue
        try:
            state = mod.check(ctx, r["key"].split(":", 1)[1])
        except Exception as e:  # noqa: BLE001  a failed check just waits for the next run
            log.info("check %s failed: %s", r["key"], e)
            continue
        with ctx.lock:
            if state is False or (state is None and _ago(r["last_seen"], days=NO_DETAIL_CLOSE_DAYS)):
                db.close(ctx.con, r["key"])
                closed += 1
            else:
                db.mark_checked(ctx.con, r["key"])
            ctx.con.commit()
    return closed


def due(ctx: Ctx, name: str) -> tuple[bool, bool, bool]:
    """(run now, full listing, asked from the website)"""
    src = ctx.cfg["sources"].get(name, {})
    with ctx.lock:
        asked = db.get_meta(ctx.con, f"scan_request:{name}")
        if asked:
            db.set_meta(ctx.con, f"scan_request:{name}", None)
            return True, asked == "full", True
    if not src.get("enabled") or src.get("button_only"):
        return False, False, False
    run = db.get_run(ctx.con, name)
    full_h = src.get("full_every_h")
    full = bool(full_h) and _ago(run.get("last_full"), hours=full_h)
    # A failed full scan waits too, or it would hit the site again every few seconds.
    return _ago(run.get("last_run"), minutes=src.get("every_min", 60)), full, False


def source_loop(ctx: Ctx, name: str, stop: threading.Event) -> None:
    while not stop.is_set():
        want, full, manual = due(ctx, name)
        if want:
            run_source(ctx, name, full, manual)
        stop.wait(10)


def loop(cfg: dict, con, stop: threading.Event | None = None) -> None:
    """Every site in its own thread with its own database connection, so sites scan side by side.
    They share one Http, which keeps the pause between two requests to the same site."""
    stop = stop or threading.Event()
    http, groups = Http(cfg.get("request_delay_s", 5.0), cfg.get("host_delay_s")), load_groups(cfg["cv_dir"])
    log.info("scanner started, %d CV groups, sources: %s", len(groups),
             ", ".join(n for n in ALL if cfg["sources"].get(n, {}).get("enabled")))
    con.execute("DELETE FROM meta WHERE k LIKE 'progress:%'")   # left over from a restart mid-scan
    con.commit()
    for name in ALL:
        ctx = Ctx(cfg, db.connect(cfg["data_dir"]), http, groups)
        threading.Thread(target=source_loop, args=(ctx, name, stop), name=f"scan-{name}", daemon=True).start()
    while not stop.is_set():
        db.purge_closed(con, cfg.get("keep_closed_days", 30))
        con.commit()
        stop.wait(600)


def rescore(cfg: dict, con) -> int:
    """Score every stored job again, for example after groups.json changed."""
    groups = load_groups(cfg["cv_dir"])
    rows = con.execute("SELECT key, title, description, german_level FROM jobs").fetchall()
    for r in rows:
        j = evaluate({"title": r["title"], "description": r["description"] or ""}, groups, bool(r["german_level"]))
        con.execute("UPDATE jobs SET best_group=?, best_score=?, scores=?, german_required=?, german_note=?, "
                    "title_ok=? WHERE key=?", (j["best_group"], j["best_score"], j["scores"], j["german_required"],
                                               j["german_note"], int(title_passes(r["title"], cfg)), r["key"]))
    con.commit()
    return len(rows)

