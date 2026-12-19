"""Real monthly search volumes from Google Ads data, through DataForSEO.

Optional: set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD (from
https://app.dataforseo.com/api-access). One request per market per day,
up to 1,000 keywords each, about $0.09 per request in live mode.
Without the keys this step is skipped and the report says so.
"""

from __future__ import annotations

import logging
import os
import re

import requests

from ..models import Topic

log = logging.getLogger(__name__)

LIVE_URL = "https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live"
_BAD = re.compile(r"[^\w\s'&-]", re.UNICODE)


def enabled() -> bool:
    return bool(os.getenv("DATAFORSEO_LOGIN") and os.getenv("DATAFORSEO_PASSWORD"))


def clean_keyword(text: str) -> str | None:
    """Apply DataForSEO's limits: max 80 chars, max 10 words, no odd symbols."""
    k = re.sub(r"\s+", " ", _BAD.sub(" ", text.lower())).strip()
    if not k or len(k) > 80 or len(k.split()) > 10:
        return None
    return k


def keywords_for(t: Topic) -> list[str]:
    """The readable title plus the top example queries for a topic."""
    out = []
    for k in [t.title, t.label, *t.examples[:3]]:
        c = clean_keyword(k or "")
        if c and c not in out:
            out.append(c)
    return out


def parse_response(data: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for task in data.get("tasks") or []:
        if task.get("status_code") not in (20000, None):
            log.warning("DataForSEO task error %s: %s", task.get("status_code"), task.get("status_message"))
        for item in task.get("result") or []:
            kw = item.get("keyword")
            if kw:
                out[kw] = {
                    "volume": item.get("search_volume") or 0,
                    "cpc": item.get("cpc"),
                    "competition": item.get("competition"),            # LOW / MEDIUM / HIGH (Google Ads)
                    "competition_index": item.get("competition_index"),  # 0-100
                    "monthly": item.get("monthly_searches") or [],
                }
    return out


def fetch(keywords: list[str], location_code: int, language_code: str) -> dict[str, dict]:
    if not keywords:
        return {}
    body = [{"keywords": keywords[:1000], "location_code": location_code, "language_code": language_code}]
    try:
        r = requests.post(
            LIVE_URL,
            json=body,
            auth=(os.environ["DATAFORSEO_LOGIN"], os.environ["DATAFORSEO_PASSWORD"]),
            timeout=120,
        )
        if r.status_code != 200:
            try:
                info = r.json()
                msg = f"{info.get('status_code')} {info.get('status_message')}"
            except ValueError:
                msg = r.text[:300]
            log.warning("DataForSEO refused the request (HTTP %s): %s", r.status_code, msg)
            return {}
        return parse_response(r.json())
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("DataForSEO request failed: %s", exc)
        return {}


def trend_ratio(monthly: list[dict]) -> float | None:
    """Last 3 months vs the 3 before them (>1 = growing). None if too little data."""
    pts = sorted(((m.get("year", 0), m.get("month", 0), m.get("search_volume") or 0) for m in monthly), reverse=True)
    if len(pts) < 6:
        return None
    recent = sum(p[2] for p in pts[:3])
    before = sum(p[2] for p in pts[3:6])
    return round(recent / before, 2) if before else None


def seasonality(monthly: list[dict]) -> float | None:
    """Peak month / average month over the last year (1 = flat, 3+ = seasonal)."""
    vols = [m.get("search_volume") or 0 for m in monthly[:12]]
    if len(vols) < 6 or not sum(vols):
        return None
    return round(max(vols) / (sum(vols) / len(vols)), 2)


def apply(topics: list[Topic], market: str, location_code: int, language_code: str) -> int:
    """Look up volumes for these topics in one market. Returns keywords priced."""
    kw_map: dict[str, list[Topic]] = {}
    for t in topics:
        for k in keywords_for(t):
            kw_map.setdefault(k, []).append(t)
    results = fetch(list(kw_map)[:1000], location_code, language_code)
    for kw, info in results.items():
        for t in kw_map.get(kw, []):
            best = t.volumes.get(market)
            if best is None or (info["volume"] or 0) > (best["volume"] or 0):
                t.volumes[market] = {"keyword": kw, **info}
    log.info("[%s] search volumes: %d keywords priced", market, len(results))
    return len(results)


def check() -> int:
    """Price one keyword and print what DataForSEO says. Used by the 'Check keys' workflow."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not enabled():
        print("DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD are not set.")
        return 1
    r = requests.post(
        LIVE_URL,
        json=[{"keywords": ["sourdough starter"], "location_code": 2840, "language_code": "en"}],
        auth=(os.environ["DATAFORSEO_LOGIN"], os.environ["DATAFORSEO_PASSWORD"]),
        timeout=120,
    )
    print("HTTP", r.status_code)
    try:
        data = r.json()
    except ValueError:
        print(r.text[:500])
        return 1
    print("status:", data.get("status_code"), data.get("status_message"))
    for t in data.get("tasks") or []:
        print("task:", t.get("status_code"), t.get("status_message"), "cost:", t.get("cost"))
    res = parse_response(data)
    print("result:", {k: v["volume"] for k, v in res.items()})
    return 0 if res else 1


if __name__ == "__main__":
    raise SystemExit(check())
