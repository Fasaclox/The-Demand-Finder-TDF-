"""Small HTTP helper with retries, polite delays and automatic slow-down.

Google throttles bursts of suggestion requests with HTTP 429 or by refusing
connections. When that happens we back off, cool down, and then keep a
larger gap between calls for the rest of the run.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class Http:
    def __init__(self, delay: float = 1.0, retries: int = 4, timeout: float = 15.0,
                 max_delay: float = 6.0, cooldown: float = 90.0, sleep=time.sleep):
        self.delay = delay
        self.max_delay = max_delay
        self.retries = retries
        self.timeout = timeout
        self.cooldown = cooldown
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en"})
        self._last = 0.0
        self.calls = 0
        self.failures = 0
        self.status: Counter = Counter()       # "host status" -> count
        self._streak: Counter = Counter()      # consecutive throttles per host
        self.host_delay: dict[str, float] = {}

    def _wait(self, host: str) -> None:
        gap = time.monotonic() - self._last
        delay = self.host_delay.get(host, self.delay)
        if gap < delay:
            self.sleep(delay - gap)
        self._last = time.monotonic()

    def _throttled(self, host: str, attempt: int) -> None:
        self._streak[host] += 1
        # Slow this host down for the rest of the run.
        self.host_delay[host] = min(self.max_delay, max(self.host_delay.get(host, self.delay), 0.5) * 1.5)
        if self._streak[host] % 5 == 0:
            log.warning("%s is throttling us; cooling down %.0fs (delay now %.1fs)",
                        host, self.cooldown, self.host_delay[host])
            self.sleep(self.cooldown)
        else:
            self.sleep(5 * attempt)

    def get(self, url: str, params: dict | None = None, headers: dict | None = None) -> requests.Response | None:
        host = urlparse(url).netloc
        for attempt in range(1, self.retries + 1):
            self._wait(host)
            self.calls += 1
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                self.status[f"{host} error"] += 1
                log.debug("GET %s failed (%s), attempt %d", url, exc, attempt)
                self._throttled(host, attempt)
                continue
            self.status[f"{host} {resp.status_code}"] += 1
            if resp.status_code == 200:
                self._streak[host] = 0
                return resp
            if resp.status_code in (429, 500, 502, 503, 504):
                self._throttled(host, attempt)
                continue
            log.debug("GET %s -> %s", url, resp.status_code)
            break
        self.failures += 1
        return None
