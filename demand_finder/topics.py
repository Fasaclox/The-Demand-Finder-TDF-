"""Turn raw queries into topics: filtering, normalising, grouping, intent."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from .models import Signal, Topic

STOPWORDS = {
    "a", "an", "the", "my", "your", "our", "his", "her", "their", "its", "of", "in", "on", "for", "with",
    "from", "at", "to", "and", "or", "is", "are", "be", "it", "this", "that", "i", "you", "me", "do",
    "does", "so", "out", "up", "off", "without", "into", "by", "when", "if", "what", "how", "why", "can",
    "will", "get", "keep", "own", "yourself", "own", "some", "any", "all", "very", "really",
    # de / fr / es / it / nl articles and pronouns
    "der", "die", "das", "ein", "eine", "mein", "meine", "le", "la", "les", "un", "une", "mon", "ma",
    "el", "los", "las", "una", "mi", "il", "lo", "gli", "de", "het", "een", "mijn", "du", "des", "di",
}

INTENT_PATTERNS = {
    "fix": r"\b(get rid of|fix|stop|repair|remove|prevent|why (is|does|do) my|what to do (when|if)|not working|won't|keeps)\b",
    "learn": r"\b(how to|how do (i|you)|learn|beginners?|step by step|tutorial|start|starting|guide|for dummies|basics)\b",
    "choose": r"\b(best|vs|versus|which|choose|top \d+|review|compare)\b",
    "plan": r"\b(plan|planner|planning|checklist|schedule|template|list|organi[sz]e|routine|timeline)\b",
    "ideas": r"\b(ideas?|inspiration|projects?|patterns?|recipes?|crafts?|activities)\b",
}
INTENT_RE = {k: re.compile(v) for k, v in INTENT_PATTERNS.items()}

ANGLES = {
    "fix": "Troubleshooting guide: causes, step-by-step fixes, prevention checklist",
    "learn": "Beginner's step-by-step guide with a 30-day practice plan",
    "choose": "Buyer's guide: comparison tables, picks by budget and use case",
    "plan": "Planner + checklist pack (printable), with a timeline",
    "ideas": "Idea book: 50+ ideas/projects with instructions and supply lists",
}

_PUNCT = re.compile(r"[^\w\s'&-]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def clean(text: str) -> str:
    text = _PUNCT.sub(" ", text.lower())
    return _SPACES.sub(" ", text).strip()


def compile_exclusions(exclude_cfg: dict) -> dict[str, re.Pattern]:
    out = {}
    for group, words in (exclude_cfg or {}).items():
        if words:
            alt = "|".join(sorted((re.escape(w.lower()) for w in words), key=len, reverse=True))
            out[group] = re.compile(rf"(?<![\w]){'(?:' + alt + ')'}(?![\w])")
    return out


def excluded(text: str, patterns: dict[str, re.Pattern]) -> str | None:
    """Return the name of the exclusion group that matches, or None."""
    t = clean(text)
    for group, pat in patterns.items():
        if pat.search(t):
            return group
    return None


def core_phrase(text: str, prefixes: list[str], suffixes: list[str]) -> str:
    """Strip intent openers and filler to get the thing the query is about."""
    t = clean(text)
    prefixes = sorted({clean(p) for p in prefixes}, key=len, reverse=True)
    suffixes = sorted({clean(s) for s in suffixes}, key=len, reverse=True)
    changed = True
    while changed:
        changed = False
        for p in prefixes:
            if p and (t == p or t.startswith(p + " ")):
                t = t[len(p):].strip()
                changed = True
                break
        for s in suffixes:
            if s and (t == s or t.endswith(" " + s)):
                t = t[: len(t) - len(s)].strip()
                changed = True
                break
        words = t.split()
        while words and words[0] in STOPWORDS:
            words.pop(0)
            changed = True
        while words and words[-1] in STOPWORDS:
            words.pop()
            changed = True
        t = " ".join(words)
    return t


def stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def topic_key(core: str) -> str:
    toks = {stem(w) for w in core.split() if w not in STOPWORDS and len(w) > 1}
    return " ".join(sorted(toks))


def intents(text: str) -> list[str]:
    t = clean(text)
    return [name for name, pat in INTENT_RE.items() if pat.search(t)]


TITLE_PREFIXES = re.compile(
    r"^(how (to|do i|do you|can i)|(the )?best way to|what('s| is) the best way to|can i|is it possible to)\s+"
)


TITLE_TAIL = re.compile(r"(\s+(uk|usa|us|20\d\d|pdf|free|download|printable))+$")


def readable_title(core: str, queries: Counter) -> str:
    """Prefer the shortest popular query with only the question words removed,
    e.g. 'get rid of fruit flies' rather than just 'fruit flies'."""
    best = None
    for q, _ in queries.most_common(5):
        cand = TITLE_PREFIXES.sub("", clean(q)).strip()
        cand = TITLE_TAIL.sub("", cand).strip()
        if core in cand and (best is None or len(cand) < len(best)):
            best = cand
    return best or core


QUESTION_SOURCES = {"reddit", "stackexchange"}


def _demand_contribution(sig: Signal) -> float:
    if sig.source in ("google", "youtube"):
        return max(0.1, (10 - sig.rank) / 10)          # top suggestion = 1.0
    if sig.source == "trends":
        return math.log10(max(sig.weight, 10)) / 2      # 100k+ searches ~ 2.5
    if sig.source in QUESTION_SOURCES:
        return math.log10(max(sig.weight, 1) + 1) / 2
    return 0.5


def build_topics(
    signals: list[Signal],
    seeds_by_market: dict[str, dict],
    exclusions: dict[str, re.Pattern],
    stats: Counter,
) -> tuple[dict[str, Topic], list[Signal]]:
    """Group signals into topics. Reddit titles are attached to matching topics;
    the ones that match nothing are returned separately as raw questions."""
    topics: dict[str, Topic] = {}
    labels: dict[str, Counter] = defaultdict(Counter)
    query_counts: dict[str, Counter] = defaultdict(Counter)
    seen: set[tuple[str, str, str]] = set()
    reddit_pending: list[Signal] = []

    for sig in signals:
        group = excluded(sig.text, exclusions)
        if group:
            stats[f"excluded_{group}"] += 1
            continue
        if sig.source in QUESTION_SOURCES:
            reddit_pending.append(sig)
            continue
        dedupe = (sig.text, sig.source, sig.market)
        if dedupe in seen:
            continue
        seen.add(dedupe)

        seeds = seeds_by_market.get(sig.market, {})
        core = core_phrase(sig.text, seeds.get("strip_prefixes", []), seeds.get("strip_suffixes", []))
        key = topic_key(core)
        if not key or len(key) < 3:
            stats["too_generic"] += 1
            continue
        # The core itself can carry excluded words that the full text hid.
        if excluded(core, exclusions):
            stats["excluded_core"] += 1
            continue

        t = topics.setdefault(key, Topic(key=key))
        labels[key][core] += 1
        query_counts[key][sig.text] += 1
        t.queries.add(sig.text)
        t.hits += 1
        t.sources.add(sig.source)
        t.markets.add(sig.market)
        contrib = _demand_contribution(sig)
        t.demand_raw += contrib
        t.market_demand[sig.market] = t.market_demand.get(sig.market, 0.0) + contrib
        if sig.origin:
            t.origins.add(sig.origin)
        if intents(sig.text):
            t.intent_hits += 1
        if sig.source == "trends":
            t.trend_traffic = max(t.trend_traffic, int(sig.weight))
            if sig.url:
                t.links.append(sig.url)
        if len(t.examples) < 6 and sig.text not in t.examples:
            t.examples.append(sig.text)

    for key, t in topics.items():
        t.label = labels[key].most_common(1)[0][0]
        t.title = readable_title(t.label, query_counts[key])

    # Attach Reddit questions to topics whose words all appear in the title.
    unmatched: list[Signal] = []
    index = sorted(topics.values(), key=lambda x: -len(x.key.split()))
    for sig in reddit_pending:
        words = {stem(w) for w in clean(sig.text).split()}
        hit = next((t for t in index if len(t.key.split()) >= 2 and set(t.key.split()) <= words), None)
        if hit:
            hit.sources.add(sig.source)
            if sig.market != "GLOBAL":
                hit.markets.add(sig.market)
            hit.question_votes += int(sig.weight)
            hit.demand_raw += _demand_contribution(sig)
            if sig.market != "GLOBAL":
                hit.market_demand[sig.market] = hit.market_demand.get(sig.market, 0.0) + _demand_contribution(sig)
            if sig.url and len(hit.links) < 5:
                hit.links.append(sig.url)
        else:
            unmatched.append(sig)
    return topics, unmatched


def dominant_intent(t: Topic) -> str:
    counts: Counter = Counter()
    for q in t.queries:
        counts.update(intents(q))
    if not counts:
        return "learn"
    return counts.most_common(1)[0][0]
