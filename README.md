# JobScout

Private job finder for Zug and 40 km around it. It runs 24/7 on the VPS next to WaBotEve:

- scans job sites (job-room.ch, jobs.ch, Adzuna when a key is set), slowly and politely,
- rechecks whether each offer is still open and marks closed ones,
- scores every job against the 8 CV groups from cvbot (`INFO/kariera/cv-zurych/groups.json`)
  and shows the best CV with the keywords it has and misses,
- flags jobs that ask for good German (same rules as cvbot),
- one website at `https://<WaBotEve address>/jobs/`, only for WaBotEve panel admins, with filters and Save / Applied / Hide.

Only the Python standard library is used (Python 3.11+, Debian 13 has 3.13).

## Install / update on the server

From Windows: put `install.sh`, `JobScout-src.zip` and (first time) `jobscout-cv.zip` in
`Desktop\jobscout-vps` and double-click `JOBSCOUT_INSTALUJ.bat`.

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
journalctl -u jobscout -f          # live log
```

## Settings (`/etc/jobscout/config.json`)

Anything not in the file uses the default in `jobscout/config.py`: centre and `radius_km`,
`keywords` and title filters (as in cvbot's config.json), `sources` (on/off, how often),
`request_delay_s` (pause between requests to one site), Adzuna `app_id` / `app_key`.

## Sources

| Source | How | Freshness |
|---|---|---|
| job-room.ch | the JSON search its website uses, radius search around Zug; also carries most agency ads (Adecco, Manpower, Gi Group, Randstad) | full listing every 6 h; a job missing twice is checked directly |
| jobs.ch | its public JSON search with cvbot's keywords per region, filtered by coordinates | jobs not seen for a day are checked directly (`is_active`) |
| Adzuna | official API, free key | not seen for 4 days = closed |

jobs.ch's terms forbid bots; it is read slowly anyway (owner's decision). LinkedIn, Indeed and
jobup are planned through job-alert e-mails.

## Tests

```
python -m unittest
ruff check .
```
