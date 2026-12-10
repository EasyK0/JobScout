# Changelog

## [0.2.1] - 2026-12-10
- Dark theme matching the WaBotEve panel (Cartel // Pochven colours).

## [0.2.0] - 2026-12-10
- The website moves to https://<WaBotEve address>/jobs/ behind WaBotEve's Caddy; Tailscale is no longer used.
- Only WaBotEve panel admins can open it (their panel login is checked through the panel's /api/me).
- Own password login kept as an option ("auth": "password"); its cookie is now Secure.

## [0.1.0] - 2026-12-10
- First version: job-room.ch, jobs.ch and Adzuna sources, SQLite storage, duplicate merging across sites.
- Freshness: full job-room listing every 6 h, direct checks for jobs that went missing, closed jobs kept 30 days.
- CV matching with cvbot's 8 groups (groups.json): title keyword 10 points, description keyword 2, shown as %.
- German-required check (cvbot rules plus job-room/jobs.ch language fields).
- Website (standard library only): jobs list with filters and tabs, job details, My CVs, Sources; one password.
- install.sh for Debian 13 (own user, service, Tailscale-only port 8790) and Windows .bat helpers.
