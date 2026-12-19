"""Data shapes shared across the demand finder."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Signal:
    """One raw observation: a query or title seen in one source for one market."""

    text: str
    source: str          # google, youtube, trends, reddit, stackexchange
    market: str          # US, UK, ...
    rank: int = 0        # position in the suggestion list (0 = top)
    weight: float = 1.0  # source-specific strength (e.g. trends traffic, reddit upvotes)
    seed: str = ""
    url: str = ""
    origin: str = ""     # "intent" (open discovery) or "niche" (from the niche list)


@dataclass
class Topic:
    """Signals grouped under one normalised topic key."""

    key: str
    label: str = ""            # core phrase, used for probing
    title: str = ""            # readable name for the report
    queries: set[str] = field(default_factory=set)
    sources: set[str] = field(default_factory=set)
    markets: set[str] = field(default_factory=set)
    hits: int = 0              # observations across sources and markets
    demand_raw: float = 0.0
    market_demand: dict[str, float] = field(default_factory=dict)
    origins: set[str] = field(default_factory=set)
    intent_hits: int = 0
    trend_traffic: int = 0
    question_votes: int = 0    # upvotes/views on matching Reddit or Stack Exchange questions
    examples: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    # product probe results
    product_queries: list[str] = field(default_factory=list)
    free_queries: list[str] = field(default_factory=list)
    probes_with_hits: int = 0
    probes_run: int = 0
    # history
    days_seen: int = 0
    # scores 0..100
    scores: dict[str, float] = field(default_factory=dict)
    total: float = 0.0
    market_total: dict[str, float] = field(default_factory=dict)
    # market -> {keyword, volume, cpc, competition, competition_index, monthly}
    volumes: dict[str, dict] = field(default_factory=dict)

    @property
    def total_volume(self) -> int:
        return sum(int(v.get("volume") or 0) for v in self.volumes.values())
    angle: str = ""
