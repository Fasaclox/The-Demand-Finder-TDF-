"""Reddit: question-style posts from hobby and home subreddits.

Uses Reddit's official OAuth API when REDDIT_CLIENT_ID and
REDDIT_CLIENT_SECRET are set (free "script" app at reddit.com/prefs/apps).
Without them it tries the public JSON endpoints, which Reddit often blocks
from cloud servers; in that case the source is skipped and the run goes on.
"""

from __future__ import annotations

import logging
import os
import re

import requests

from ..http import Http
from ..models import Signal

log = logging.getLogger(__name__)

QUESTION_RE = re.compile(
    r"^(how|what|why|which|can|should|is|any|best|help|tips|advice|need)\b|\?\s*$", re.IGNORECASE
)


def enabled() -> bool:
    """Reddit only answers cloud servers through OAuth, so run it only with keys."""
    return bool(os.getenv("REDDIT_CLIENT_ID") and os.getenv("REDDIT_CLIENT_SECRET"))


def _token() -> str | None:
    cid, secret = os.getenv("REDDIT_CLIENT_ID"), os.getenv("REDDIT_CLIENT_SECRET")
    if not cid or not secret:
        return None
    try:
        r = requests.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(cid, secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": "demand-finder/1.0"},
            timeout=15,
        )
        r.raise_for_status()
        return r.json().get("access_token")
    except (requests.RequestException, ValueError) as exc:
        log.warning("Reddit OAuth failed: %s", exc)
        return None


def parse_listing(data: dict, sub: str, min_score: int) -> list[Signal]:
    out = []
    for child in (data.get("data") or {}).get("children", []):
        post = child.get("data") or {}
        title = (post.get("title") or "").strip()
        score = int(post.get("score") or 0)
        if not title or score < min_score or post.get("stickied") or post.get("over_18"):
            continue
        if not QUESTION_RE.search(title):
            continue
        out.append(
            Signal(
                text=title.lower(),
                source="reddit",
                market="",
                weight=float(score),
                seed=f"r/{sub}",
                url="https://www.reddit.com" + (post.get("permalink") or ""),
            )
        )
    return out


def collect(http: Http, subreddits: list[str], market_code: str, cfg: dict) -> list[Signal]:
    min_score = int(cfg.get("min_score", 5))
    limit = int(cfg.get("per_sub_limit", 50))
    token = _token()
    if token:
        base, headers = "https://oauth.reddit.com", {"Authorization": f"bearer {token}", "User-Agent": "demand-finder/1.0"}
    else:
        base, headers = "https://www.reddit.com", None

    signals: list[Signal] = []
    failed = 0
    for sub in subreddits:
        resp = http.get(f"{base}/r/{sub}/top.json", params={"t": "week", "limit": limit}, headers=headers)
        if resp is None:
            failed += 1
            if failed >= 3 and not signals:
                log.warning("[%s] Reddit is blocking requests; skipping (set REDDIT_CLIENT_ID/SECRET)", market_code)
                break
            continue
        try:
            sigs = parse_listing(resp.json(), sub, min_score)
        except ValueError:
            continue
        for s in sigs:
            s.market = market_code
        signals += sigs
    log.info("[%s] reddit: %d question posts", market_code, len(signals))
    return signals
