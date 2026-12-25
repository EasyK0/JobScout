# Changelog

## [Unreleased]
- README and code comments about the job sites reworded. No change in the program.

## [0.8.1] - 2026-12-22
- A full scan that failed was started again every 10 seconds; it now waits for the site's normal turn.
- Saved and Applied jobs stay on their tabs when the ad closes, asks for good German or fails the title
  filters, and they are never deleted after 30 days.
- "No German required", "German is not a must" and similar no longer mark an ad as asking for German.
- The keyword search also looks at the company name, so the company links on the stats page find the jobs.
- Ads without a company name are no longer joined into one job because their titles are the same.
- A CV with letters such as "Ł" in its file name can be downloaded.
- "asap" in an ad is no longer read as SAP, and "...praktiker" jobs are no longer hidden as internships.
  Run `python -m jobscout rescore` once to correct the jobs already stored.

## [0.8.0] - 2026-12-15
More sources, for more English ads around Zug:
- swissdevjobs.ch: Swiss IT jobs, mostly in English, with salary (put on top of the ad text). One
  request lists every job; the full text is read once per new job. Jobs it marks as German are flagged.
- Indeed (ch.indeed.com) read directly: one search per keyword around Zug, newest first, 15 s between
  requests. If Indeed blocks the server, only this site shows an error; the Tavily search stays.
- Careerjet is left out: its free API is only for sites that show its ads to job seekers.
- English Forum (englishforum.ch) was asked for too, but the forum has closed, so there is nothing to read.

## [0.7.5] - 2026-12-15
- Job links ("Open offer", "Found on") are used only when they are http(s) addresses; anything else
  becomes "#". The pages are served on the WaBotEve address, so a link from a job site must never run
  script there.
- No more SyntaxWarning for the live scan script on Python 3.12+ (raw bytes string).
- `pip install .` works: only the `jobscout` package is installed, not the `windows/` folder.

## [0.7.4] - 2026-12-12
Fixes found on 400 real ads:
- German check: "von Vorteil / is a plus" now counts only in the part of the sentence that names
  German, so "gute Deutschkenntnisse ... Englisch von Vorteil" and "fluent in German, French is a plus"
  are marked as German asked; "native German speaker" too. "Deutschland", "Deutschschweiz", "Deutsche
  Post" and "German-speaking Switzerland" no longer count. The note shows the right line.
- CV match: short keywords (zoll, erp, sap, crm) must be whole words ("Zollner" was customs work).
- Interns, Praktikum/Praktikant, Werkstudent, CEO/CFO/CTO/Chief are always left out by title.
- "Must have": a company's age ("mit fast 80 Jahren Erfahrung") is no longer years of experience;
  payroll ("Abrechnung") is not invoicing.
- The installer scores all stored jobs again, so the fixes apply to old ads too.

## [0.7.3] - 2026-12-11
- LinkedIn + Indeed search: only Swiss LinkedIn ads are kept (it also found London, US and German
  ads), the search asks for Switzerland, and titles like "X bei Acme — Zug, Zug, Schweiz | LinkedIn Jobs"
  are split into title, company and place.

## [0.7.2] - 2026-12-11
- Scan now on a site that needs a free key (LinkedIn + Indeed search, Jooble, Adzuna) and has none
  no longer ends silently with 0 jobs: the Scans page shows "no API key set, run JOBSCOUT_KEYS.bat".
- README screenshots and a short GIF of the website (made-up demo data, `docs/`).

## [0.7.1] - 2026-12-11
- LinkedIn + Indeed search runs only when you press Scan now or Scan all, never on a timer
  (`button_only`). Each press uses one search per keyword of the free 1000 a month.

## [0.7.0] - 2026-12-11
- LinkedIn and Indeed ads through the Tavily search API (free key, 1000 searches a month, no card).
  One search per keyword a day for both sites; only the search result (title, company, place, link,
  short snippet) is kept, the sites themselves are never opened. Off until the key is set
  (`jobscout-cli set-key websearch KEY` or JOBSCOUT_KEYS.bat).

## [0.6.1] - 2026-12-11
- "Scan all" button on the Scans page: queues a quick scan of every site that is switched on.

## [0.6.0] - 2026-12-11
- Fix: Jooble always failed with "HTTP Error 403: Forbidden". Its search pages are behind Cloudflare,
  which turns servers away, so Jooble is read again through its official API with a free key
  (jooble.org/api/about). Without a key it stays off and the Scans page says "off (no key)".
- JOBSCOUT_KEYS.bat asks for the Jooble key too (any line can be left empty).

## [0.5.2] - 2026-12-11
- Fix: on a phone "Read the whole ad in English" opened the Google Translate app with no text, because
  the app ignores the text in the link. The button now also copies the ad to the clipboard, so it can
  be pasted in the app (a short note under the button says so). On a computer the link works as before.

## [0.5.1] - 2026-12-10
- Save, Mark applied, Hide, Reset and the Scan buttons no longer reload the page: they are sent in
  the background, so the page stays where it was (a hidden job just disappears from the list).

## [0.5.0] - 2026-12-10
- "In short (English)" on every job: tasks, must-haves (German level, years of experience, licences,
  other languages, permits) and work conditions, found with an English word list in the ad, no
  translation service. The job page adds a "Read the whole ad in English" Google Translate link.
- Jooble is read from its own search pages (no API key), on by default for Zug, Luzern and Zürich,
  one request every 15 s because Jooble blocks fast readers (`host_delay_s`).
- Jobs without coordinates get them from the same place name on other sites; ones outside the
  radius are dropped.
- JOBSCOUT_KEYS.bat now only saves the Adzuna keys.

## [0.4.0] - 2026-12-10
- Fix: full job-room scans failed with "HTTP Error 412" at page 100. job-room serves only the first
  10,000 hits of one search, so the full listing now reads the last 60 days in 7-day windows, each
  oldest first; quick scans stop at the limit too.
- Live scan box on Jobs and Scans & stats: site, minutes, requests, jobs read / new, a progress bar
  (full job-room scans know the total), then the "still open?" checks and how many closed.
  Refreshes every 2 seconds; the stats page reloads when the scan ends.
- New sites: jobup.ch (same search as jobs.ch, on) and Jooble (official API, off until a free key is set).
- `jobscout-cli set-key SOURCE KEY..` and JOBSCOUT_KEYS.bat to save Jooble / Adzuna keys.
- jobs.ch is stored per region, so its progress moves during the scan.
- All sites scan at the same time (one thread per site, own database connection); each site still
  gets only one request every 5 seconds (was 3), so no site is hit harder than before.

## [0.3.1] - 2026-12-10
- Everything in English: CV group names come from the English CV headline, .bat files renamed and translated
  (JOBSCOUT_INSTALL.bat, JOBSCOUT_CHECK.bat).

## [0.3.0] - 2026-12-10
- "Scans & stats" page: per site (open, fit you, new 24 h / 7 d, closed, last scan, errors), totals,
  open jobs per CV group, new jobs per day per site, top companies and places, last 30 scans.
- "Scan now" and "Full scan" buttons; the scanner picks the request up within 10 seconds.
- Every scan is logged (read, new, closed, time, started by you or on schedule).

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
