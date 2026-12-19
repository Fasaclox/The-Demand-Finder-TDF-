"""Google and YouTube search suggestions.

Suggestions are the queries real people type most often, ranked by
popularity, per country and language. No API key is needed.
"""

from __future__ import annotations

import json
import re
import logging
import string

from ..http import Http
from ..models import Signal

log = logging.getLogger(__name__)

SUGGEST_URL = "https://suggestqueries.google.com/complete/search"


def parse_suggest(body: str) -> list[str]:
    """Parse the `client=firefox` response: ["query", ["s1", "s2", ...], ...]."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [s for s in data[1] if isinstance(s, str)]
    return []


def suggest(http: Http, query: str, hl: str, gl: str, youtube: bool = False) -> list[str]:
    params = {"client": "firefox", "q": query, "hl": hl, "gl": gl, "ie": "utf-8", "oe": "utf-8"}
    if youtube:
        params["ds"] = "yt"
    resp = http.get(SUGGEST_URL, params=params)
    if resp is None:
        return []
    body = resp.content.decode("utf-8", errors="replace")
    return parse_suggest(body)


def _signals(results: list[str], seed: str, source: str, market: str, origin: str) -> list[Signal]:
    out = []
    for rank, text in enumerate(results):
        text = text.strip().lower()
        if text and text != seed.lower():
            out.append(Signal(text=text, source=source, market=market, rank=rank, seed=seed, origin=origin))
    return out


def collect(http: Http, market_code: str, market: dict, seeds: dict, niches: list[str], cfg: dict) -> list[Signal]:
    hl, gl = market["hl"], market["gl"]
    use_yt = cfg.get("youtube", True)
    expand_top = int(cfg.get("alphabet_expand_top", 10))

    # (query, also ask YouTube?, origin)
    queries: list[tuple[str, bool, str]] = [(s, True, "intent") for s in seeds.get("intent_seeds", [])]
    for tpl in seeds.get("category_seeds", []):
        queries.extend((tpl.format(niche=n), False, "niche") for n in niches)
    # a..z expansion on the strongest intent seeds digs up long-tail problems.
    # Google only, to keep the number of calls reasonable.
    for seed in seeds.get("intent_seeds", [])[:expand_top]:
        queries.extend((f"{seed} {c}", False, "intent") for c in string.ascii_lowercase)

    signals: list[Signal] = []
    for q, with_yt, origin in queries:
        signals += _signals(suggest(http, q, hl, gl), q, "google", market_code, origin)
        if use_yt and with_yt:
            signals += _signals(suggest(http, q, hl, gl, youtube=True), q, "youtube", market_code, origin)
    log.info("[%s] suggestions: %d signals from %d seed queries", market_code, len(signals), len(queries))
    return signals


def probe(http: Http, topic: str, market: dict, seeds: dict) -> tuple[list[str], list[str], int]:
    """Check whether people search for a downloadable answer for `topic`.

    Returns (product queries found, of which look 'free', probes with any hit).
    """
    hl, gl = market["hl"], market["gl"]
    free_markers = [m.lower() for m in seeds.get("free_markers", [])]
    ignore = [w.lower() for w in seeds.get("probe_ignore", [])]
    found: list[str] = []
    free: list[str] = []
    hits = 0
    for suffix in seeds.get("product_probes", []):
        q = f"{topic} {suffix}"
        res = [r.lower() for r in suggest(http, q, hl, gl)]
        matched = [
            r for r in res
            if suffix in r and topic.split()[0] in r and not any(re.search(rf"\b{re.escape(w)}\b", r) for w in ignore)
        ]
        if matched:
            hits += 1
            for r in matched:
                if r not in found:
                    found.append(r)
                    if any(m in r for m in free_markers):
                        free.append(r)
    return found, free, hits
