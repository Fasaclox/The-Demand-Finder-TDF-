"""Google Trends daily "trending now" RSS feed for a country.

Mostly news and sport, so it is filtered hard. What survives is useful as a
short-term "spike" signal and as a watch list.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET

from ..http import Http
from ..models import Signal

log = logging.getLogger(__name__)

RSS_URL = "https://trends.google.com/trending/rss"
HT = "{https://trends.google.com/trending/rss}"


def parse_traffic(value: str) -> int:
    """'20,000+' -> 20000, '2K+' -> 2000, '1M+' -> 1000000."""
    if not value:
        return 0
    v = value.strip().upper().replace(",", "").rstrip("+")
    mult = 1
    if v.endswith("K"):
        mult, v = 1_000, v[:-1]
    elif v.endswith("M"):
        mult, v = 1_000_000, v[:-1]
    try:
        return int(float(v) * mult)
    except ValueError:
        return 0


def parse_rss(xml_text: str, market_code: str) -> list[Signal]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for i, item in enumerate(root.iter("item")):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        traffic = parse_traffic(item.findtext(f"{HT}approx_traffic") or "")
        news_url = ""
        news = item.find(f"{HT}news_item")
        if news is not None:
            news_url = news.findtext(f"{HT}news_item_url") or ""
        out.append(
            Signal(
                text=re.sub(r"\s+", " ", title.lower()),
                source="trends",
                market=market_code,
                rank=i,
                weight=float(traffic),
                url=news_url,
            )
        )
    return out


def collect(http: Http, market_code: str, market: dict) -> list[Signal]:
    resp = http.get(RSS_URL, params={"geo": market["trends"]})
    if resp is None:
        log.warning("[%s] Google Trends RSS unavailable", market_code)
        return []
    signals = parse_rss(resp.text, market_code)
    log.info("[%s] trends: %d items", market_code, len(signals))
    return signals
