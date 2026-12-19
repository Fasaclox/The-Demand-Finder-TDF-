import json
from pathlib import Path

import yaml

from demand_finder import mailer, pdf, scoring
from demand_finder.models import Topic
from demand_finder.sources import stackexchange, volume

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = yaml.safe_load((ROOT / "config/settings.yaml").read_text())


def test_stackexchange_parse():
    data = {"items": [
        {"title": "How do I stop my deck from rotting?", "score": 12, "view_count": 3400, "link": "https://diy.stackexchange.com/q/1"},
        {"title": "Downvoted &amp; ignored", "score": 0, "view_count": 10, "link": "https://diy.stackexchange.com/q/2"},
    ]}
    sigs = stackexchange.parse(data, "diy", min_score=1)
    assert [s.text for s in sigs] == ["how do i stop my deck from rotting?"]
    assert sigs[0].weight == 3400 and sigs[0].source == "stackexchange"


DFS = {"tasks": [{"status_code": 20000, "result": [
    {"keyword": "sourdough starter", "search_volume": 90500, "cpc": 0.8, "competition": "LOW", "competition_index": 12,
     "monthly_searches": [{"year": 2026, "month": m, "search_volume": 90000} for m in range(1, 13)]},
    {"keyword": "make sourdough starter", "search_volume": 12100, "competition_index": 20, "monthly_searches": []},
]}]}


def test_volume_parse_and_apply(monkeypatch):
    parsed = volume.parse_response(DFS)
    assert parsed["sourdough starter"]["volume"] == 90500
    t = Topic(key="sourdough starter", label="sourdough starter", title="make sourdough starter",
              examples=["how to make sourdough starter"])
    assert volume.keywords_for(t)[:2] == ["make sourdough starter", "sourdough starter"]
    monkeypatch.setattr(volume, "fetch", lambda kws, loc, lang: parsed)
    assert volume.apply([t], "US", 2840, "en") == 2
    assert t.volumes["US"]["volume"] == 90500          # keeps the biggest keyword
    assert volume.seasonality(t.volumes["US"]["monthly"]) == 1.0
    assert volume.clean_keyword("x " * 11) is None


def _t(key, demand, vol):
    t = Topic(key=key, label=key, title=key)
    t.queries, t.hits, t.intent_hits = {key}, 3, 3
    t.sources, t.markets = {"google"}, {"US"}
    t.demand_raw = demand
    if vol is not None:
        t.volumes = {"US": {"volume": vol, "monthly": []}}
    return t


def test_volume_changes_ranking():
    # Same suggestion strength; real volume decides.
    big, small = _t("big", 5, 50000), _t("small", 5, 50)
    ranked = scoring.score([small, big], SETTINGS["weights"])
    assert ranked[0] is big


def test_pdf_and_email(tmp_path):
    payload = {
        "date": "2026-12-19", "markets": ["US", "UK"],
        "top": [{"topic": "make sourdough starter", "score": 84.2, "markets": ["UK", "US"],
                 "scores": {"demand": 99, "intent": 100, "product_fit": 98, "evergreen": 50, "breadth": 50},
                 "example_queries": ["how to make sourdough starter"], "suggested_angle": "Beginner's guide",
                 "product_queries": ["sourdough pdf", "sourdough pdf free"], "free_queries": ["sourdough pdf free"],
                 "search_volume": {"US": {"volume": 90500, "competition_index": 12}}, "total_monthly_searches": 90500}],
        "per_market": {"US": [], "UK": []}, "new_problems": [], "questions": [], "spikes": [],
        "stats": {"signals_suggest_US": 4000},
    }
    out = pdf.build(payload, tmp_path / "r.pdf", {"US": "United States", "UK": "United Kingdom"})
    assert out.read_bytes()[:4] == b"%PDF"
    msg = mailer.build_message("s", mailer.summary_text(payload), out, "a@example.com", "b@example.com")
    assert "90,500 searches/month" in msg.get_body(("plain",)).get_content()
    assert any(p.get_filename() == "r.pdf" for p in msg.iter_attachments())
