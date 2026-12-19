"""Day-by-day history in data/history.csv, so the tool can tell lasting demand
from one-day spikes and so every run is tracked in git."""

from __future__ import annotations

import csv
import datetime as dt
from collections import defaultdict
from pathlib import Path

from .models import Topic

FIELDS = ["date", "key", "label", "markets", "sources", "queries", "total", "demand", "intent", "product_fit", "evergreen", "breadth"]


def load_days_seen(path: Path, today: dt.date, window: int) -> dict[str, int]:
    """How many distinct earlier days (within `window`) each topic key appeared on."""
    if not path.exists():
        return {}
    start = today - dt.timedelta(days=window)
    days: dict[str, set] = defaultdict(set)
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                d = dt.date.fromisoformat(row["date"])
            except (KeyError, ValueError):
                continue
            if start <= d < today:
                days[row["key"]].add(d)
    return {k: len(v) for k, v in days.items()}


def append(path: Path, today: dt.date, topics: list[Topic], limit: int = 200) -> None:
    """Store today's top topics. Re-running on the same day replaces that day."""
    rows = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("date") != today.isoformat()]
    for t in topics[:limit]:
        rows.append({
            "date": today.isoformat(),
            "key": t.key,
            "label": t.label,
            "markets": "|".join(sorted(t.markets)),
            "sources": "|".join(sorted(t.sources)),
            "queries": len(t.queries),
            "total": t.total,
            **{k: t.scores.get(k, 0) for k in ("demand", "intent", "product_fit", "evergreen", "breadth")},
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
