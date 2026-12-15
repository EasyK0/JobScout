"""The website: standard-library HTTP server, server-rendered pages.

It listens on 127.0.0.1 only. Caddy serves it at https://<WaBotEve address>/jobs/ and only
WaBotEve panel admins get in: their panel login cookie is checked against the panel's /api/me.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, db
from .match import load_groups
from .summary import summarize

PER_PAGE = 50
SESSION_DAYS = 30
TABS = [("new", "New"), ("open", "All open"), ("saved", "Saved"), ("applied", "Applied"),
        ("closed", "Closed"), ("hidden", "Hidden")]
SOURCE_NAMES = {"jobroom": "job-room", "jobsch": "jobs.ch", "jobup": "jobup.ch", "swissdevjobs": "swissdevjobs.ch", "indeed": "Indeed", "jooble": "Jooble", "adzuna": "Adzuna",
                "websearch": "LinkedIn + Indeed (search)"}
NEEDS_KEY = ("adzuna", "jooble", "websearch")


def e(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def link(url) -> str:
    """An escaped http(s) address for href; anything else (javascript:, data:...) becomes "#".
    The pages share the WaBotEve address, so a link from a job site must never run script there."""
    url = "" if url is None else str(url).strip()
    return e(url) if url.lower().startswith(("https://", "http://")) else "#"


# ---------------------------------------------------------------- password
def hash_password(pw: str, iterations: int = 300_000) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iterations)
    return f"pbkdf2${iterations}${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(got.hex(), h)
    except (ValueError, AttributeError):
        return False


# ---------------------------------------------------------------- WaBotEve admin check
WABOT_COOKIE = "wabot_session"
CACHE_SECONDS = 60


def wabot_access(panel_url: str, token: str, cache: dict, lock: threading.Lock) -> str:
    """'admin', 'user' (logged in, not admin) or 'none', asked from the WaBotEve panel's /api/me."""
    if not token:
        return "none"
    key = hashlib.sha256(token.encode()).hexdigest()
    with lock:
        hit = cache.get(key)
        if hit and hit[1] > time.time():
            return hit[0]
    req = urllib.request.Request(panel_url.rstrip("/") + "/api/me",
                                 headers={"Cookie": f"{WABOT_COOKIE}={token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            me = json.loads(r.read().decode())
        result = "admin" if me.get("admin") and not me.get("preview") else "user"
    except urllib.error.HTTPError:
        result = "none"
    except (urllib.error.URLError, TimeoutError, ValueError):
        return "none"     # panel down: no access, and no caching of that
    with lock:
        if len(cache) > 1000:
            cache.clear()
        cache[key] = (result, time.time() + CACHE_SECONDS)
    return result


# ---------------------------------------------------------------- queries
def list_jobs(con, f: dict, cfg: dict) -> tuple[list[dict], int]:
    where, args = [], []
    tab = f.get("tab", "new")
    if tab == "closed":
        where.append("j.closed_at IS NOT NULL")
    else:
        where.append("j.closed_at IS NULL")
    if tab in ("saved", "applied", "hidden"):
        where.append("s.state = ?")
        args.append(tab)
    elif tab in ("new", "open"):
        where.append("(s.state IS NULL OR s.state = 'saved')")
    if tab == "new":
        where.append("j.first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-2 days')")
    if f.get("km"):
        where.append("j.km IS NOT NULL AND j.km <= ?")
        args.append(float(f["km"]))
    if f.get("min"):
        where.append("j.best_score >= ?")
        args.append(int(f["min"]))
    if f.get("group"):
        where.append("j.best_group = ?")
        args.append(f["group"])
    if f.get("source"):
        where.append("j.source = ?")
        args.append(f["source"])
    if f.get("perm") in ("0", "1"):
        where.append("j.permanent = ?")
        args.append(int(f["perm"]))
    if f.get("days"):
        where.append("j.posted >= date('now', ?)")
        args.append(f"-{int(f['days'])} days")
    if not f.get("german"):
        where.append("j.german_required = 0")
    if not f.get("alltitles"):
        where.append("j.title_ok = 1")
    words = [w.strip() for w in (f.get("q") or "").split(",") if w.strip()]
    if words:
        where.append("(" + " OR ".join("(j.title LIKE ? OR j.description LIKE ?)" for _ in words) + ")")
        for w in words:
            args += [f"%{w}%", f"%{w}%"]
    for w in [w.strip() for w in (f.get("ex") or "").split(",") if w.strip()]:
        where.append("j.title NOT LIKE ?")
        args.append(f"%{w}%")
    sql_where = " AND ".join(where)
    order = {"score": "best_score DESC, posted DESC", "date": "posted DESC, best_score DESC",
             "km": "km IS NULL, km, best_score DESC"}.get(f.get("sort", "score"), "best_score DESC")
    base = (f"FROM jobs j LEFT JOIN states s ON s.dup_key = j.dup_key WHERE {sql_where}")
    total = con.execute(f"SELECT COUNT(DISTINCT j.dup_key) {base}", args).fetchone()[0]
    page = max(1, int(f.get("page") or 1))
    rows = con.execute(
        f"SELECT j.*, MAX(j.best_score) AS best_score, s.state AS state, "
        f"GROUP_CONCAT(DISTINCT j.source) AS sources, GROUP_CONCAT(j.url, ' ') AS urls "
        f"{base} GROUP BY j.dup_key ORDER BY {order} LIMIT ? OFFSET ?",
        (*args, PER_PAGE, (page - 1) * PER_PAGE)).fetchall()
    return [dict(r) for r in rows], total


# ---------------------------------------------------------------- page parts
CSS = """
:root{--bg:#0d0a0c;--card:#1a1215;--card2:#21171b;--line:rgba(255,255,255,.08);--line2:rgba(255,255,255,.15);
--row:rgba(255,255,255,.07);--text:#f2e9ea;--muted:#9a8a8d;--red:#c8323c;--red2:#8f2230;--amber:#f2a93b;--ok:#22c55e;
--blue:#4d9fff;--danger:#ef4444;--miss:#e8836f;--input:rgba(255,255,255,.04);--btn:#2a1a1f;--btn2:#38242a;
--glow:#2a1016;--sidebar:#120a0c;--shadow:0 10px 30px rgba(0,0,0,.25);--sw:208px;color-scheme:dark}
:root.light{--bg:#eef0f8;--card:#fff;--card2:#f6f7fc;--line:rgba(30,30,80,.1);--line2:rgba(30,30,80,.2);
--row:rgba(30,30,80,.08);--text:#141428;--muted:#6b6d88;--red:#4f46e5;--red2:#4338ca;--amber:#b45309;--ok:#16a34a;
--blue:#2563eb;--danger:#dc2626;--miss:#c2410c;--input:#fff;--btn:#e9eaf5;--btn2:#dcdef0;--glow:#e4e2f6;
--sidebar:#1b1d3d;--shadow:0 10px 30px rgba(20,20,60,.07);color-scheme:light}
*{box-sizing:border-box}
html{background:radial-gradient(1200px 700px at 80% -10%,var(--glow),transparent) fixed,
radial-gradient(900px 600px at -10% 110%,var(--glow),transparent) fixed,var(--bg)}
body{margin:0;color:var(--text);font:14px/1.45 "Segoe UI",system-ui,-apple-system,sans-serif;min-height:100vh}
a{color:var(--amber)}
/* Sidebar: the same menu as the WaBotEve panel */
#side{position:fixed;left:16px;top:16px;bottom:16px;width:var(--sw);z-index:15;display:flex;flex-direction:column;gap:2px;
padding:72px 12px 76px;border-radius:24px;background:var(--sidebar);overflow:hidden auto;scrollbar-width:none}
#side a{display:flex;align-items:center;gap:10px;padding:9px 10px;border-radius:12px;font-size:13px;color:#aab;text-decoration:none;white-space:nowrap}
#side i{width:20px;text-align:center;font-size:15px;font-style:normal;filter:grayscale(1) brightness(1.3)}
#side a:hover{color:#fff;background:rgba(255,255,255,.07)}#side a:hover i{filter:none}
#side a.on{background:var(--red);color:#fff}#side a.on i{filter:none}#side a.gap{margin-top:14px}
.homelink{position:fixed;left:28px;top:28px;z-index:16;display:flex;align-items:center;gap:10px;padding:4px 8px;
color:#fff;font-weight:700;font-size:15px;text-decoration:none;white-space:nowrap}
.logo{width:22px;height:20px;border:7px solid #fff;border-radius:12px;box-sizing:content-box;background:#fff}
.logo:after{content:"";display:block;width:22px;height:20px;background:var(--red);clip-path:polygon(50% 0,100% 100%,0 100%)}
#themeBtn{position:fixed;left:28px;bottom:28px;z-index:16;width:40px;height:40px;border-radius:50%;border:0;
background:rgba(255,255,255,.1);color:#fff;font-size:17px;cursor:pointer}
#dock{display:none}
header,.wrap{margin-left:calc(var(--sw) + 32px);max-width:1500px}
header{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;padding:16px 16px 8px 0}
.app{font-size:20px;font-weight:700;margin-right:4px}.app span{color:var(--red)}
nav.sub{display:flex;gap:4px;padding:4px;border-radius:99px;background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow)}
nav.sub a{color:var(--muted);padding:6px 14px;border-radius:99px;text-decoration:none;font-size:13px;white-space:nowrap}
nav.sub a:hover{color:var(--text)}nav.sub a.on{background:var(--red);color:#fff}
.status{margin-left:auto;font-size:12px;color:var(--muted);padding:6px 14px;border-radius:99px;background:var(--card);border:1px solid var(--line2)}
.wrap{padding:8px 16px 24px 0;display:flex;flex-wrap:wrap;gap:20px}
aside{flex:1 1 250px;max-width:290px;background:var(--card);border:1px solid var(--line);border-radius:20px;box-shadow:var(--shadow);
padding:18px;align-self:flex-start}
summary{font-weight:700;cursor:pointer}aside summary{list-style:none}aside summary::-webkit-details-marker{display:none}
aside label{display:block;font-size:12px;color:var(--muted);margin:14px 0 6px}
input[type=text],input[type=password],select{width:100%;background:var(--input);border:1px solid var(--line2);color:var(--text);
font:inherit;font-size:14px;padding:8px 12px;border-radius:12px}
input:focus,select:focus,button:focus-visible,a:focus-visible{outline:2px solid var(--red);outline-offset:1px}
aside .check{font-size:14px;color:var(--text);display:flex;gap:8px;align-items:center;margin:8px 0}
input[type=checkbox]{accent-color:var(--red)}
main{flex:999 1 560px;min-width:0;display:flex;flex-direction:column;gap:14px}
h1{margin:0;font-size:24px}.muted{color:var(--muted);font-size:14px}
.tabs{display:flex;gap:4px;flex-wrap:wrap}.tabs a{padding:6px 14px;border-radius:99px;text-decoration:none;color:var(--muted);font-size:13px;
border:1px solid var(--line)}.tabs a:hover{color:var(--text)}.tabs a.on{color:#fff;background:var(--red);border-color:var(--red)}
.job,.box{background:var(--card);border:1px solid var(--line);border-radius:20px;box-shadow:var(--shadow)}
.job{padding:18px 20px;display:flex;flex-wrap:wrap;gap:18px}
.job .l{flex:999 1 340px;min-width:0;display:flex;flex-direction:column;gap:7px}.job h2{margin:0;font-size:17px}
.job h2 a{color:var(--text);text-decoration:none}.job h2 a:hover{color:var(--red)}
.facts{font-size:14px;color:var(--muted)}.facts strong{color:var(--text)}
.cvbox{flex:1 1 230px;background:var(--card2);border:1px solid var(--line);border-radius:14px;padding:14px;font-size:12px;
display:flex;flex-direction:column;gap:6px}
.pct{font-size:24px;font-weight:700;color:var(--text)}.cvbox .pct{color:var(--red)}
.bar{height:6px;border-radius:3px;background:var(--row);overflow:hidden}.bar div{height:6px;border-radius:3px;background:var(--red)}
.tag{display:inline-block;font-size:11px;padding:2px 9px;border:1px solid var(--line2);border-radius:99px;color:var(--muted);margin-right:4px}
.new{color:var(--blue);border-color:var(--blue)}.open{color:var(--ok);border-color:var(--ok)}
.closed{color:var(--danger);border-color:var(--danger)}.de{color:var(--amber);border-color:var(--amber)}
.has{color:var(--ok)}.miss{color:var(--miss)}
.btns{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.btn{display:inline-block;font:inherit;font-size:13px;font-weight:600;padding:7px 16px;border:1px solid var(--line2);border-radius:99px;
background:var(--btn);color:var(--text);text-decoration:none;cursor:pointer}
.btn:hover{background:var(--btn2)}.btn.pri{background:var(--red);border-color:var(--red);color:#fff}.btn.pri:hover{background:var(--red2)}
.box{padding:18px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.kpis{grid-template-columns:repeat(auto-fill,minmax(200px,1fr))}
.kw{font-size:15px;font-weight:600;color:var(--text);margin:12px 0 6px}.box>.kw:first-child,.box>form+.kw{margin-top:0}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{text-align:left;padding:8px;border-bottom:1px solid var(--row)}
th{color:var(--muted);font-size:11px;font-weight:500}tr:last-child td{border-bottom:0}
pre{white-space:pre-wrap;font-family:inherit;font-size:14px;line-height:1.55}code{color:var(--amber)}
/* Icons only on narrow windows, like the panel */
@media (min-width:861px) and (max-width:1150px){:root{--sw:64px}#side{padding-left:8px;padding-right:8px}
#side a{font-size:0;justify-content:center;padding:10px 0}#side i{font-size:17px}.homelink{font-size:0;padding:4px 2px}}
@media (min-width:861px) and (max-height:820px){#side a{padding-top:6px;padding-bottom:6px}}
/* Phone: the panel's bottom bar instead of the sidebar */
@media (max-width:860px){#side,.homelink,#themeBtn{display:none}header,.wrap{margin-left:0}header{padding:12px 12px 4px}
.wrap{padding:8px 12px calc(90px + env(safe-area-inset-bottom))}aside{max-width:none;padding:14px 18px}
aside summary{list-style:revert}aside summary::-webkit-details-marker{display:revert}
.status{margin-left:0}nav.sub{overflow-x:auto;max-width:100%}
#dock{display:flex;position:fixed;left:10px;right:10px;bottom:10px;z-index:15;padding:6px;border-radius:22px;background:var(--sidebar);
margin-bottom:env(safe-area-inset-bottom)}
#dock a{flex:1;min-width:0;height:52px;border-radius:14px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;
color:#aab;font-size:9.5px;text-decoration:none;white-space:nowrap}#dock i{font-style:normal;font-size:20px;line-height:1}
#dock a.on{background:var(--red);color:#fff}.job{padding:14px}h1{font-size:20px}
.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.kpis .box{padding:14px}}
"""


# The WaBotEve panel's menu ("~/" = the panel, outside /jobs: see Handler._send).
PANEL_MENU = [("🏠", "Home", "~/"), ("📡", "Live", "~/#live"), ("🗺️", "Map", "~/#map"), ("💀", "Killboard", "~/#kills"),
              ("📋", "7.62 list", "~/#list762"), ("🏆", "Ranking", "~/#ranking"), ("📜", "History", "~/#history"),
              ("📊", "Statistics", "~/#intel"), ("💰", "Market", "~/#market"), ("🧠", "Skill plans", "~/#skillplans"),
              ("🤖", "Bot", "~/#bot"), ("⚙️", "Settings", "~/#settings"), ("💼", "Jobs", "/"), ("🖥️", "Ops", "~/ops/")]
PANEL_DOCK = [("📡", "Live", "~/#live"), ("🗺️", "Map", "~/#map"), ("💀", "Killboard", "~/#kills"),
              ("📋", "7.62 list", "~/#list762"), ("☰", "More", "~/")]


def page(title: str, body: str, active: str = "", status: str = "") -> bytes:
    side = "".join(f'<a href="{href}" title="{label}" class="{"on" if label == "Jobs" else "gap" if label == "Bot" else ""}">'
                   f'<i>{icon}</i>{label}</a>' for icon, label, href in PANEL_MENU)
    dock = "".join(f'<a href="{href}"><i>{icon}</i>{label}</a>' for icon, label, href in PANEL_DOCK)
    nav = "".join(f'<a href="{href}" class="{"on" if key == active else ""}">{label}</a>'
                  for key, href, label in (("jobs", "/", "Jobs"), ("cvs", "/cvs", "My CVs"),
                                           ("stats", "/stats", "Scans &amp; stats")))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)} · JobScout</title><style>{CSS}</style><script src="/app.js"></script></head><body>'
            f'<a class="homelink" href="~/" title="Home"><span class="logo"></span>Cartel Pochven</a>'
            f'<nav id="side" aria-label="Pages">{side}</nav>'
            '<button type="button" id="themeBtn" title="Light / dark" aria-label="Light / dark"></button>'
            f'<header><div class="app">Job<span>Scout</span></div><nav class="sub">{nav}</nav>'
            f'<div class="status">{status}</div></header>{body}<nav id="dock" aria-label="Pages">{dock}</nav></body></html>').encode()


def status_line(con) -> str:
    rows = con.execute("SELECT last_ok FROM runs ORDER BY last_ok DESC LIMIT 1").fetchone()
    n = con.execute("SELECT COUNT(DISTINCT dup_key) FROM jobs WHERE closed_at IS NULL").fetchone()[0]
    last = rows["last_ok"][11:16] + " UTC" if rows and rows["last_ok"] else "not yet"
    return f"{n} open jobs · last scan {e(last)}"


def in_short(j: dict) -> str:
    """English summary lines (summary.py) for a job card or page."""
    parts = summarize(j.get("title", ""), j.get("description") or "", bool(j.get("german_required")))
    return "".join(f'<div style="font-size:13px"><span class="muted">{k}:</span> {e(", ".join(v))}</div>'
                   for k, v in parts.items())


def translate_link(j: dict) -> str:
    text = f'{j.get("title", "")}\n\n{j.get("description") or ""}'[:1800]
    return ("https://translate.google.com/?sl=auto&tl=en&op=translate&"
            + urllib.parse.urlencode({"text": text}))


def job_card(j: dict, groups: dict, back: str) -> str:
    scores = json.loads(j.get("scores") or "{}")
    gid = j.get("best_group")
    g = groups.get(gid) if gid else None
    pct, hits, missing = scores.get(gid, [0, [], []]) if gid else (0, [], [])
    others = sorted(((v[0], k) for k, v in scores.items() if k != gid and v[0] > 0), reverse=True)[:3]
    oth = " · ".join(f"{e(groups[k]['name'] if k in groups else k)} {p}%" for p, k in others) or "none"
    badges = []
    if j.get("first_seen", "") >= time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 172800)):
        badges.append('<span class="tag new">NEW</span>')
    if j.get("closed_at"):
        badges.append(f'<span class="tag closed">Closed {e(j["closed_at"][:10])}</span>')
    else:
        badges.append(f'<span class="tag open">Open · checked {e((j.get("last_checked") or "")[:10])}</span>')
    if j.get("german_required"):
        badges.append(f'<span class="tag de" title="{e(j.get("german_note"))}">Good German asked</span>')
    if j.get("state"):
        badges.append(f'<span class="tag">{e(j["state"].capitalize())}</span>')
    src = " + ".join(SOURCE_NAMES.get(s, s) for s in (j.get("sources") or "").split(","))
    facts = " · ".join(x for x in (e(j.get("company")), e(j.get("place")),
                                   f"<strong>{j['km']:.0f} km</strong>" if j.get("km") is not None else "",
                                   e(j.get("workload")),
                                   {1: "permanent", 0: "temporary"}.get(j.get("permanent"), "")) if x)
    key = urllib.parse.quote(j["key"], safe="")
    dk = e(j["dup_key"])
    cv = ""
    if g:
        pdf = (f'<a class="btn" href="/cv/{urllib.parse.quote(g["pdf"])}">Download CV</a>' if g.get("pdf") else "")
        cv = (f'<div class="cvbox"><div style="display:flex;justify-content:space-between"><b>Best CV</b>'
              f'<span class="pct">{pct}%</span></div><div style="font-size:14px;font-weight:600">{e(g["name"])}</div>'
              f'<div class="bar"><div style="width:{pct}%"></div></div>'
              f'<div class="has"><b>Has:</b> {e(", ".join(hits[:10]))}</div>'
              f'<div class="miss"><b>Missing:</b> {e(", ".join(missing))}</div>'
              f'<div class="muted" style="font-size:12px">Other CVs: {oth}</div>{pdf}</div>')
    else:
        cv = '<div class="cvbox"><b>No CV group matches</b><span class="muted">No keywords from groups.json found.</span></div>'
    actions = "".join(
        f'<form method="post" action="/state" style="display:inline"><input type="hidden" name="k" value="{dk}">'
        f'<input type="hidden" name="s" value="{s}"><input type="hidden" name="back" value="{e(back)}">'
        f'<button class="btn">{label}</button></form>'
        for s, label in (("saved", "Save"), ("applied", "Mark applied"), ("hidden", "Hide"), ("", "Reset"))
        if s != j.get("state") and (s or j.get("state")))
    return (f'<article class="job" data-dk="{dk}"><div class="l"><div>{"".join(badges)}<span class="muted" style="font-size:12px">'
            f'Posted {e(j.get("posted"))}</span></div><h2><a href="/job/{key}">{e(j["title"])}</a></h2>'
            f'<div class="facts">{facts}</div>{in_short(j)}<div><span class="tag">{e(src)}</span></div>'
            f'<div class="btns"><a class="btn pri" href="{link(j.get("url"))}" target="_blank" rel="noopener">Open offer</a>'
            f'<a class="btn" href="/job/{key}">Details</a>{actions}</div></div>{cv}</article>')


def jobs_page(con, cfg, groups, f: dict, back: str) -> bytes:
    jobs, total = list_jobs(con, f, cfg)
    tab = f.get("tab", "new")

    def link(**kw):
        q = {k: v for k, v in f.items() if v and k != "page"}
        q.update(kw)
        return "/?" + urllib.parse.urlencode({k: v for k, v in q.items() if v})

    tabs = "".join(f'<a class="{"on" if t == tab else ""}" href="{e(link(tab=t))}">{label}</a>' for t, label in TABS)
    gopts = "".join(f'<option value="{e(k)}" {"selected" if f.get("group") == k else ""}>{e(g["name"])}</option>'
                    for k, g in groups.items())
    sopts = "".join(f'<option value="{k}" {"selected" if f.get("source") == k else ""}>{v}</option>'
                    for k, v in SOURCE_NAMES.items())

    def sel(name, opts, cur):
        return "".join(f'<option value="{v}" {"selected" if cur == v else ""}>{label}</option>' for v, label in opts)

    filters = (
        f'<aside><details id="filters" open><summary>Filters</summary><form method="get" action="/">'
        f'<input type="hidden" name="tab" value="{e(tab)}">'
        f'<label for="km">Max distance from {e(cfg["center"]["name"])} (km)</label>'
        f'<input type="text" id="km" name="km" inputmode="numeric" value="{e(f.get("km", ""))}" placeholder="{cfg["radius_km"]}">'
        f'<label for="q">Keywords (comma separated)</label><input type="text" id="q" name="q" value="{e(f.get("q"))}">'
        f'<label for="ex">Exclude in title</label><input type="text" id="ex" name="ex" value="{e(f.get("ex"))}">'
        f'<label for="group">CV group</label><select id="group" name="group"><option value="">All groups</option>{gopts}</select>'
        f'<label for="min">Min. CV match %</label><input type="text" id="min" name="min" inputmode="numeric" value="{e(f.get("min", ""))}">'
        f'<label for="perm">Contract</label><select id="perm" name="perm">{sel("perm", [("", "Any"), ("1", "Permanent"), ("0", "Temporary")], f.get("perm", ""))}</select>'
        f'<label for="days">Posted within</label><select id="days" name="days">{sel("days", [("", "Any time"), ("1", "1 day"), ("3", "3 days"), ("7", "7 days"), ("14", "14 days"), ("30", "30 days")], f.get("days", ""))}</select>'
        f'<label for="source">Source</label><select id="source" name="source"><option value="">All</option>{sopts}</select>'
        f'<label for="sort">Sort</label><select id="sort" name="sort">{sel("sort", [("score", "Best CV match"), ("date", "Newest"), ("km", "Nearest")], f.get("sort", "score"))}</select>'
        f'<label class="check"><input type="checkbox" name="german" value="1" {"checked" if f.get("german") else ""}> Show jobs asking for good German</label>'
        f'<label class="check"><input type="checkbox" name="alltitles" value="1" {"checked" if f.get("alltitles") else ""}> Ignore title filters (senior, lead...)</label>'
        f'<div class="btns" style="margin-top:12px"><button class="btn pri">Apply</button><a class="btn" href="/?tab={e(tab)}">Clear</a></div>'
        f'</form></details></aside>')
    cards = "".join(job_card(j, groups, back) for j in jobs) or '<div class="box muted">No jobs match these filters yet.</div>'
    pg = int(f.get("page") or 1)
    more = ""
    if total > pg * PER_PAGE:
        more = f'<a class="btn" href="{e(link(page=str(pg + 1)))}">Next {PER_PAGE}</a>'
    if pg > 1:
        more = f'<a class="btn" href="{e(link(page=str(pg - 1)))}">Previous</a> ' + more
    body = (f'<div class="wrap">{filters}<main><div style="display:flex;gap:12px;align-items:baseline;flex-wrap:wrap">'
            f'<h1>Jobs around {e(cfg["center"]["name"])}</h1><span class="muted">{total} jobs</span></div>'
            f'<div class="tabs">{tabs}</div>{live_box(False)}{cards}<div class="btns">{more}</div></main></div>')
    return page("Jobs", body, "jobs", status_line(con))


def job_page(con, groups, key: str) -> bytes | None:
    j = con.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()
    if not j:
        return None
    j = dict(j)
    same = con.execute("SELECT source, url, closed_at FROM jobs WHERE dup_key=?", (j["dup_key"],)).fetchall()
    scores = json.loads(j.get("scores") or "{}")
    rows = "".join(f'<tr><td>{e(groups[k]["name"] if k in groups else k)}</td><td><b>{v[0]}%</b></td>'
                   f'<td class="has">{e(", ".join(v[1]))}</td><td class="miss">{e(", ".join(v[2]))}</td></tr>'
                   for k, v in sorted(scores.items(), key=lambda kv: -kv[1][0]))
    links = "".join(f'<li><a href="{link(s["url"])}" target="_blank" rel="noopener">{e(SOURCE_NAMES.get(s["source"], s["source"]))}</a>'
                    f'{" (closed)" if s["closed_at"] else ""}</li>' for s in same)
    german = (f'<p class="tag de">Good German asked: {e(j["german_note"])}</p>' if j["german_required"] else "")
    body = (f'<div class="wrap"><main><a href="javascript:history.back()">Back</a><h1>{e(j["title"])}</h1>'
            f'<div class="muted">{e(j["company"])} · {e(j["place"])} · '
            f'{"" if j["km"] is None else str(round(j["km"])) + " km · "}{e(j["workload"])} · posted {e(j["posted"])}'
            f'{" · ends " + e(j["end_date"]) if j["end_date"] else ""}</div>{german}'
            f'<div class="box"><b>In short (English)</b>{in_short(j) or "<div class=muted>Nothing recognised.</div>"}'
            f'<div class="btns" style="margin-top:10px"><a class="btn" href="{e(translate_link(j))}" target="_blank" '
            f'rel="noopener noreferrer" data-copy-ad>Read the whole ad in English (Google Translate)</a></div>'
            f'<div class="muted" style="font-size:12px;margin-top:6px">The ad text is copied too: if the Translate '
            f'app opens empty on a phone, just paste it there.</div></div>'
            f'<div class="box"><b>Found on</b><ul>{links}</ul></div>'
            f'<div class="box"><b>CV groups</b><table><tr><th>Group</th><th>Match</th><th>Has</th><th>Missing</th></tr>{rows}</table></div>'
            f'<div class="box"><b>Job ad</b><pre id="ad">{e(j["description"])}</pre></div></main></div>')
    return page(j["title"], body, "jobs", status_line(con))


def cvs_page(con, cfg, groups) -> bytes:
    counts = dict(con.execute("SELECT best_group, COUNT(DISTINCT dup_key) FROM jobs WHERE closed_at IS NULL "
                              "AND title_ok=1 AND german_required=0 GROUP BY best_group").fetchall())
    cards = "".join(
        f'<section class="box"><h2 style="margin:0 0 6px;font-size:18px">{e(g["name"])}</h2>'
        f'<div class="muted">Best CV for <b>{counts.get(k, 0)}</b> open jobs · <a href="/?tab=open&amp;group={e(k)}">show them</a></div>'
        f'<p class="kw">Title keywords</p><div style="font-size:13px">{e(" · ".join(g["title_keywords"]))}</div>'
        f'<p class="kw">Description keywords</p><div style="font-size:13px">{e(" · ".join(x.strip() for x in g["desc_keywords"]))}</div>'
        f'<div class="btns" style="margin-top:12px">'
        + (f'<a class="btn pri" href="/cv/{urllib.parse.quote(g["pdf"])}">Download PDF</a>' if g.get("pdf") else '<span class="muted">No PDF found</span>')
        + '</div></section>' for k, g in groups.items())
    if not groups:
        cards = (f'<div class="box">No CV groups yet. Put cvbot\'s groups.json and the CV PDFs in '
                 f'<code>{e(cfg["cv_dir"])}</code> (the CV upload .bat does this).</div>')
    body = (f'<div class="wrap"><main><h1>My CVs</h1><div class="muted">Your CV groups from cvbot (groups.json). '
            f'Every job is scored against each group: a title keyword is 10 points, a description keyword 2. '
            f'To change keywords, edit groups.json in INFO and upload it again.</div><div class="grid">{cards}</div></main></div>')
    return page("My CVs", body, "cvs", status_line(con))


def progress_json(con) -> bytes:
    """What the live box polls: the running scans (see scanner.Ctx.report) and the queued ones."""
    scans = [json.loads(r[0]) for r in con.execute("SELECT v FROM meta WHERE k LIKE 'progress:%' ORDER BY k")]
    queued = [n for n in SOURCE_NAMES if db.get_meta(con, f"scan_request:{n}")]
    return json.dumps({"scans": scans, "queued": queued}).encode()


def live_box(reload_when_done: bool) -> str:
    """A box that shows the running scan, refreshed every 2 seconds by live.js (a file, so a strict CSP allows it)."""
    return (f'<div id="live" class="box" hidden data-reload="{int(reload_when_done)}" '
            f'data-names="{e(json.dumps(SOURCE_NAMES))}"></div><script src="/live.js"></script>')


APP_JS = rb"""// Light or dark look, shared with the WaBotEve panel (same key in this browser). This file is
// loaded in <head>, so the page never flashes in the wrong colours.
const THEME_KEY = "wabot.theme";
function applyTheme() {
  let light = false;
  try { light = localStorage.getItem(THEME_KEY) === "light"; } catch (err) { /* private window */ }
  document.documentElement.classList.toggle("light", light);
  const button = document.getElementById("themeBtn");
  if (button) button.textContent = light ? "\u263e" : "\u2600";
}
applyTheme();
document.addEventListener("DOMContentLoaded", () => {
  applyTheme();
  // On a phone the filters start folded, so the jobs come first.
  const filters = document.getElementById("filters");
  if (filters && matchMedia("(max-width: 860px)").matches) filters.open = false;
});
document.addEventListener("click", (ev) => {
  if (!ev.target.closest("#themeBtn")) return;
  const light = document.documentElement.classList.contains("light");
  try { localStorage.setItem(THEME_KEY, light ? "dark" : "light"); } catch (err) { /* private window */ }
  applyTheme();
});

// Buttons that change something are sent in the background, so the page keeps its scroll position.
document.addEventListener("submit", async (ev) => {
  const form = ev.target, path = new URL(form.action).pathname;
  if (!/\/(state|scan)$/.test(path)) return;
  ev.preventDefault();
  try {
    const r = await fetch(form.action, {method: "POST", body: new URLSearchParams(new FormData(form))});
    if (!r.ok) throw new Error(r.status);
    if (path.endsWith("/scan")) {
      if (!form.closest("td")) return location.reload();       // Scan all: show every queued site
      form.closest("td").innerHTML = '<span class="tag">scan queued</span>';
      return;
    }
    const doc = new DOMParser().parseFromString(await r.text(), "text/html");
    const card = form.closest("article.job"), dk = card.dataset.dk;
    const fresh = [...doc.querySelectorAll("article.job")].find((a) => a.dataset.dk === dk);
    if (fresh) card.replaceWith(fresh); else card.remove();     // e.g. hidden: gone from this list
    for (const sel of [".tabs", "header .status"]) {
      const a = document.querySelector(sel), b = doc.querySelector(sel);
      if (a && b) a.replaceWith(b);
    }
  } catch (err) {
    form.submit();                                              // fall back to the normal page load
  }
});

// Phones open translate.google.com links in the Translate app, which drops the text from the link.
// So the ad is also put on the clipboard, ready to paste there.
document.addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-copy-ad]");
  if (!a) return;
  const ad = document.getElementById("ad"), title = document.querySelector("main h1");
  const text = (title ? title.textContent + "\n\n" : "") + (ad ? ad.textContent : "");
  const t = document.createElement("textarea");
  t.value = text; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
  document.body.appendChild(t); t.select(); t.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (err) { /* use the clipboard API below */ }
  t.remove();
  if (!ok && navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
});
"""


LIVE_JS = rb"""(function () {
  const box = document.getElementById("live");
  const names = JSON.parse(box.dataset.names), reload = box.dataset.reload === "1";
  const name = n => names[n] || n;
  const bar = p => `<div class="bar" style="margin:6px 0"><div style="width:${p}%"></div></div>`;
  function one(s) {
    const min = Math.max(0, Math.round((Date.now() - Date.parse(s.started)) / 60000));
    let pct = null, line;
    if (s.phase === "check") {
      pct = s.to_check ? Math.round(100 * s.checked / s.to_check) : 100;
      line = `checking if older jobs are still open: <b>${s.checked}</b> of ${s.to_check}, <b>${s.closed}</b> closed`;
    } else {
      if (s.total) pct = Math.min(100, Math.round(100 * s.seen / s.total));
      line = `reading: <b>${s.seen}</b>${s.total ? " of " + s.total : ""} jobs, <b>${s.new}</b> new`;
    }
    return `<div style="margin:8px 0"><b>${name(s.source)}</b> (${s.kind}) \u00b7 ${min} min \u00b7 `
      + `${s.requests} requests \u00b7 ${line}${pct === null ? "" : bar(pct)}</div>`;
  }
  let was = false;
  async function tick() {
    try {
      const r = await (await fetch("progress", {cache: "no-store"})).json();
      const queued = r.queued.length ? `<div class="muted">Starting soon: ${r.queued.map(name).join(", ")}</div>` : "";
      if (r.scans.length || queued) {
        was = true; box.hidden = false;
        box.innerHTML = (r.scans.length ? `<span class="tag open">Scanning now: ${r.scans.length}</span>` : "")
          + r.scans.map(one).join("") + queued;
      } else {
        box.hidden = true;
        if (was && reload) location.reload();
      }
    } catch (err) { /* try again next tick */ }
    setTimeout(tick, 2000);
  }
  tick();
})();
"""


def _bar(value: int, top: int) -> str:
    w = 0 if not top else max(2, round(value * 100 / top)) if value else 0
    return f'<div class="bar" style="min-width:80px"><div style="width:{w}%"></div></div>'


def stats_page(con, cfg, groups) -> bytes:
    # per source
    rows = ""
    for name, label in SOURCE_NAMES.items():
        r = db.get_run(con, name)
        src = cfg["sources"].get(name, {})
        n = con.execute(
            "SELECT COUNT(*), SUM(closed_at IS NULL), SUM(closed_at IS NOT NULL), "
            "SUM(first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-1 day')), "
            "SUM(first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-7 days')), "
            "SUM(closed_at IS NULL AND title_ok=1 AND german_required=0 AND best_score>0) "
            "FROM jobs WHERE source=?", (name,)).fetchone()
        asked = db.get_meta(con, f"scan_request:{name}")
        btns = (f'<span class="tag">{e(asked)} scan queued</span>' if asked else
                f'<form method="post" action="/scan" style="display:inline"><input type="hidden" name="source" value="{name}">'
                f'<button class="btn pri">Scan now</button></form>'
                + (f' <form method="post" action="/scan" style="display:inline"><input type="hidden" name="source" value="{name}">'
                   f'<input type="hidden" name="full" value="1"><button class="btn">Full scan</button></form>'
                   if src.get("full_every_h") else ""))
        no_key = name in NEEDS_KEY and not (src.get("api_key") or src.get("app_id"))
        state = "off (no key)" if no_key else ("on" if src.get("enabled") else "off")
        when = "on button only" if src.get("button_only") else f'every {src.get("every_min", "-")} min'
        rows += (f'<tr><td><b>{label}</b><br><span class="muted" style="font-size:12px">{state} · {when}</span></td><td>{n[1] or 0}</td><td>{n[5] or 0}</td>'
                 f'<td>{n[3] or 0} / {n[4] or 0}</td><td>{n[2] or 0}</td>'
                 f'<td>{e((r.get("last_ok") or "-")[:16].replace("T", " "))}</td>'
                 f'<td class="miss">{e(r.get("last_error") or "")}</td><td>{btns}</td></tr>')
    scan_all = ('<form method="post" action="/scan" style="display:inline;float:right"><input type="hidden" name="source" '
                'value="all"><button class="btn pri">Scan all</button></form>')
    per_source = (f'<div class="box" style="overflow-x:auto">{scan_all}<p class="kw" style="margin-top:0">Per site</p><table>'
                  f'<tr><th>Site</th><th>Open</th><th>Fit you</th><th>New 24 h / 7 d</th><th>Closed</th>'
                  f'<th>Last OK scan (UTC)</th><th>Last error</th><th></th></tr>{rows}</table>'
                  f'<p class="muted" style="font-size:12px">"Fit you": open, passes the title filters, no good German asked, '
                  f'at least one CV group matches. A scan you start runs within a few seconds; a full job-room scan takes '
                  f'about 15 minutes.</p></div>')

    # totals
    t = con.execute("SELECT COUNT(DISTINCT dup_key), "
                    "COUNT(DISTINCT CASE WHEN german_required=1 THEN dup_key END), "
                    "COUNT(DISTINCT CASE WHEN title_ok=1 AND german_required=0 AND best_score>0 THEN dup_key END), "
                    "COUNT(DISTINCT CASE WHEN first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-1 day') THEN dup_key END), "
                    "COUNT(*) - COUNT(DISTINCT dup_key) "
                    "FROM jobs WHERE closed_at IS NULL").fetchone()
    tiles = "".join(f'<div class="box"><div class="muted" style="font-size:12px">{label}</div>'
                    f'<div class="pct">{v or 0}</div></div>'
                    for label, v in (("Open jobs (one per job, all sites)", t[0]), ("Fit you", t[2]),
                                     ("New in the last 24 h", t[3]), ("Ask for good German", t[1]),
                                     ("Same job found on 2+ sites", t[4])))
    totals = f'<div class="grid kpis">{tiles}</div>'

    # per CV group
    g_rows = con.execute("SELECT best_group, COUNT(DISTINCT dup_key), ROUND(AVG(best_score)) FROM jobs "
                         "WHERE closed_at IS NULL AND title_ok=1 AND german_required=0 AND best_group IS NOT NULL "
                         "GROUP BY best_group ORDER BY 2 DESC").fetchall()
    top = max((r[1] for r in g_rows), default=0)
    groups_html = "".join(f'<tr><td><a href="/?tab=open&amp;group={e(r[0])}">{e(groups.get(r[0], {}).get("name", r[0]))}</a></td>'
                          f'<td>{r[1]}</td><td>{_bar(r[1], top)}</td><td>{int(r[2] or 0)}%</td></tr>' for r in g_rows)
    per_group = (f'<div class="box"><p class="kw" style="margin-top:0">Open jobs that fit you, by best CV group</p>'
                 f'<table><tr><th>CV group</th><th>Jobs</th><th></th><th>Avg. match</th></tr>'
                 f'{groups_html or "<tr><td colspan=4 class=muted>No jobs yet.</td></tr>"}</table></div>')

    # new jobs per day, per site (last 14 days)
    days = con.execute("SELECT substr(first_seen,1,10) d, source, COUNT(*) FROM jobs "
                       "WHERE first_seen >= strftime('%Y-%m-%dT%H:%M:%SZ','now','-14 days') GROUP BY d, source").fetchall()
    by_day: dict[str, dict[str, int]] = {}
    for d, src, c in days:
        by_day.setdefault(d, {})[src] = c
    dtop = max((sum(v.values()) for v in by_day.values()), default=0)
    day_rows = "".join(f'<tr><td>{d}</td>' + "".join(f'<td>{v.get(k, 0)}</td>' for k in SOURCE_NAMES)
                       + f'<td>{_bar(sum(v.values()), dtop)}</td></tr>' for d, v in sorted(by_day.items(), reverse=True))
    per_day = (f'<div class="box" style="overflow-x:auto"><p class="kw" style="margin-top:0">New jobs per day (14 days)</p>'
               f'<table><tr><th>Day</th>{"".join(f"<th>{v}</th>" for v in SOURCE_NAMES.values())}<th></th></tr>'
               f'{day_rows or "<tr><td class=muted>Nothing yet.</td></tr>"}</table></div>')

    # companies and places
    comp = con.execute("SELECT TRIM(company), COUNT(DISTINCT dup_key) FROM jobs WHERE closed_at IS NULL AND title_ok=1 "
                       "AND german_required=0 AND best_score>0 AND TRIM(company)<>'' GROUP BY TRIM(company) ORDER BY 2 DESC LIMIT 12").fetchall()
    places = con.execute("SELECT place, COUNT(DISTINCT dup_key), ROUND(MIN(km)) FROM jobs WHERE closed_at IS NULL AND title_ok=1 "
                         "AND german_required=0 AND best_score>0 AND place<>'' GROUP BY place ORDER BY 2 DESC LIMIT 12").fetchall()
    comp_html = "".join(f'<tr><td><a href="/?tab=open&amp;q={e(urllib.parse.quote(r[0]))}">{e(r[0])}</a></td><td>{r[1]}</td></tr>'
                        for r in comp)
    place_html = "".join(f'<tr><td>{e(r[0])}</td><td>{"" if r[2] is None else int(r[2])} km</td><td>{r[1]}</td></tr>'
                         for r in places)
    lists = (f'<div class="grid"><div class="box"><p class="kw" style="margin-top:0">Most jobs that fit you: companies</p>'
             f'<table><tr><th>Company</th><th>Jobs</th></tr>{comp_html}</table></div>'
             f'<div class="box"><p class="kw" style="margin-top:0">... and places</p>'
             f'<table><tr><th>Place</th><th>From Zug</th><th>Jobs</th></tr>{place_html}</table></div></div>')

    # scan history
    hist = con.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 30").fetchall()
    hist_html = "".join(
        f'<tr><td>{e(h["started"][5:16].replace("T", " "))}</td><td>{SOURCE_NAMES.get(h["source"], e(h["source"]))}</td>'
        f'<td>{"full" if h["full"] else "quick"}{" · by you" if h["manual"] else ""}</td>'
        f'<td>{_dur(h["started"], h["finished"])}</td><td>{h["found"]}</td><td>{h["new"]}</td><td>{h["closed"]}</td>'
        f'<td class="miss">{e(h["error"] or "")}</td></tr>' for h in hist)
    history = (f'<div class="box" style="overflow-x:auto"><p class="kw" style="margin-top:0">Last 30 scans (UTC)</p>'
               f'<table><tr><th>Start</th><th>Site</th><th>Kind</th><th>Time</th><th>Read</th><th>New</th>'
               f'<th>Closed</th><th>Error</th></tr>{hist_html or "<tr><td class=muted>No scans yet.</td></tr>"}</table></div>')

    body = (f'<div class="wrap"><main><h1>Scans and stats</h1>{live_box(True)}{totals}{per_source}{per_group}{per_day}'
            f'{lists}{history}<div class="muted">JobScout {__version__}. LinkedIn and Indeed come later '
            f'through alert e-mails.</div></main></div>')
    return page("Stats", body, "stats", status_line(con))


def _dur(a: str | None, b: str | None) -> str:
    try:
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        sec = int(time.mktime(time.strptime(b, fmt)) - time.mktime(time.strptime(a, fmt)))
    except (TypeError, ValueError):
        return "-"
    return f"{sec // 60} min {sec % 60} s" if sec >= 60 else f"{sec} s"


def login_page(msg: str = "") -> bytes:
    body = (f'<div class="wrap"><main style="max-width:380px"><h1>Sign in</h1>'
            f'<form method="post" action="/login" class="box"><label for="pw" style="font-size:13px;font-weight:600">Password</label>'
            f'<input id="pw" type="password" name="pw" autofocus style="margin:8px 0 12px">'
            f'<button class="btn pri">Sign in</button><p class="miss">{e(msg)}</p></form></main></div>')
    return page("Sign in", body)


# ---------------------------------------------------------------- server
class App:
    def __init__(self, cfg: dict, con):
        self.cfg, self.con = cfg, con
        self.sessions: dict[str, float] = {}
        self.access_cache: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()
        self.base = cfg.get("base_path", "").rstrip("/")

    def groups(self) -> dict:
        return load_groups(self.cfg["cv_dir"]) if os.path.isdir(self.cfg["cv_dir"]) else {}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "JobScout"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body: bytes = b"", ctype="text/html; charset=utf-8", headers=None):
            if app.base and ctype.startswith("text/html"):
                b = app.base.encode()
                body = (body.replace(b'href="/', b'href="' + b + b"/").replace(b'action="/', b'action="' + b + b"/")
                        .replace(b'src="/', b'src="' + b + b"/"))
            if ctype.startswith("text/html"):
                body = body.replace(b'href="~/', b'href="/')      # links to the WaBotEve panel itself
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, to: str, headers=None, outside: bool = False):
            to = to if to.startswith("/") and not to.startswith("//") else "/"
            h = {"Location": to if outside else app.base + to}
            h.update(headers or {})
            self._send(303, b"", headers=h)

        def _cookie(self, name: str) -> str:
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == name:
                    return v
            return ""

        def _authed(self) -> bool:
            if app.cfg.get("auth") == "wabot":
                return wabot_access(app.cfg["wabot_panel"], self._cookie(WABOT_COOKIE),
                                    app.access_cache, app.lock) == "admin"
            if not app.cfg.get("password_hash"):
                return False
            tok = self._cookie("js")
            with app.lock:
                return app.sessions.get(tok, 0) > time.time()

        def _deny(self):
            if app.cfg.get("auth") == "wabot":
                if wabot_access(app.cfg["wabot_panel"], self._cookie(WABOT_COOKIE),
                                app.access_cache, app.lock) == "user":
                    return self._send(403, page("Admins only", '<div class="wrap"><main><h1>Admins only</h1>'
                                                '<p>Only WaBotEve panel admins can open this page.</p></main></div>'))
                return self._redirect("/", outside=True)      # WaBotEve login page
            return self._redirect("/login")

        def _form(self) -> dict:
            n = min(int(self.headers.get("Content-Length") or 0), 10000)
            return dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/login" and app.cfg.get("auth") != "wabot":
                return self._send(200, login_page())
            if not self._authed():
                return self._deny()
            f = dict(urllib.parse.parse_qsl(url.query))
            with app.lock:
                con = app.con
                try:
                    if url.path == "/":
                        return self._send(200, jobs_page(con, app.cfg, app.groups(), f, self.path))
                    if url.path.startswith("/job/"):
                        body = job_page(con, app.groups(), urllib.parse.unquote(url.path[5:]))
                        return self._send(200, body) if body else self._send(404, page("Not found", "<p>Not found</p>"))
                    if url.path == "/cvs":
                        return self._send(200, cvs_page(con, app.cfg, app.groups()))
                    if url.path == "/app.js":
                        return self._send(200, APP_JS, "text/javascript; charset=utf-8")
                    if url.path == "/live.js":
                        return self._send(200, LIVE_JS, "text/javascript; charset=utf-8")
                    if url.path == "/progress":
                        return self._send(200, progress_json(con), "application/json", {"Cache-Control": "no-store"})
                    if url.path in ("/stats", "/sources"):
                        return self._send(200, stats_page(con, app.cfg, app.groups()))
                except (ValueError, TypeError):
                    return self._send(400, page("Bad filter", '<div class="wrap">A filter value is not a number.</div>'))
            if url.path.startswith("/cv/"):
                name = os.path.basename(urllib.parse.unquote(url.path[4:]))
                path = os.path.join(app.cfg["cv_dir"], name)
                if name.lower().endswith(".pdf") and os.path.isfile(path):
                    with open(path, "rb") as fh:
                        return self._send(200, fh.read(), "application/pdf",
                                          {"Content-Disposition": f'attachment; filename="{name}"'})
            self._send(404, page("Not found", '<div class="wrap">Not found</div>'))

        def do_POST(self):
            url = urllib.parse.urlsplit(self.path)
            form = self._form()
            if url.path == "/login" and app.cfg.get("auth") != "wabot":
                if check_password(form.get("pw", ""), app.cfg.get("password_hash", "")):
                    tok = secrets.token_urlsafe(32)
                    with app.lock:
                        app.sessions[tok] = time.time() + SESSION_DAYS * 86400
                    return self._redirect("/", {"Set-Cookie": f"js={tok}; Path=/; HttpOnly; Secure; SameSite=Strict; "
                                                              f"Max-Age={SESSION_DAYS * 86400}"})
                time.sleep(1.5)
                return self._send(401, login_page("Wrong password."))
            if not self._authed():
                return self._deny()
            if url.path == "/scan":
                src = form.get("source", "")
                names = [n for n in SOURCE_NAMES if app.cfg["sources"].get(n, {}).get("enabled")] if src == "all" else [src]
                with app.lock:
                    for n in names:
                        if n in SOURCE_NAMES:
                            db.request_scan(app.con, n, form.get("full") == "1")
                return self._redirect("/stats")
            if url.path == "/state":
                with app.lock:
                    db.set_state(app.con, form.get("k", ""), form.get("s") or None)
                return self._redirect(form.get("back") or "/")
            self._send(404, b"")

    return Handler


def serve(cfg: dict, con) -> ThreadingHTTPServer:
    app = App(cfg, con)
    srv = ThreadingHTTPServer((cfg["listen_host"], int(cfg["listen_port"])), make_handler(app))
    return srv
