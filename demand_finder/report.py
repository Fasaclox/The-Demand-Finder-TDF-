"""Write the daily report as Markdown (for reading) and JSON (for tools)."""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from pathlib import Path

from .models import Signal, Topic


def _md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def topic_dict(t: Topic) -> dict:
    return {
        "topic": t.title or t.label,
        "core": t.label,
        "key": t.key,
        "score": t.total,
        "scores": t.scores,
        "markets": sorted(t.markets),
        "sources": sorted(t.sources),
        "query_count": len(t.queries),
        "example_queries": t.examples,
        "product_queries": t.product_queries[:10],
        "free_queries": t.free_queries[:10],
        "trend_traffic": t.trend_traffic,
        "question_votes": t.question_votes,
        "search_volume": t.volumes,
        "total_monthly_searches": t.total_volume,
        "days_seen_before": t.days_seen,
        "suggested_angle": t.angle,
        "links": t.links[:5],
    }


def write(
    out_dir: Path,
    today: dt.date,
    markets: dict[str, dict],
    ranked: list[Topic],
    per_market: dict[str, list[Topic]],
    found: list[Topic],
    spikes: list[Signal],
    questions: list[Signal],
    stats: Counter,
    top_n: int,
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{today.isoformat()}.md"
    json_path = out_dir / f"{today.isoformat()}.json"
    names = ", ".join(f"{markets[c]['name']} ({c})" for c in per_market)

    L: list[str] = []
    L.append(f"# Demand report, {today:%A %d %B %Y}")
    L.append("")
    L.append(f"Markets: {names}. Health and money topics are filtered out.")
    L.append("")
    L.append("**Score** (0-100) = demand 30% + buying intent 20% + product fit 25% + evergreen 15% + breadth 10%. "
             "*Product fit* = how many of `pdf / guide / checklist / template / printable / workbook / planner / book` "
             "Google auto-completes for the topic, discounted when people mostly want it free. "
             "*Evergreen* rises each day a topic shows up again.")
    L.append("")
    L.append(f"## Top {min(top_n, len(ranked))} topics overall")
    L.append("")
    L.append("| # | Topic | Score | Demand | Intent | Product fit | Evergreen | Markets | Example searches | PDF angle |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for i, t in enumerate(ranked[:top_n], 1):
        ex = "; ".join(_md_escape(q) for q in t.examples[:3])
        s = t.scores
        L.append(
            f"| {i} | **{_md_escape(t.title or t.label)}** | **{t.total:.0f}** | {s['demand']:.0f} | {s['intent']:.0f} | "
            f"{s['product_fit']:.0f} | {s['evergreen']:.0f} | {', '.join(sorted(t.markets))} | {ex} | {t.angle} |"
        )
    L.append("")

    probed = [t for t in ranked[:top_n] if t.product_queries]
    if probed:
        L.append("## What people want to download")
        L.append("")
        L.append("Product-style searches Google suggests for the top topics (free ones marked).")
        L.append("")
        for t in probed[:15]:
            qs = [f"{q} *(free)*" if q in t.free_queries else q for q in t.product_queries[:6]]
            L.append(f"- **{_md_escape(t.title or t.label)}**: " + "; ".join(_md_escape(q) for q in qs))
        L.append("")

    if found:
        L.append("## New problems found (outside the niche list)")
        L.append("")
        L.append("Found through open problem searches (\"how to get rid of...\", \"why does my...\", \"what to do when...\"), "
                 "not from the niches we feed in. This is where fresh ideas come from.")
        L.append("")
        L.append("| # | Topic | Score | Product fit | Markets | Example searches | PDF angle |")
        L.append("|---|---|---|---|---|---|---|")
        for i, t in enumerate(found[:20], 1):
            ex = "; ".join(_md_escape(q) for q in t.examples[:3])
            L.append(f"| {i} | **{_md_escape(t.title or t.label)}** | {t.total:.0f} | {t.scores['product_fit']:.0f} | "
                     f"{', '.join(sorted(t.markets))} | {ex} | {t.angle} |")
        L.append("")

    for code, items in per_market.items():
        L.append(f"## Top 10 in {markets[code]['name']}")
        L.append("")
        if not items:
            L.append("_No suggestion data came back for this market in this run (the source refused or throttled us). See run details._")
            L.append("")
        for i, t in enumerate(items[:10], 1):
            L.append(f"{i}. **{_md_escape(t.title or t.label)}** ({t.market_total.get(code, t.total):.0f}): {_md_escape('; '.join(t.examples[:2]))}")
        L.append("")

    if spikes:
        L.append("## Spiking today on Google Trends (watch list)")
        L.append("")
        L.append("Short-term spikes after filtering out news, sport, celebrities, health and money. "
                 "Only worth a guide if it keeps coming back.")
        L.append("")
        for s in spikes[:15]:
            link = f" ([news]({s.url}))" if s.url else ""
            L.append(f"- {s.market}: **{_md_escape(s.text)}**, ~{int(s.weight):,} searches{link}")
        L.append("")

    if questions:
        L.append("## Popular questions this week (Stack Exchange / Reddit)")
        L.append("")
        for s in questions[:15]:
            unit = "views" if s.source == "stackexchange" else "upvotes"
            L.append(f"- [{_md_escape(s.text)}]({s.url}) ({s.seed}, {int(s.weight):,} {unit})")
        L.append("")

    L.append("## Run details")
    L.append("")
    for k in sorted(stats):
        L.append(f"- {k.replace('_', ' ')}: {stats[k]:,}")
    L.append("")
    md_path.write_text("\n".join(L), encoding="utf-8")

    payload = {
        "date": today.isoformat(),
        "markets": list(per_market),
        "top": [topic_dict(t) for t in ranked[:top_n]],
        "per_market": {c: [topic_dict(t) for t in items[:10]] for c, items in per_market.items()},
        "new_problems": [topic_dict(t) for t in found[:20]],
        "spikes": [{"market": s.market, "query": s.text, "traffic": int(s.weight), "url": s.url} for s in spikes[:25]],
        "questions": [{"title": s.text, "source": s.source, "where": s.seed, "weight": int(s.weight), "url": s.url} for s in questions[:25]],
        "stats": dict(stats),
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return md_path, json_path
