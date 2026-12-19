"""Small HTTP helper with retries, polite delays and a shared session."""

from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class Http:
    def __init__(self, delay: float = 0.3, retries: int = 3, timeout: float = 15.0):
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en"})
        self._last = 0.0
        self.calls = 0
        self.failures = 0

    def _wait(self) -> None:
        gap = time.monotonic() - self._last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last = time.monotonic()

    def get(self, url: str, params: dict | None = None, headers: dict | None = None) -> requests.Response | None:
        for attempt in range(1, self.retries + 1):
            self._wait()
            self.calls += 1
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                log.debug("GET %s failed (%s), attempt %d", url, exc, attempt)
                time.sleep(attempt * 1.5)
                continue
            if resp.status_code == 200:
                return resp
            if resp.status_code in (429, 500, 502, 503, 504):
                log.debug("GET %s -> %s, backing off", url, resp.status_code)
                time.sleep(attempt * 3)
                continue
            log.debug("GET %s -> %s", url, resp.status_code)
            break
        self.failures += 1
        return None
