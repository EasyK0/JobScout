"""Polite HTTP with the standard library: a pause between two requests to the same host; hosts run side by side."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = 30


class NotFound(Exception):
    pass


class NoKey(Exception):
    """A site that needs a free API key was asked to scan without one."""

    def __init__(self):
        super().__init__("no API key set, run JOBSCOUT_KEYS.bat")


class Http:
    def __init__(self, delay_s: float = 5.0, host_delay_s: dict | None = None):
        self.delay = delay_s
        self.host_delay = host_delay_s or {}     # slower hosts, e.g. ones that rate-limit with 403
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.count = 0           # requests sent, for the live scan progress

    def _wait(self, host: str) -> None:
        """Book the next free slot for this host, then sleep outside the lock so other sites go on."""
        with self._lock:
            slot = max(time.monotonic(), self._last.get(host, 0) + self.host_delay.get(host, self.delay))
            self._last[host] = slot
        pause = slot - time.monotonic()
        if pause > 0:
            time.sleep(pause)


    def request(self, url: str, data=None, headers=None, method=None) -> tuple[bytes, dict]:
        hdrs = {"User-Agent": UA, "Accept-Language": "de-CH,de;q=0.9,en;q=0.8"}
        hdrs.update(headers or {})
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            hdrs["Content-Type"] = "application/json"
        for attempt in range(3):
            self._wait(urlsplit(url).hostname or "")
            self.count += 1
            req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    return r.read(), dict(r.headers)
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    raise NotFound(url) from e
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(30 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(url)

    def json(self, url: str, data=None, headers=None) -> tuple[object, dict]:
        h = {"Accept": "application/json"}
        h.update(headers or {})
        raw, hdrs = self.request(url, data=data, headers=h)
        return json.loads(raw.decode("utf-8")), hdrs
