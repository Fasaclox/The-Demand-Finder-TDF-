"""Score topics 0-100 on demand, intent, product fit, evergreen and breadth."""

from __future__ import annotations

from .models import Topic
from .topics import ANGLES, dominant_intent


def _percentiles(values: list[float]) -> list[float]:
    """Rank-based 0..100 so one huge outlier does not flatten everyone else."""
    if not values:
        return []
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    n = len(values)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        pct = 100.0 * ((i + j) / 2) / max(n - 1, 1)
        for k in range(i, j + 1):
            out[order[k]] = pct
        i = j + 1
    return out


def product_fit(t: Topic) -> float:
    """0..1. Share of probes (pdf, guide, checklist...) Google completes for this
    topic, discounted when most of them ask for something free."""
    if t.probes_run:
        hit_ratio = t.probes_with_hits / t.probes_run
        free_share = len(t.free_queries) / max(len(t.product_queries), 1)
        return hit_ratio * (1 - 0.5 * free_share)
    # not probed: fall back to product words already in the queries
    words = ("pdf", "guide", "checklist", "template", "printable", "planner", "book", "workbook")
    hits = sum(1 for q in t.queries if any(w in q for w in words))
    return min(hits / 3, 1.0) * 0.6


def evergreen(t: Topic, history_window: int) -> float:
    """0..1. Suggestions are steady demand; Trends-only topics are spikes.
    Repeated appearances across days push the score up."""
    base = 0.5 if (t.sources & {"google", "youtube"}) else 0.1
    repeat = min(t.days_seen / max(history_window, 1), 1.0)
    return min(1.0, base + 0.5 * repeat) if t.days_seen else base


def breadth(t: Topic) -> float:
    return min(1.0, ((len(t.sources) - 1) + (len(t.markets) - 1)) / 4)


def score(topics: list[Topic], weights: dict, history_window: int = 14) -> list[Topic]:
    if not topics:
        return []
    demand = _percentiles([t.demand_raw + 0.3 * len(t.queries) for t in topics])
    intent = [min(100.0, 100 * t.intent_hits / max(t.hits, 1)) for t in topics]
    total_w = sum(weights.values()) or 1.0
    for t, d, i in zip(topics, demand, intent):
        t.scores = {
            "demand": round(d, 1),
            "intent": round(i, 1),
            "product_fit": round(100 * product_fit(t), 1),
            "evergreen": round(100 * evergreen(t, history_window), 1),
            "breadth": round(100 * breadth(t), 1),
        }
        t.total = round(sum(t.scores[k] * weights.get(k, 0) for k in t.scores) / total_w, 1)
        t.angle = ANGLES[dominant_intent(t)]
    return sorted(topics, key=lambda t: t.total, reverse=True)
