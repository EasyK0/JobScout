import http.client
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jobscout import config, db, web
from tests.test_core import cv_dir

USERS = {"tok-admin": {"admin": True}, "tok-user": {"admin": False}, "tok-preview": {"admin": True, "preview": "user"}}


class FakePanel(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        tok = (self.headers.get("Cookie") or "").partition("wabot_session=")[2]
        me = USERS.get(tok)
        body = json.dumps(me or {"error": "Please log in."}).encode()
        self.send_response(200 if me else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class WabotAuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.panel = start(ThreadingHTTPServer(("127.0.0.1", 0), FakePanel))
        cfg = config.load("/nonexistent.json")
        cfg.update(cv_dir=cv_dir(), listen_port=0,
                   wabot_panel=f"http://127.0.0.1:{cls.panel.server_address[1]}")
        cls.app = start(web.serve(cfg, db.connect(tempfile.mkdtemp())))

    @classmethod
    def tearDownClass(cls):
        cls.app.shutdown()
        cls.panel.shutdown()

    def get(self, path, token=None, method="GET", body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.app.server_address[1])
        h = {"Cookie": f"wabot_session={token}"} if token else {}
        if body:
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r.status, r.getheader("Location"), r.read()

    def test_admin_sees_jobs_with_prefixed_links(self):
        st, _, body = self.get("/", "tok-admin")
        self.assertEqual(st, 200)
        self.assertIn(b'href="/jobs/cvs"', body)
        self.assertIn(b'action="/jobs/"', body)
        self.assertIn(b'src="/jobs/live.js"', body)
        self.assertEqual(self.get("/live.js", "tok-admin")[0], 200)
        self.assertIn(b'src="/jobs/app.js"', body)
        self.assertEqual(self.get("/app.js", "tok-admin")[0], 200)
        st, _, body = self.get("/progress", "tok-admin")
        self.assertEqual((st, json.loads(body)), (200, {"scans": [], "queued": []}))

    def test_sidebar_links_go_to_the_panel(self):
        body = self.get("/stats", "tok-admin")[2]
        self.assertIn(b'href="/#live"', body)
        self.assertIn(b'href="/ops/"', body)
        self.assertIn(b'href="/jobs/" title="Jobs" class="on"', body)
        self.assertNotIn(b'href="~/', body)
        self.assertIn(b'"wabot.theme"', self.get("/app.js", "tok-admin")[2])

    def test_not_logged_in_goes_to_wabot_login(self):
        st, loc, _ = self.get("/")
        self.assertEqual((st, loc), (303, "/"))

    def test_non_admin_and_preview_are_refused(self):
        self.assertEqual(self.get("/", "tok-user")[0], 403)
        self.assertEqual(self.get("/", "tok-preview")[0], 403)
        self.assertEqual(self.get("/state", "tok-user", "POST", "k=x&s=hidden")[0], 403)

    def test_state_redirect_stays_under_jobs(self):
        st, loc, _ = self.get("/state", "tok-admin", "POST", "k=x&s=saved&back=/%3Ftab%3Dopen")
        self.assertEqual((st, loc), (303, "/jobs/?tab=open"))

    def test_scan_all_queues_every_enabled_site(self):
        self.assertIn(b'value="all"', self.get("/stats", "tok-admin")[2])
        st, loc, _ = self.get("/scan", "tok-admin", "POST", "source=all")
        self.assertEqual((st, loc), (303, "/jobs/stats"))
        queued = json.loads(self.get("/progress", "tok-admin")[2])["queued"]
        self.assertEqual(queued, ["jobroom", "jobsch", "jobup", "swissdevjobs", "indeed"])


if __name__ == "__main__":
    unittest.main()
