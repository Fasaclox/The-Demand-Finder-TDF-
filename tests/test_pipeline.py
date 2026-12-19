import datetime as dt
import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from demand_finder import cli, history, scoring
from demand_finder.models import Signal, Topic
from demand_finder.sources import autocomplete, reddit, trends
from demand_finder.topics import build_topics, compile_exclusions, core_phrase, excluded, topic_key

ROOT = Path(__file__).resolve().parent.parent
SEEDS = yaml.safe_load((ROOT / "config/seeds.yaml").read_text())
SETTINGS = yaml.safe_load((ROOT / "config/settings.yaml").read_text())
EXCL = compile_exclusions(SETTINGS["exclude"])
FIX = Path(__file__).parent / "fixtures"


# ---------- parsers ----------

def test_parse_suggest():
    body = '["how to fix",["how to fix a leaky faucet","how to fix a zipper"],[],{}]'
    assert autocomplete.parse_suggest(body) == ["how to fix a leaky faucet", "how to fix a zipper"]
    assert autocomplete.parse_suggest("not json") == []


def test_parse_trends_rss():
    sigs = trends.parse_rss((FIX / "trends_us.xml").read_text(), "US")
    assert [s.text for s in sigs] == ["christmas tree care", "lakers vs celtics", "how to make eggnog"]
    assert sigs[0].weight == 20000
    assert sigs[1].weight == 1_000_000
    assert sigs[0].url.startswith("https://")


@pytest.mark.parametrize("raw,val", [("20,000+", 20000), ("2K+", 2000), ("1M+", 1_000_000), ("", 0), ("abc", 0)])
def test_parse_traffic(raw, val):
    assert trends.parse_traffic(raw) == val


def test_parse_reddit_keeps_questions_only():
    data = json.loads((FIX / "reddit_top.json").read_text())
    sigs = reddit.parse_listing(data, "gardening", min_score=5)
    titles = [s.text for s in sigs]
    assert titles == ["how do i keep squirrels out of my vegetable garden?"]
    assert sigs[0].url.startswith("https://www.reddit.com/r/gardening/")


# ---------- normalising and filtering ----------

@pytest.mark.parametrize(
    "query,core",
    [
        ("how to get rid of fruit flies", "fruit flies"),
        ("How to fix a leaky faucet?", "leaky faucet"),
        ("best way to clean grout", "clean grout"),
        ("crochet for beginners", "crochet"),
        ("ideas for small garden 2026", "small garden"),
        ("why does my sourdough not rise", "sourdough not rise"),
    ],
)
def test_core_phrase(query, core):
    en = SEEDS["en"]
    assert core_phrase(query, en["strip_prefixes"], en["strip_suffixes"]) == core


def test_topic_key_merges_plurals_and_order():
    assert topic_key("fruit flies") == topic_key("fruit fly")
    assert topic_key("garden vegetable") == topic_key("vegetable gardens")


@pytest.mark.parametrize(
    "text,group",
    [
        ("how to stop hair loss", "health"),
        ("best supplements for sleep", "health"),
        ("how to make money online", "money"),
        ("how to budget for christmas", "money"),
        ("lakers vs celtics", "noise"),
        ("how to make chicken stock", None),     # 'stock' alone is not money
        ("how to paint a room", None),           # 'pain' must not match 'paint'
        ("how to train a puppy", None),
    ],
)
def test_exclusions(text, group):
    assert excluded(text, EXCL) == group


def test_build_topics_groups_and_attaches_reddit():
    sigs = [
        Signal("how to get rid of fruit flies", "google", "US", rank=0),
        Signal("how to get rid of fruit flies in kitchen", "google", "US", rank=1),
        Signal("how to get rid of fruit flies", "youtube", "UK", rank=2),
        Signal("fruit fly trap diy", "google", "UK", rank=0),
        Signal("how to lose weight fast", "google", "US", rank=0),
        Signal("any tips for fruit flies? they are everywhere", "reddit", "GLOBAL", weight=120, url="https://www.reddit.com/x"),
        Signal("what is the best stitch for a blanket?", "reddit", "GLOBAL", weight=50, url="https://www.reddit.com/y"),
    ]
    stats = Counter()
    topics, unmatched = build_topics(sigs, {"US": SEEDS["en"], "UK": SEEDS["en"]}, EXCL, stats)
    t = topics[topic_key("fruit flies")]
    assert t.sources == {"google", "youtube", "reddit"}
    assert t.markets == {"US", "UK"}
    assert t.question_votes == 120
    assert stats["excluded_health"] == 1
    assert t.title == "get rid of fruit flies"
    assert [s.text for s in unmatched] == ["what is the best stitch for a blanket?"]


# ---------- scoring ----------

def _topic(key, n_queries, intent, sources=("google",), markets=("US",), probes=(0, 0, 0)):
    t = Topic(key=key, label=key)
    t.queries = {f"{key} q{i}" for i in range(n_queries)}
    t.intent_hits = intent
    t.hits = n_queries
    t.sources, t.markets = set(sources), set(markets)
    t.demand_raw = n_queries * 0.8
    t.product_queries = [f"{key} pdf"] * probes[0]
    t.free_queries = [f"{key} free pdf"] * probes[1]
    t.probes_with_hits, t.probes_run = probes[2], 8 if probes[2] else 0
    return t


def test_scoring_prefers_demand_intent_and_product_fit():
    strong = _topic("sourdough starter", 12, 12, ("google", "youtube"), ("US", "UK"), probes=(6, 0, 6))
    weak = _topic("random thing", 2, 0)
    freebie = _topic("coloring pages", 12, 12, ("google", "youtube"), ("US", "UK"), probes=(6, 6, 6))
    ranked = scoring.score([weak, freebie, strong], SETTINGS["weights"])
    assert ranked[0] is strong
    assert ranked[-1] is weak
    assert strong.scores["product_fit"] > freebie.scores["product_fit"]
    assert all(0 <= v <= 100 for t in ranked for v in t.scores.values())
    assert strong.angle


def test_evergreen_rises_with_history():
    t = _topic("x y", 3, 1)
    before = scoring.evergreen(t, 14)
    t.days_seen = 7
    assert scoring.evergreen(t, 14) > before


# ---------- history ----------

def test_history_roundtrip(tmp_path):
    path = tmp_path / "history.csv"
    t = _topic("fruit fly", 3, 3)
    scoring.score([t], SETTINGS["weights"])
    for day in (1, 2, 3):
        history.append(path, dt.date(2026, 12, day), [t])
    history.append(path, dt.date(2026, 12, 3), [t])  # same-day rerun replaces, not duplicates
    seen = history.load_days_seen(path, dt.date(2026, 12, 4), 14)
    assert seen == {"fruit fly": 3}
    assert len(path.read_text().strip().splitlines()) == 4  # header + 3 days


# ---------- end to end (network faked) ----------

FAKE_SUGGEST = {
    "how to get rid of": ["how to get rid of fruit flies", "how to get rid of mice", "how to get rid of moles in yard"],
    "how to fix": ["how to fix a leaky faucet", "how to fix a running toilet", "how to fix squeaky door"],
    "how to grow": ["how to grow tomatoes", "how to grow garlic", "how to grow tomatoes in pots"],
    "how to make": ["how to make sourdough starter", "how to make money", "how to make sourdough bread"],
    "sourdough guide": ["sourdough starter guide", "sourdough bread guide"],
    "how to sourdough": ["how to sourdough starter", "how to sourdough bread"],
    "fruit flies pdf": [],
    "sourdough starter pdf": ["sourdough starter pdf", "sourdough starter guide pdf free"],
    "sourdough starter guide": ["sourdough starter guide", "sourdough starter guide printable"],
    "sourdough starter checklist": ["sourdough starter checklist"],
    "tomatoes in pots": [],
}


def test_end_to_end(tmp_path, monkeypatch):
    def fake_suggest(http, q, hl, gl, youtube=False):
        return list(FAKE_SUGGEST.get(q, []))

    monkeypatch.setattr(autocomplete, "suggest", fake_suggest)
    monkeypatch.setattr(trends.Http, "get", lambda self, *a, **k: None)
    out, data = tmp_path / "reports", tmp_path / "data"
    rc = cli.main(["--markets", "US,UK", "--quick", "--no-reddit", "--no-stackexchange", "--date", "2026-12-19",
                   "--out", str(out), "--data", str(data)])
    assert rc == 0
    md = (out / "2026-12-19.md").read_text()
    js = json.loads((out / "2026-12-19.json").read_text())
    labels = [t["topic"] for t in js["top"]]
    assert "make sourdough starter" in labels
    assert not any("money" in l for l in labels)
    top = next(t for t in js["top"] if t["core"] == "sourdough starter")
    assert top["scores"]["product_fit"] > 0
    assert "Top 10 in United Kingdom" in md
    assert (data / "history.csv").exists()
    assert (out / "2026-12-19.pdf").read_bytes()[:4] == b"%PDF"


def test_unknown_market_fails_cleanly():
    with pytest.raises(SystemExit):
        cli.main(["--markets", "XX"])


# ---------- http throttling ----------

class _Resp:
    def __init__(self, code):
        self.status_code = code


def test_http_backs_off_and_slows_down(monkeypatch):
    from demand_finder.http import Http

    slept = []
    http = Http(delay=0.0, retries=3, cooldown=60, sleep=slept.append)
    codes = iter([429, 429, 200])
    monkeypatch.setattr(http.session, "get", lambda *a, **k: _Resp(next(codes)))
    assert http.get("https://suggestqueries.google.com/x") is not None
    assert http.host_delay["suggestqueries.google.com"] > 0
    assert http.status["suggestqueries.google.com 429"] == 2
    assert sum(slept) >= 15  # 5s + 10s backoff


def test_readable_title_drops_market_words():
    from demand_finder.topics import readable_title
    assert readable_title("aquarium", Counter({"aquarium for beginners uk": 2})) == "aquarium for beginners"


def test_per_market_ranking_and_discoveries():
    a = _topic("knitting", 6, 6, markets=("US", "UK"))
    a.market_demand = {"US": 1.0, "UK": 9.0}
    a.origins = {"niche"}
    b = _topic("fruit fly", 6, 6, markets=("US", "UK"))
    b.market_demand = {"US": 9.0, "UK": 1.0}
    b.origins = {"intent"}
    ranked = scoring.score([a, b], SETTINGS["weights"])
    assert scoring.rank_for_market(ranked, "US", SETTINGS["weights"])[0] is b
    assert scoring.rank_for_market(ranked, "UK", SETTINGS["weights"])[0] is a
    assert scoring.discoveries(ranked) == [b]


def test_probe_ignores_software_queries(monkeypatch):
    replies = {"canva pdf": ["canva pdf", "canva pdf editor", "canva pdf to jpg"], "canva guide": ["canva guide for beginners"]}
    monkeypatch.setattr(autocomplete, "suggest", lambda http, q, hl, gl, youtube=False: replies.get(q, []))
    found, free, hits = autocomplete.probe(None, "canva", {"hl": "en", "gl": "us"}, SEEDS["en"])
    assert found == ["canva pdf", "canva guide for beginners"]
    assert hits == 2
