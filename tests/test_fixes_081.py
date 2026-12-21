import http.client
import os
import tempfile
import unittest
from unittest import mock

from jobscout import config, db, match, scanner, web
from jobscout.summary import summarize
from tests.test_auth import start
from tests.test_core import DbWebTest, cv_dir


class FailedScanTest(unittest.TestCase):
    def test_a_failed_full_scan_waits_for_the_next_turn(self):
        cfg = config.load("/nonexistent.json")
        con = db.connect(tempfile.mkdtemp())
        ctx = scanner.Ctx(cfg, con, None, {})
        self.assertEqual(scanner.due(ctx, "jobroom"), (True, True, False))
        db.set_run(con, "jobroom", last_run=db.now(), last_error="HTTP 500")
        self.assertFalse(scanner.due(ctx, "jobroom")[0])
        db.set_run(con, "jobroom", last_run="2026-12-01T00:00:00Z")
        self.assertEqual(scanner.due(ctx, "jobroom"), (True, True, False))


class GermanNotAskedTest(unittest.TestCase):
    def test_negated(self):
        for text in ("no german required", "- fluent english, no german skills required", "german is not required",
                     "german language skills are not mandatory", "good german is not necessary", "german isn't a must",
                     "keine deutschkenntnisse zwingend", "deutschkenntnisse sind nicht zwingend"):
            self.assertFalse(match.german_check(text)[0], text)

    def test_still_asked(self):
        for text in ("no french, but fluent german", "fluent german required, french is not required",
                     "german c1 is required and french is not required", "not only english but also fluent german",
                     "do not apply without fluent german", "ohne gute deutschkenntnisse geht es nicht",
                     "french is not required but german is mandatory"):
            self.assertTrue(match.german_check(text)[0], text)


class SavedAndAppliedTest(unittest.TestCase):
    setUp, add = DbWebTest.setUp, DbWebTest.add

    def total(self, **f):
        return web.list_jobs(self.con, f, self.cfg)[1]

    def test_they_stay_listed_when_closed_or_left_out_by_default(self):
        self.add("jobroom:1", "Senior IT Support", title_ok=0, description="fluent german required")
        key = self.con.execute("SELECT dup_key FROM jobs").fetchone()[0]
        for state in ("saved", "applied"):
            db.set_state(self.con, key, state)
            self.assertEqual(self.total(tab=state), 1)
        db.close(self.con, "jobroom:1")
        self.assertEqual(self.total(tab="applied"), 1)
        self.assertEqual(self.total(tab="open"), 0)
        self.assertEqual(self.total(tab="applied", q="gardener"), 0)      # a filter you set still counts
        html = web.jobs_page(self.con, self.cfg, {}, {"tab": "applied"}, "/")
        self.assertIn(b">Closed 20", html)

    def test_they_are_never_deleted(self):
        for i, state in enumerate(("saved", "applied", "hidden", None)):
            self.add(f"jobroom:{i}", f"Job {'abcd'[i]}")
            db.set_state(self.con, db.dup_key(f"Job {'abcd'[i]}", "Firma AG"), state)
        self.con.execute("UPDATE jobs SET closed_at='2026-01-01T00:00:00Z'")
        db.purge_closed(self.con, 30)
        self.assertEqual([r[0] for r in self.con.execute("SELECT key FROM jobs ORDER BY key")], ["jobroom:0", "jobroom:1"])

    def test_search_finds_the_company(self):
        self.add("jobroom:1", "IT Support", company="Muster Logistik AG")
        self.assertEqual(self.total(tab="open", q="Muster Logistik AG"), 1)

    def test_jobs_without_a_company_are_not_the_same_job(self):
        self.add("jobroom:1", "IT Support", company="")
        self.add("jobroom:2", "IT Support", company=None)
        self.assertEqual(self.total(tab="open"), 2)


class SmallFixesTest(unittest.TestCase):
    def test_asap_is_not_sap(self):
        self.assertNotIn("SAP", summarize("Job", "start asap").get("Tasks", []))
        self.assertIn("SAP", summarize("Job", "sap knowledge")["Tasks"])

    def test_praktiker_is_a_job_not_an_internship(self):
        self.assertTrue(match.title_passes("Logistikpraktiker EBA", {}))
        self.assertFalse(match.title_passes("Praktikant Logistik", {}))
        self.assertFalse(match.title_passes("Praktikum IT", {}))

    def test_cv_with_a_polish_name_downloads(self):
        cfg = config.load("/nonexistent.json")
        cfg.update(cv_dir=cv_dir(), listen_port=0)
        with open(os.path.join(cfg["cv_dir"], "CV_Łukasz_it.pdf"), "wb") as f:
            f.write(b"%PDF")
        app = start(web.serve(cfg, db.connect(tempfile.mkdtemp())))
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        with mock.patch.object(web, "wabot_access", return_value="admin"):
            c = http.client.HTTPConnection("127.0.0.1", app.server_address[1])
            c.request("GET", "/cv/CV_%C5%81ukasz_it.pdf")
            r = c.getresponse()
            self.assertEqual((r.status, r.read()), (200, b"%PDF"))
            self.assertEqual(r.getheader("Content-Disposition"), "attachment; filename*=UTF-8''CV_%C5%81ukasz_it.pdf")


if __name__ == "__main__":
    unittest.main()
