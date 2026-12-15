# JobScout

Private job finder for Zug and 40 km around it. It runs 24/7 on the VPS next to WaBotEve:

- scans job sites (job-room.ch, jobs.ch, jobup.ch, swissdevjobs.ch, Indeed; Jooble, Adzuna and Careerjet when their free keys are set), all at the same time but slowly (one request per site every 5 s),
- rechecks whether each offer is still open and marks closed ones,
- scores every job against the 8 CV groups from cvbot (`INFO/kariera/cv-zurych/groups.json`)
  and shows the best CV with the keywords it has and misses,
- flags jobs that ask for good German (same rules as cvbot),
- one website at `https://<WaBotEve address>/jobs/`, only for WaBotEve panel admins, with filters and Save / Applied / Hide.

Only the Python standard library is used (Python 3.11+, Debian 13 has 3.13).

## Screenshots

All screenshots use made-up jobs, companies and CV groups.

![Jobs page with filters and the best CV for each job](docs/jobs.png)

| Scans and stats | My CVs |
|---|---|
| ![Scans and stats page](docs/stats.png) | ![CV groups page](docs/cvs.png) |

![Short walk through the jobs, CV and stats pages](docs/demo.gif)

## Install / update on the server

From Windows: put `install.sh`, `JobScout-src.zip` and (first time) `jobscout-cv.zip` in
`Desktop\jobscout-vps` with a `server.txt` holding the server address, and double-click `JOBSCOUT_INSTALL.bat`.

What it creates: user `jobscout`, code in `/opt/jobscout`, settings in `/etc/jobscout/config.json`,
data in `/var/lib/jobscout` (database + `cv/`), service `jobscout` (300 MB memory cap, low priority)
on 127.0.0.1:8790, and `/etc/caddy/wabot-site.d/jobscout.caddy`, which WaBotEve's Caddy site loads
through one `import` line in its site block. Access: the browser's WaBotEve panel login is checked
against the panel's `/api/me`; only admins get in (`"auth": "password"` in config switches to JobScout's
own password instead). If a WaBotEve update rewrites the Caddyfile without that line, run the
JobScout installer again.

## Commands on the server

```
jobscout-cli stats                 # jobs per source
jobscout-cli scan-once jobroom     # run one source now
jobscout-cli rescore               # after groups.json changed
jobscout-cli set-password          # only for "auth": "password"
jobscout-cli set-key adzuna ID KEY # free API keys, switch the site on (or JOBSCOUT_KEYS.bat)
jobscout-cli set-key jooble KEY
jobscout-cli set-key careerjet KEY
jobscout-cli set-key websearch KEY # Tavily key for LinkedIn + Indeed
journalctl -u jobscout -f          # live log
```

## Settings (`/etc/jobscout/config.json`)

Anything not in the file uses the default in `jobscout/config.py`: centre and `radius_km`,
`keywords` and title filters (as in cvbot's config.json), `sources` (on/off, how often),
`request_delay_s` (pause between requests to one site), Adzuna `app_id` / `app_key`, Jooble and websearch (Tavily) `api_key`
(easiest with `jobscout-cli set-key` or JOBSCOUT_KEYS.bat).

## Sources

| Source | How | Freshness |
|---|---|---|
| job-room.ch | the JSON search its website uses, radius search around Zug; also carries most agency ads (Adecco, Manpower, Gi Group, Randstad) | full listing every 6 h; a job missing twice is checked directly |
| jobs.ch | its public JSON search with cvbot's keywords per region, filtered by coordinates | jobs not seen for a day are checked directly (`is_active`) |
| jobup.ch | same search as jobs.ch (same company) | as jobs.ch |
| Jooble | official API, free key (its own pages answer a server with 403); coordinates from the place name | not seen for 4 days = closed |
| Adzuna | official API, free key | not seen for 4 days = closed |
| swissdevjobs.ch | its list API (all Swiss IT jobs with coordinates in one request), full text once per new job from the job page; mostly English ads with salary; its "language" field marks German jobs | full listing every 6 h; a missing job is checked directly |
| Indeed (ch.indeed.com) | its search page, which carries the job cards as JSON; one search per keyword, last 3 days (14 days once a day), 15 s between requests. Indeed may block a server address: then only this site fails | not seen for 4 days = closed |
| Careerjet | official API v4, free publisher key (careerjet.ch/partners); collects ads from many Swiss sites. Its website shows a browser check, so only the API works | not seen for 4 days = closed |
| LinkedIn + Indeed | Tavily search API (free key, 1000 searches a month, no card): one search per keyword, only when you press Scan now / Scan all; only the search result (title, link, snippet) is kept, their pages are never opened | not seen for 4 days = closed |

One job-room search serves only its first 10,000 hits (page 100 of 100 answers HTTP 412), so the
full listing reads the last 60 days in 7-day windows, each oldest first.

jobs.ch's terms forbid bots; it is read slowly anyway (owner's decision). Manpower, Gi Group and
Adecco are not read on their own sites: job-room already has their ads, Gi Group's robots.txt
forbids search pages and Manpower's search runs through a blocked /api/. Jooble's own pages answer servers with 403.

## Tests

```
python -m unittest
ruff check .
```
