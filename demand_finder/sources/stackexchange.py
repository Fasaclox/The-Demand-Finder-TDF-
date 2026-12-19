"""Stack Exchange: the most-viewed and most-voted questions this week on
practical Q&A sites (DIY, gardening, cooking, pets, crafts, travel...).

Replaces Reddit, whose API stopped issuing self-service keys in Nov 2025
and which blocks cloud servers. The API is free and needs no sign-up.
Without a key the limit is 300 requests a day per IP; GitHub runners share
IPs, so a free key (STACKEXCHANGE_KEY, from stackapps.com) is recommended:
it raises the limit to 10,000 a day.
"""

from __future__ import annotations

import html
import logging
import os
import time

from ..http import Http
from ..models import Signal

log = logging.getLogger(__name__)

API = "https://api.stackexchange.com/2.3/questions"


def parse(data: dict, site: str, min_score: int) -> list[Signal]:
    out = []
    for q in data.get("items") or []:
        title = html.unescape(q.get("title") or "").strip()
        score = int(q.get("score") or 0)
        views = int(q.get("view_count") or 0)
        if not title or score < min_score:
            continue
        out.append(
            Signal(
                text=title.lower(),
                source="stackexchange",
                market="GLOBAL",
                weight=float(max(views, score * 50)),
                seed=site,
                url=q.get("link") or "",
            )
        )
    return out


def collect(http: Http, sites: list[str], cfg: dict, now: float | None = None) -> list[Signal]:
    days = int(cfg.get("days", 7))
    min_score = int(cfg.get("min_score", 1))
    key = os.getenv("STACKEXCHANGE_KEY")
    since = int((now or time.time()) - days * 86400)
    signals: list[Signal] = []
    for site in sites:
        params = {"order": "desc", "sort": "votes", "site": site, "fromdate": since, "pagesize": 50}
        if key:
            params["key"] = key
        resp = http.get(API, params=params)
        if resp is None:
            continue
        try:
            data = resp.json()
        except ValueError:
            continue
        if data.get("error_id"):
            log.warning("Stack Exchange error on %s: %s", site, data.get("error_message"))
            if data.get("error_id") == 502:  # throttle / quota exhausted
                break
            continue
        signals += parse(data, site, min_score)
        if data.get("backoff"):
            time.sleep(int(data["backoff"]))
    log.info("stackexchange: %d questions from %d sites", len(signals), len(sites))
    return signals
