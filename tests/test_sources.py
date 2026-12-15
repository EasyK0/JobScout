import json
import tempfile
import threading
import time
import unittest
from unittest import mock

from jobscout import config, db, scanner, web
from jobscout.net import Http, NoKey, NotFound
from jobscout.sources import careerjet, indeed, jobroom, jobsch, jooble, swissdevjobs, websearch
from jobscout.summary import summarize


def ad(i, age=0):
    return {"jobAdvertisement": {
        "id": f"id{i}", "age": age, "status": "PUBLISHED_PUBLIC", "publication": {},
        "jobContent": {"jobDescriptions": [{"languageIsoCode": "en", "title": f"IT Support {i}", "description": "x"}],
                       "company": {"name": "Firm"}, "employment": {}, "location": {}}}}


class Ctx:
    def __init__(self, http, days=60):
        self.cfg = config.load("/nonexistent.json")
        self.cfg["max_age_days"] = days
        self.http, self.complete, self.total = http, False, None

    def known(self, key):
        return False


class JobRoomSite:
    """Answers like job-room: date filter, oldest/newest first, 412 past the first 10,000 hits."""

    def __init__(self, ads):
        self.ads, self.pages = ads, []

    def json(self, url, data=None, headers=None):
        q = dict(p.split("=") for p in url.split("?")[1].split("&"))
        page, size = int(q["page"]), int(q["size"])
        if page >= jobroom.MAX_PAGES:
            raise AssertionError("412: past the result cap")
        self.pages.append(page)
        hits = sorted((a for a in self.ads if a["jobAdvertisement"]["age"] < data["onlineSince"]),
                      key=lambda a: a["jobAdvertisement"]["age"], reverse=q["sort"] == "date_asc")
        return hits[page * size:(page + 1) * size], {"X-Total-Count": str(len(hits))}


class JobRoomFullListingTest(unittest.TestCase):
    def test_reads_every_job_in_day_windows_without_passing_the_cap(self):
        site = JobRoomSite([ad(i, age=i % 60) for i in range(240)])
        with mock.patch.object(jobroom, "PAGE_SIZE", 10), mock.patch.object(jobroom, "MAX_PAGES", 5):
            ctx = Ctx(site)
            keys = [j["key"] for batch in jobroom.scan(ctx, True) for j in batch]
        self.assertEqual(len(keys), 240)
        self.assertEqual(len(set(keys)), 240)
        self.assertTrue(ctx.complete)
        self.assertEqual(ctx.total, 240)
        self.assertLess(max(site.pages), 5)

    def test_window_over_the_cap_is_not_a_complete_listing(self):
        site = JobRoomSite([ad(i, age=0) for i in range(80)])
        with mock.patch.object(jobroom, "PAGE_SIZE", 10), mock.patch.object(jobroom, "MAX_PAGES", 5):
            ctx = Ctx(site, days=7)
            list(jobroom.scan(ctx, True))
        self.assertFalse(ctx.complete)
        self.assertLess(max(site.pages), 5)


class OtherSourcesTest(unittest.TestCase):
    def test_jobup_keys_and_links(self):
        j = jobsch.parse({"job_id": "abc", "title": "Logistiker"}, "jobup")
        self.assertEqual(j["key"], "jobup:abc")
        self.assertEqual(j["url"], "https://www.jobup.ch/en/jobs/detail/abc/")

    def test_jooble_parse_and_off_without_key(self):
        j = jooble.parse({"id": 7, "title": "<b>IT</b> Support", "company": "X", "location": "Baar",
                          "snippet": "Tickets &amp; Windows", "link": "https://ch.jooble.org/desc/7",
                          "updated": "2026-12-09T10:00:00", "type": "Part-time"})
        self.assertEqual((j["key"], j["title"], j["posted"], j["workload"]),
                         ("jooble:7", "IT Support", "2026-12-09", "part-time"))
        self.assertIn("Tickets & Windows", j["description"])
        with self.assertRaises(NoKey):
            list(jooble.scan(Ctx(None), False))

    def test_websearch_keeps_only_job_ads(self):
        li = websearch.parse({"title": "Acme AG hiring IT Support Engineer in Zug, Switzerland | LinkedIn",
                              "url": "https://ch.linkedin.com/jobs/view/it-support-engineer-at-acme-4012345678",
                              "content": "Windows, tickets"})
        self.assertEqual((li["key"], li["title"], li["company"], li["place"]),
                         ("websearch:linkedin-4012345678", "IT Support Engineer", "Acme AG", "Zug"))
        ind = websearch.parse({"title": "Logistiker EFZ - Muster AG - Baar ZG - Indeed.com",
                               "url": "https://ch.indeed.com/viewjob?jk=abc123&from=x"})
        self.assertEqual((ind["key"], ind["title"], ind["company"], ind["place"]),
                         ("websearch:indeed-abc123", "Logistiker EFZ", "Muster AG", "Baar ZG"))
        self.assertIsNone(websearch.parse({"title": "IT jobs in Zug", "url": "https://ch.linkedin.com/jobs/it-jobs-zug"}))
        bei = websearch.parse({"title": "Account Executive bei RogerHR \u2014 Genf, Genf, Schweiz | LinkedIn Jobs",
                               "url": "https://ch.linkedin.com/jobs/view/account-executive-4099999999"})
        self.assertEqual((bei["title"], bei["company"], bei["place"]), ("Account Executive", "RogerHR", "Genf"))
        abroad = {"title": "Acme hiring IT Support in London, England, United Kingdom | LinkedIn",
                  "url": "https://uk.linkedin.com/jobs/view/it-support-4011111111"}
        self.assertIsNone(websearch.parse(abroad))
        self.assertIsNone(websearch.parse({**abroad, "title": "Acme hiring IT Support in Downey, CA | LinkedIn"}))
        with self.assertRaises(NoKey):
            list(websearch.scan(Ctx(None), False))

    def test_place_name_gives_coordinates_and_drops_far_jobs(self):
        cfg = config.load("/nonexistent.json")
        con = db.connect(tempfile.mkdtemp())
        db.upsert(con, {"key": "jobroom:1", "source": "jobroom", "title": "A", "place": "Baar", "lat": 47.19, "lon": 8.52})
        db.upsert(con, {"key": "jobroom:2", "source": "jobroom", "title": "B", "place": "Bern", "lat": 46.95, "lon": 7.44})
        ctx = scanner.Ctx(cfg, con, None, {})
        scanner.store(ctx, "jooble", [{"key": "jooble:1", "title": "C", "place": "Baar ZG"},
                                      {"key": "jooble:2", "title": "D", "place": "Bern BE"},
                                      {"key": "jooble:3", "title": "E", "place": "Nowhere"}])
        rows = {r["key"]: r["km"] for r in con.execute("SELECT key, km FROM jobs WHERE source='jooble'")}
        self.assertAlmostEqual(rows["jooble:1"], 2.9, delta=1)
        self.assertNotIn("jooble:2", rows)
        self.assertIsNone(rows["jooble:3"])


class FakeSite:
    """Answers json() and request() from a dict of URL prefix -> body; a missing URL is a 404."""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def _get(self, url):
        self.asked.append(url)
        for prefix, body in self.pages.items():
            if url.startswith(prefix):
                return body
        raise NotFound(url)

    def json(self, url, data=None, headers=None):
        return self._get(url), {}

    def request(self, url, data=None, headers=None, method=None):
        return self._get(url).encode(), {}


class NewSourcesTest(unittest.TestCase):
    def test_swissdevjobs_keeps_near_jobs_and_reads_text_once(self):
        near = {"jobUrl": "Acme-IT-Support", "name": "IT Support", "company": "Acme", "actualCity": "Baar",
                "latitude": 47.19, "longitude": 8.52, "activeFrom": "2026-12-01T10:00:00+01:00",
                "language": "English", "jobType": "Full-Time", "annualSalaryFrom": 80000, "annualSalaryTo": 95000}
        far = {**near, "jobUrl": "Acme-Geneva", "latitude": 46.2, "longitude": 6.14}
        german = {**near, "jobUrl": "Acme-DE", "language": "German"}
        page = ('<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>'
                '<script type="application/ld+json">{"@type": "JobPosting", "description": "<p>Tickets &amp; Windows</p>"}</script>')
        site = FakeSite({"https://swissdevjobs.ch/api/": [near, far, german, {**near, "jobUrl": "P", "isPaused": True}],
                         "https://swissdevjobs.ch/jobs/Acme-IT-Support": page})
        ctx = Ctx(site)
        ctx.known = lambda key: key == "swissdevjobs:Acme-DE"
        jobs = [j for b in swissdevjobs.scan(ctx, False) for j in b]
        self.assertEqual([j["key"] for j in jobs], ["swissdevjobs:Acme-IT-Support", "swissdevjobs:Acme-DE"])
        self.assertTrue(ctx.complete)
        self.assertEqual(jobs[0]["description"], "Salary: CHF 80'000-95'000 a year\n\nTickets & Windows")
        self.assertNotIn("description", jobs[1])                      # known job: page not read again
        self.assertEqual((jobs[0]["german_level_required"], jobs[1]["german_level_required"]), (False, True))
        self.assertEqual(jobs[0]["posted"], "2026-12-01")
        self.assertFalse(swissdevjobs.check(ctx, "Gone"))
        self.assertTrue(swissdevjobs.check(ctx, "Acme-IT-Support"))

    def test_indeed_reads_the_job_cards_json(self):
        card = {"jobkey": "b897", "displayTitle": "IT-Supporter", "company": "Talmatch", "jobLocationCity": "Baar",
                "jobLocationState": "ZG", "pubDate": 1796191200000, "snippet": "<ul><li>VIP support</li></ul>",
                "jobTypes": ["Teilzeit"]}
        page = ('<script>window.mosaic.providerData["mosaic-provider-jobcards"]='
                + json.dumps({"metaData": {"mosaicProviderJobCardsModel": {"results": [card, {"jobkey": "x", "expired": True}]}}})
                + ';window.mosaic.other={};</script>')
        site = FakeSite({"https://ch.indeed.com/jobs?": page})
        ctx = Ctx(site)
        ctx.cfg["keywords"] = ["IT support"]
        jobs = [j for b in indeed.scan(ctx, False) for j in b]
        self.assertEqual(len(site.asked), 1)                           # under 10 cards: no next page
        j = jobs[0]
        self.assertEqual((j["key"], j["title"], j["place"], j["url"], j["workload"]),
                         ("indeed:b897", "IT-Supporter", "Baar ZG", "https://ch.indeed.com/viewjob?jk=b897", "part-time"))
        self.assertIn("VIP support", j["description"])
        self.assertEqual(len(jobs), 1)
        with self.assertRaises(ValueError):
            indeed.cards("<html>Bitte bestätigen Sie, dass Sie ein Mensch sind</html>")

    def test_careerjet_parse_and_off_without_key(self):
        d = {"title": "IT Support", "company": "Acme", "date": "Wed, 09 Dec 2026 19:13:43 GMT",
             "description": "Tickets", "locations": "Zug, Zug", "salary": "Fr.70000 - 80000",
             "url": "https://jobviewtrack.com/v2/abc"}
        j = careerjet.parse(d)
        self.assertEqual((j["place"], j["posted"], j["url"]), ("Zug", "2026-12-09", "https://jobviewtrack.com/v2/abc"))
        self.assertTrue(j["description"].startswith("Salary: Fr.70000"))
        self.assertEqual(j["key"], careerjet.parse({**d, "url": "https://jobviewtrack.com/v2/other"})["key"])
        with self.assertRaises(NoKey):
            list(careerjet.scan(Ctx(None), False))

    def test_careerjet_sends_key_and_ip(self):
        seen = {}

        class Site:
            def json(self, url, data=None, headers=None):
                seen.update(url=url, auth=headers["Authorization"])
                return {"type": "JOBS", "pages": 1, "jobs": [{"title": "A", "url": "u"}]}, {}

        ctx = Ctx(Site())
        ctx.cfg["keywords"] = ["helpdesk"]
        ctx.cfg["sources"]["careerjet"].update(api_key="k", user_ip="1.2.3.4")
        self.assertEqual(len([j for b in careerjet.scan(ctx, False) for j in b]), 1)
        self.assertIn("user_ip=1.2.3.4", seen["url"])
        self.assertEqual(seen["auth"], "Basic azo=")


class SummaryTest(unittest.TestCase):
    def test_german_ad_in_short_english(self):
        s = summarize("Logistiker EFZ 100%", "Ihre Aufgaben: Wareneingang und Kommissionierung, Inventur. "
                      "Ihr Profil: abgeschlossene Lehre, 2 Jahre Berufserfahrung, Deutsch B2, Schichtarbeit. "
                      "Festanstellung. Pensionskasse und Weiterentwicklung.")
        self.assertEqual(s["Tasks"], ["order picking", "goods receiving", "stocktaking"])
        self.assertEqual(s["Must have"][:2], ["German B2", "2+ years experience"])
        self.assertEqual(s["Work"], ["shift work", "permanent"])
        self.assertNotIn("programming", s["Tasks"])

    def test_translate_link_carries_the_text(self):
        self.assertIn("text=Lager%0A%0AKommissionierung", web.translate_link({"title": "Lager", "description": "Kommissionierung"}))

    def test_translate_link_also_copies_the_ad(self):
        # Phone Translate apps drop the text from the link, so app.js copies the ad (pre#ad) on click.
        self.assertIn(b"a[data-copy-ad]", web.APP_JS)
        self.assertIn(b'getElementById("ad")', web.APP_JS)


class ProgressTest(unittest.TestCase):
    def test_live_progress_is_written_and_cleared(self):
        con = db.connect(tempfile.mkdtemp())
        ctx = scanner.Ctx(config.load("/nonexistent.json"), con, None, {})
        ctx.progress = {"source": "jobroom", "seen": 0}
        ctx.report(seen=12, new=3)
        p = json.loads(web.progress_json(con))
        self.assertEqual((p["scans"][0]["seen"], p["scans"][0]["new"], p["queued"]), (12, 3, []))
        db.request_scan(con, "jobup", False)
        db.set_meta(con, "progress:jobroom", None)
        self.assertEqual(json.loads(web.progress_json(con)), {"scans": [], "queued": ["jobup"]})

    def test_two_sites_wait_side_by_side_not_one_after_another(self):
        http = Http(0.5)
        t = time.monotonic()
        threads = [threading.Thread(target=http._wait, args=(h,)) for h in ("a", "b", "a", "b")]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertLess(time.monotonic() - t, 0.9)       # one pause per host, not three in a row


if __name__ == "__main__":
    unittest.main()
