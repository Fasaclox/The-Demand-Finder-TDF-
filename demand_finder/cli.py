"""Run the demand finder: collect -> group -> score -> probe -> report.

    python -m demand_finder                 # all enabled markets
    python -m demand_finder --markets US,DE # specific markets (enabled or not)
    python -m demand_finder --quick         # fewer seeds, for a fast test
"""

from __future__ import annotations

import argparse
import json
import datetime as dt
import logging
import sys
from collections import Counter
from pathlib import Path

import yaml

from . import history, report, scoring
from .http import Http
from .models import Signal
from . import mailer, pdf
from .sources import autocomplete, reddit, stackexchange, trends, volume
from .topics import build_topics, compile_exclusions, excluded, intents

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("demand_finder")


def load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def pick_markets(all_markets: dict, wanted: str | None) -> dict[str, dict]:
    if wanted:
        codes = [c.strip().upper() for c in wanted.split(",") if c.strip()]
        missing = [c for c in codes if c not in all_markets]
        if missing:
            raise SystemExit(f"Unknown market(s): {', '.join(missing)}. Known: {', '.join(all_markets)}")
        return {c: all_markets[c] for c in codes}
    return {c: m for c, m in all_markets.items() if m.get("enabled")}


def run(args: argparse.Namespace) -> int:
    cfg_dir = Path(args.config)
    markets_all = load_yaml(cfg_dir / "markets.yaml")["markets"]
    seeds_all = load_yaml(cfg_dir / "seeds.yaml")
    settings = load_yaml(cfg_dir / "settings.yaml")
    markets = pick_markets(markets_all, args.markets)
    if not markets:
        raise SystemExit("No markets enabled. Set enabled: true in config/markets.yaml or pass --markets.")

    today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    collect_cfg = dict(settings.get("collect", {}))
    if args.quick:
        collect_cfg.update(alphabet_expand_top=2, probe_top_topics=10)
    http = Http(delay=float(collect_cfg.get("request_delay", 1.0)))
    stats: Counter = Counter()
    exclusions = compile_exclusions(settings.get("exclude", {}))
    seeds_by_market = {c: seeds_all[m["seeds"]] for c, m in markets.items()}

    use_reddit = not args.no_reddit and reddit.enabled()
    if not args.no_reddit and not use_reddit:
        log.info("Reddit skipped: no REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET (see README).")
    signals: list[Signal] = []
    for code, m in markets.items():
        seeds = seeds_by_market[code]
        niches = settings.get("niches", {}).get(m["seeds"], [])
        if args.quick:
            seeds = {**seeds, "intent_seeds": seeds["intent_seeds"][:6]}
            niches = niches[:8]
        got = autocomplete.collect(http, code, m, seeds, niches, collect_cfg)
        stats[f"signals_suggest_{code}"] = len(got)
        signals += got
        if not args.no_trends:
            got = trends.collect(http, code, m)
            stats[f"signals_trends_{code}"] = len(got)
            signals += got
        if use_reddit and m.get("reddit"):
            got = reddit.collect(http, m["reddit"], code, settings.get("reddit", {}))
            stats[f"signals_reddit_{code}"] = len(got)
            signals += got
    if use_reddit:
        rcfg = settings.get("reddit", {})
        subs = rcfg.get("subreddits", [])[: 6 if args.quick else None]
        got = reddit.collect(http, subs, "GLOBAL", rcfg)
        stats["signals_reddit_global"] = len(got)
        signals += got

    if not args.no_stackexchange:
        secfg = settings.get("stackexchange", {})
        sites = secfg.get("sites", [])[: 4 if args.quick else None]
        got = stackexchange.collect(http, sites, secfg)
        stats["signals_stackexchange"] = len(got)
        signals += got

    if not signals:
        log.error("No data collected from any source (network blocked?).")
        return 2

    topics, reddit_unmatched = build_topics(signals, seeds_by_market, exclusions, stats)
    min_q = int(settings.get("report", {}).get("min_queries", 2))
    candidates = [t for t in topics.values() if t.hits >= min_q]
    stats["topics_found"] = len(topics)
    stats["topics_ranked"] = len(candidates)

    hist_path = Path(args.data) / "history.csv"
    hcfg = settings.get("history", {})
    window_days = int(hcfg.get("window_days", 35))
    window = int(hcfg.get("runs_for_full_evergreen", 6))   # earlier sightings needed for full evergreen score
    seen = history.load_days_seen(hist_path, today, window_days)
    for t in candidates:
        t.days_seen = seen.get(t.key, 0)

    weights = settings.get("weights", {})
    ranked = scoring.score(candidates, weights, window)

    # Product-fit probe on the leaders, then re-score.
    probe_n = int(collect_cfg.get("probe_top_topics", 40))
    to_probe = ranked[:probe_n] + [t for t in scoring.discoveries(ranked)[: max(probe_n // 2, 5)] if t not in ranked[:probe_n]]
    for t in to_probe:
        code = next((c for c in markets if c in t.markets), next(iter(markets)))
        t.product_queries, t.free_queries, t.probes_with_hits = autocomplete.probe(
            http, t.label, markets[code], seeds_by_market[code]
        )
        t.probes_run = len(seeds_by_market[code].get("product_probes", []))
    ranked = scoring.score(ranked, weights, window)

    # Real monthly search volumes (optional, needs DataForSEO keys).
    if volume.enabled() and not args.no_volume:
        n = int(settings.get("volume", {}).get("lookup_top", 150))
        if args.quick:
            n = 20
        priced = 0
        for code, m in markets.items():
            if not m.get("ads_location"):
                continue
            pool = [t for t in ranked if code in t.markets][:n]
            pool += [t for t in scoring.discoveries(ranked) if code in t.markets and t not in pool][: n // 5]
            priced += volume.apply(pool, code, int(m["ads_location"]), m["hl"])
        stats["keywords_priced"] = priced
        ranked = scoring.score(ranked, weights, window)
    else:
        log.info("Search volumes skipped: no DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD (see README).")

    per_market = {c: scoring.rank_for_market(ranked, c, weights) for c in markets}
    found = scoring.discoveries(ranked)

    # Trends is mostly news and sport. Keep only spikes that look like a
    # problem to solve or touch one of our niches.
    niche_phrases = {n.lower() for m in markets.values() for n in settings.get("niches", {}).get(m["seeds"], [])}
    spikes = [
        s for s in signals
        if s.source == "trends" and not excluded(s.text, exclusions)
        and (intents(s.text) or any(n in s.text for n in niche_phrases))
    ]
    spikes.sort(key=lambda s: s.weight, reverse=True)
    reddit_unmatched.sort(key=lambda s: s.weight, reverse=True)

    stats["http_calls"] = http.calls
    stats["http_failures"] = http.failures
    for k, v in http.status.items():
        stats[f"http {k}"] = v
    top_n = int(settings.get("report", {}).get("top_n", 30))
    md, js = report.write(Path(args.out), today, markets_all, ranked, per_market, found, spikes, reddit_unmatched, stats, top_n)
    if not args.no_history:
        history.append(hist_path, today, ranked)
    log.info("Report written: %s and %s", md, js)

    if not args.no_pdf:
        names = {c: m["name"] for c, m in markets_all.items()}
        pdf_path = pdf.build_from_json(js, js.with_suffix(".pdf"), names)
        log.info("PDF written: %s", pdf_path)
        if args.email:
            payload = json.loads(js.read_text(encoding="utf-8"))
            ecfg = settings.get("email", {})
            ok = mailer.send(f"Demand report {today.isoformat()}: top picks inside", mailer.summary_text(payload),
                             pdf_path, ecfg.get("smtp_host", "smtp.gmail.com"), int(ecfg.get("smtp_port", 465)))
            if not ok and mailer.configured():
                return 3
    print(md)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="demand_finder", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--markets", help="Comma-separated market codes, e.g. US,UK. Default: all enabled.")
    p.add_argument("--quick", action="store_true", help="Fewer seeds and probes, for a fast test run.")
    p.add_argument("--no-trends", action="store_true", help="Skip Google Trends.")
    p.add_argument("--no-reddit", action="store_true", help="Skip Reddit.")
    p.add_argument("--no-stackexchange", action="store_true", help="Skip Stack Exchange.")
    p.add_argument("--no-volume", action="store_true", help="Skip DataForSEO search volumes even if keys are set.")
    p.add_argument("--no-pdf", action="store_true", help="Do not build the PDF summary.")
    p.add_argument("--email", action="store_true", help="Email the PDF (needs SMTP_USER, SMTP_PASSWORD, REPORT_EMAIL_TO).")
    p.add_argument("--no-history", action="store_true", help="Do not update data/history.csv.")
    p.add_argument("--date", help="Report date (YYYY-MM-DD). Default: today.")
    p.add_argument("--config", default=str(ROOT / "config"))
    p.add_argument("--out", default=str(ROOT / "reports"))
    p.add_argument("--data", default=str(ROOT / "data"))
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
