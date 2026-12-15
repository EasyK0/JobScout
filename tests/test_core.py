import json
import os
import tempfile
import unittest

from jobscout import db, geo, match, web
from jobscout.sources import jobroom, jobsch

GROUPS = {"groups": [
    {"id": "it_support", "name_pl": "IT Support", "title_keywords": ["support", "helpdesk"],
     "desc_keywords": ["ticket", "windows", "active directory", "itil"]},
    {"id": "warehouse", "name_pl": "Warehouse", "title_keywords": ["lager", "logistik"],
     "desc_keywords": ["picking", "inventur", "stapler"]},
]}


def cv_dir():
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "groups.json"), "w", encoding="utf-8") as f:
        json.dump(GROUPS, f)
    open(os.path.join(d, "CV_Dawid_Kowalski_it_support.pdf"), "wb").close()
    return d


class MatchTest(unittest.TestCase):
    def test_scores_like_cvbot(self):
        g = match.load_groups(cv_dir())
        s = match.score_groups("IT Support 2nd Level", "Tickets in Windows and Active Directory", g)
        pct, hits, missing = s["it_support"]
        self.assertEqual(hits, ["support", "ticket", "windows", "active directory"])
        self.assertEqual(pct, round(16 * 100 / match.FULL_SCORE))
        self.assertEqual(missing, ["itil"])
        self.assertEqual(match.best(s)[0], "it_support")
        self.assertEqual(g["it_support"]["pdf"], "CV_Dawid_Kowalski_it_support.pdf")

    def test_german_required(self):
        self.assertTrue(match.german_check("You need fluent German and English.")[0])
        self.assertFalse(match.german_check("German is a plus. English required.")[0])

    def test_title_filter(self):
        cfg = {"title_exclude_any": ["senior"], "title_must_match_any": []}
        self.assertFalse(match.title_passes("Senior IT Support", cfg))
        self.assertTrue(match.title_passes("IT Support", cfg))


class RealAdsTest(unittest.TestCase):
    """Lines taken from real ads that were read wrongly before 0.7.4."""

    def test_german_asked_even_when_another_line_says_plus(self):
        for text in ("+ gute deutschkenntnisse\r***\r+ technische englischkenntnisse von vorteil",
                     "- fluent in german and english, french is a plus",
                     "- fluent english (c1 or higher) and good german (b2 or higher)\n\npreferred: sql",
                     "- you are a native german speaker and communicate confidently in english."):
            self.assertTrue(match.german_check(text)[0], text)

    def test_german_plus_or_places_are_not_asked(self):
        for text in ("- you are fluent in english. german is a strong plus",
                     "- fluent english required; german a strong plus",
                     "we are part of deutsche post dhl", "bei jost-werke deutschland gmbh",
                     "our team serving german-speaking switzerland", "flughafen zürich/deutschschweiz"):
            self.assertFalse(match.german_check(text)[0], text)

    def test_short_keywords_must_be_whole_words(self):
        groups = {"f": {"title_keywords": ["zoll"], "desc_keywords": ["erp"]}}
        self.assertEqual(match.score_groups("Sachbearbeiter bei Zollner", "schülerpraktikant", groups)["f"][0], 0)
        self.assertGreater(match.score_groups("Sachbearbeiter Zoll", "ERP", groups)["f"][0], 0)

    def test_company_age_is_not_experience(self):
        from jobscout.summary import summarize
        s = summarize("Job", "unternehmen mit fast 80 jahren erfahrung.\n- mindestens 3 jahre berufserfahrung")
        self.assertEqual(s["Must have"], ["3+ years experience"])

    def test_interns_and_chiefs_are_always_left_out(self):
        for title in ("Schülerpraktikant", "Finance Intern (d/m/f)", "CEO (all genders)", "Werkstudent Logistik"):
            self.assertFalse(match.title_passes(title, {}), title)
        self.assertTrue(match.title_passes("Internal Sales Specialist", {}))


class SourceParseTest(unittest.TestCase):
    def test_jobroom(self):
        item = {"jobAdvertisement": {
            "id": "abc", "status": "PUBLISHED_PUBLIC", "createdTime": "2026-12-10T16:50:30",
            "publication": {"startDate": "2026-12-10", "endDate": "2027-02-08"},
            "jobContent": {
                "externalUrl": "https://x.test/apply",
                "jobDescriptions": [{"languageIsoCode": "de", "title": "Lagermitarbeiter 100%",
                                     "description": "Picking und Inventur"}],
                "company": {"name": "Manpower"},
                "employment": {"permanent": False, "workloadPercentageMin": "80", "workloadPercentageMax": "100"},
                "location": {"city": "Baar", "coordinates": {"lon": "8.52", "lat": "47.19"}},
                "languageSkills": [{"languageIsoCode": "de", "spokenLevel": "PROFICIENT"}]}}}
        j = jobroom.parse(item)
        self.assertEqual(j["key"], "jobroom:abc")
        self.assertEqual(j["workload"], "80-100%")
        self.assertEqual(j["permanent"], 0)
        self.assertTrue(j["german_level_required"])
        self.assertEqual(j["end_date"], "2027-02-08")

    def test_jobsch(self):
        d = {"job_id": "j1", "title": "IT Supporter", "company_name": "Firma AG", "place": "Zug",
             "coordinates": {"lat": 47.17, "lon": 8.52}, "publication_date": "2026-12-10T15:47:13+01:00",
             "language_skills": [{"level": 2, "language": "de"}],
             "_links": {"detail_en": {"href": "https://www.jobs.ch/en/vacancies/detail/j1/"}}}
        j = jobsch.parse(d)
        self.assertEqual(j["key"], "jobsch:j1")
        self.assertFalse(j["german_level_required"])
        self.assertEqual(j["posted"], "2026-12-10")


class DbWebTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.con = db.connect(self.dir)
        self.cfg = {"center": {"name": "Zug", "lat": 47.1662, "lon": 8.5155}, "radius_km": 40,
                    "cv_dir": cv_dir(), "sources": {}}

    def add(self, key, title, company="Firma AG", **kw):
        j = {"key": key, "source": key.split(":")[0], "title": title, "company": company,
             "url": "https://x.test/" + key, "posted": "2026-12-10", "km": 5.0, "description": "ticket windows"}
        j.update(kw)
        match.evaluate(j, match.load_groups(self.cfg["cv_dir"]))
        return db.upsert(self.con, j)

    def test_dedupe_and_states(self):
        self.assertTrue(self.add("jobroom:1", "IT Support (m/w/d) 100%"))
        self.assertTrue(self.add("jobsch:9", "IT Support 80-100%", company="Firma"))
        self.assertFalse(self.add("jobroom:1", "IT Support (m/w/d) 100%"))
        jobs, total = web.list_jobs(self.con, {"tab": "open"}, self.cfg)
        self.assertEqual(total, 1)
        self.assertEqual(set(jobs[0]["sources"].split(",")), {"jobroom", "jobsch"})
        db.set_state(self.con, jobs[0]["dup_key"], "hidden")
        self.assertEqual(web.list_jobs(self.con, {"tab": "open"}, self.cfg)[1], 0)
        self.assertEqual(web.list_jobs(self.con, {"tab": "hidden"}, self.cfg)[1], 1)

    def test_close_and_filters(self):
        self.add("jobroom:2", "IT Support", german_required=0)
        self.add("jobroom:3", "Helpdesk", company="B", km=60.0)
        db.close(self.con, "jobroom:2")
        self.assertEqual(web.list_jobs(self.con, {"tab": "closed"}, self.cfg)[1], 1)
        self.assertEqual(web.list_jobs(self.con, {"tab": "open", "km": "40"}, self.cfg)[1], 0)
        html = web.jobs_page(self.con, self.cfg, match.load_groups(self.cfg["cv_dir"]), {"tab": "open"}, "/")
        self.assertIn(b"Helpdesk", html)

    def test_password(self):
        h = web.hash_password("correct horse", iterations=1000)
        self.assertTrue(web.check_password("correct horse", h))
        self.assertFalse(web.check_password("wrong", h))

    def test_escaping(self):
        self.add("jobroom:4", "<script>alert(1)</script> Support")
        html = web.jobs_page(self.con, self.cfg, {}, {"tab": "open"}, "/")
        self.assertNotIn(b"<script>alert", html)


class GeoTest(unittest.TestCase):
    def test_zug_to_zurich(self):
        self.assertAlmostEqual(geo.km(47.1662, 8.5155, 47.3769, 8.5417), 23.5, delta=1.0)



class LinkTest(unittest.TestCase):
    def test_only_web_links(self):
        self.assertEqual(web.link("https://www.jobs.ch/x?a=1&b=2"), "https://www.jobs.ch/x?a=1&amp;b=2")
        self.assertEqual(web.link(" javascript:alert(1)"), "#")
        self.assertEqual(web.link("data:text/html,x"), "#")
        self.assertEqual(web.link(None), "#")


if __name__ == "__main__":
    unittest.main()
