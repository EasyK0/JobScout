import tempfile
import unittest

from jobscout import config, db, scanner
from jobscout.net import NotFound
from tests.test_core import cv_dir


def ad(i, title="IT Supporter"):
    return {"jobAdvertisement": {
        "id": f"id{i}", "status": "PUBLISHED_PUBLIC", "publication": {"startDate": "2026-12-10"},
        "jobContent": {"jobDescriptions": [{"languageIsoCode": "en", "title": f"{title} {i}",
                                            "description": "Tickets, Windows, English only."}],
                       "company": {"name": f"Firm {i}"}, "employment": {},
                       "location": {"city": "Baar", "coordinates": {"lat": "47.19", "lon": "8.52"}}}}}


class FakeHttp:
    def __init__(self):
        self.listing = [ad(1), ad(2)]
        self.gone = set()

    def json(self, url, data=None, headers=None):
        if "_search" in url:
            return self.listing, {}
        job_id = url.rsplit("/", 1)[1]
        if job_id in self.gone:
            raise NotFound(url)
        return {"status": "PUBLISHED_PUBLIC", "publication": {}}, {}


class ScannerTest(unittest.TestCase):
    def test_full_listing_closes_missing_job_after_check(self):
        cfg = config.load("/nonexistent.json")
        cfg["cv_dir"] = cv_dir()
        con = db.connect(tempfile.mkdtemp())
        http = FakeHttp()
        from jobscout.match import load_groups
        ctx = scanner.Ctx(cfg, con, http, load_groups(cfg["cv_dir"]))
        scanner.run_source(ctx, "jobroom", full=True)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL").fetchone()[0], 2)
        row = con.execute("SELECT * FROM jobs WHERE key='jobroom:id1'").fetchone()
        self.assertEqual(row["best_group"], "it_support")
        self.assertAlmostEqual(row["km"], 2.9, delta=1)

        http.listing = [ad(2)]
        http.gone = {"id1"}
        scanner.run_source(ctx, "jobroom", full=True)    # missed once: no check yet
        self.assertIsNone(con.execute("SELECT closed_at FROM jobs WHERE key='jobroom:id1'").fetchone()[0])
        scanner.run_source(ctx, "jobroom", full=True)    # missed twice: checked, 404, closed
        self.assertIsNotNone(con.execute("SELECT closed_at FROM jobs WHERE key='jobroom:id1'").fetchone()[0])
        self.assertIsNone(con.execute("SELECT closed_at FROM jobs WHERE key='jobroom:id2'").fetchone()[0])

        http.listing = [ad(1), ad(2)]                    # back in the listing: open again
        scanner.run_source(ctx, "jobroom", full=False)
        self.assertIsNone(con.execute("SELECT closed_at FROM jobs WHERE key='jobroom:id1'").fetchone()[0])


if __name__ == "__main__":
    unittest.main()


class ManualScanTest(unittest.TestCase):
    def test_scan_now_runs_and_is_logged(self):
        from jobscout import web
        from jobscout.match import load_groups
        cfg = config.load("/nonexistent.json")
        cfg["cv_dir"] = cv_dir()
        cfg["sources"]["jobroom"]["enabled"] = False      # off, but "Scan now" still runs it
        con = db.connect(tempfile.mkdtemp())
        ctx = scanner.Ctx(cfg, con, FakeHttp(), load_groups(cfg["cv_dir"]))
        self.assertEqual(scanner.due(ctx, "jobroom"), (False, False, False))
        db.request_scan(con, "jobroom", full=True)
        self.assertIn(b"scan queued", web.stats_page(con, cfg, {}))
        want, full, manual = scanner.due(ctx, "jobroom")
        self.assertEqual((want, full, manual), (True, True, True))
        self.assertIsNone(db.get_meta(con, "scan_request:jobroom"))
        scanner.run_source(ctx, "jobroom", full, manual)
        row = con.execute("SELECT * FROM scans").fetchone()
        self.assertEqual((row["found"], row["new"], row["full"], row["manual"]), (2, 2, 1, 1))
        self.assertIsNone(db.get_meta(con, "scanning"))
        html = web.stats_page(con, cfg, load_groups(cfg["cv_dir"]))
        self.assertIn(b"by you", html)
        self.assertIn(b"Firm 1", html)

    def test_websearch_runs_only_from_a_button(self):
        cfg = config.load("/nonexistent.json")
        cfg["sources"]["websearch"].update(enabled=True, api_key="k")
        con = db.connect(tempfile.mkdtemp())
        ctx = scanner.Ctx(cfg, con, FakeHttp(), {})
        self.assertEqual(scanner.due(ctx, "websearch"), (False, False, False))
        db.request_scan(con, "websearch", full=False)
        self.assertEqual(scanner.due(ctx, "websearch"), (True, False, True))

