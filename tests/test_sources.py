import json
import tempfile
import threading
import time
import unittest
from unittest import mock

from jobscout import config, db, scanner, web
from jobscout.net import Http
from jobscout.sources import jobroom, jobsch, jooble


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
        self.assertEqual(list(jooble.scan(Ctx(None), False)), [])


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
