"""Render the daily report JSON as a clean PDF summary to read and pick from."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

INK = colors.HexColor("#1f2937")
MUTED = colors.HexColor("#6b7280")
ACCENT = colors.HexColor("#2563eb")
RULE = colors.HexColor("#e5e7eb")
ZEBRA = colors.HexColor("#f8fafc")
GOOD = colors.HexColor("#15803d")
MID = colors.HexColor("#b45309")
LOW = colors.HexColor("#b91c1c")

_ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=_ss["Title"], fontSize=20, leading=24, textColor=INK, alignment=TA_LEFT, spaceAfter=2)
H2 = ParagraphStyle("H2", parent=_ss["Heading2"], fontSize=13, leading=16, textColor=INK, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("Body", parent=_ss["BodyText"], fontSize=8.5, leading=11, textColor=INK)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=7.5, leading=9.5, textColor=MUTED)
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=7.8, leading=9.6)
CELL_B = ParagraphStyle("CellB", parent=CELL, fontName="Helvetica-Bold")
HEAD = ParagraphStyle("Head", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white)


def _p(text, style=CELL) -> Paragraph:
    return Paragraph(escape(str(text)), style)


def _fmt_int(n) -> str:
    if n is None or n == "":
        return "-"
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1000:.0f}K"
    if n >= 1000:
        return f"{n / 1000:.1f}K"
    return str(n)


def _score_colour(v: float):
    return GOOD if v >= 75 else MID if v >= 55 else LOW


def _volume_cell(t: dict, markets: list[str]) -> str:
    vols = t.get("search_volume") or {}
    if not vols:
        return "-"
    return " / ".join(f"{m} {_fmt_int((vols.get(m) or {}).get('volume'))}" for m in markets if m in vols) or "-"


def _competition_cell(t: dict) -> str:
    vols = t.get("search_volume") or {}
    idx = [v.get("competition_index") for v in vols.values() if v.get("competition_index") is not None]
    if not idx:
        return "-"
    i = max(idx)
    label = "low" if i < 34 else "medium" if i < 67 else "high"
    return f"{label} ({i})"


def _table(header: list[str], rows: list[list], widths: list[float]) -> Table:
    data = [[Paragraph(escape(h), HEAD) for h in header]] + rows
    tbl = Table(data, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for r in range(1, len(data)):
        if r % 2 == 0:
            style.append(("BACKGROUND", (0, r), (-1, r), ZEBRA))
    tbl.setStyle(TableStyle(style))
    return tbl


def _topic_rows(items: list[dict], markets: list[str], with_volume: bool) -> list[list]:
    rows = []
    for i, t in enumerate(items, 1):
        s = t["scores"]
        score = Paragraph(f'<font color="{_score_colour(t["score"]).hexval()}"><b>{t["score"]:.0f}</b></font>', CELL)
        ex = "; ".join(t.get("example_queries", [])[:3])
        row = [_p("[  ]"), _p(i), _p(t["topic"], CELL_B), score]
        if with_volume:
            row += [_p(_volume_cell(t, markets)), _p(_competition_cell(t))]
        row += [_p(f"{s['product_fit']:.0f}"), _p(f"{s['intent']:.0f}"), _p(f"{s['evergreen']:.0f}"),
                _p(", ".join(t.get("markets", []))), _p(ex, SMALL), _p(t.get("suggested_angle", ""), SMALL)]
        rows.append(row)
    return rows


def _topic_table(items: list[dict], markets: list[str], with_volume: bool, avail: float) -> Table:
    if with_volume:
        header = ["Pick", "#", "Topic", "Score", "Searches / mo", "Ads comp.", "PDF fit", "Intent", "Evergr.", "Markets", "Example searches", "PDF angle"]
        fixed = [9, 6, 38, 11, 30, 19, 11, 11, 14, 15]
    else:
        header = ["Pick", "#", "Topic", "Score", "PDF fit", "Intent", "Evergr.", "Markets", "Example searches", "PDF angle"]
        fixed = [9, 6, 44, 11, 11, 11, 14, 15]
    fixed = [w * mm for w in fixed]
    rest = avail - sum(fixed)
    widths = fixed + [rest * 0.55, rest * 0.45]
    return _table(header, _topic_rows(items, markets, with_volume), widths)


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 8 * mm, "The Demand Finder - daily demand report")
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build(payload: dict, out_path: Path, market_names: dict[str, str] | None = None) -> Path:
    market_names = market_names or {}
    markets = payload.get("markets", [])
    day = dt.date.fromisoformat(payload["date"])
    top = payload.get("top", [])
    with_volume = any(t.get("search_volume") for t in top)

    doc = SimpleDocTemplate(
        str(out_path), pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
        title=f"Demand report {day.isoformat()}", author="The Demand Finder",
    )
    avail = doc.width
    story = []

    story.append(Paragraph(f"Demand report, {day:%A %d %B %Y}", H1))
    names = ", ".join(market_names.get(m, m) for m in markets)
    st = payload.get("stats", {})
    sources = ["Google + YouTube suggestions", "Google Trends"]
    if st.get("signals_stackexchange"):
        sources.append("Stack Exchange")
    if any(k.startswith("signals_reddit") and v for k, v in st.items()):
        sources.append("Reddit")
    if with_volume:
        sources.append("Google Ads search volumes")
    story.append(Paragraph(
        f"<b>Markets:</b> {escape(names)} &nbsp;&nbsp; <b>Sources:</b> {escape(', '.join(sources))} &nbsp;&nbsp; "
        f"<b>Searches analysed:</b> {sum(v for k, v in st.items() if k.startswith('signals_')):,}", BODY))
    story.append(Spacer(1, 3))
    story.append(Paragraph(
        "<b>How to read it.</b> Score is 0-100: demand 30%, buying intent 20%, PDF fit 25%, evergreen 15%, breadth 10%. "
        "<b>PDF fit</b> = how often Google completes the topic with pdf / guide / checklist / template / printable / workbook / "
        "planner / book (lower when people mostly want it free). "
        + ("<b>Searches / mo</b> = Google monthly searches per country; <b>Ads comp.</b> = how many advertisers bid on it. " if with_volume else
           "<i>Monthly search numbers are off (no DataForSEO key yet).</i> ")
        + "Health and money topics are filtered out. Tick <b>Pick</b> on the ones you want validated.", SMALL))
    story.append(Spacer(1, 6))

    story.append(Paragraph(f"Top {min(20, len(top))} topics", H2))
    story.append(_topic_table(top[:20], markets, with_volume, avail))

    found = payload.get("new_problems", [])
    if found:
        story.append(PageBreak())
        story.append(Paragraph("New problems found (outside the niche list)", H2))
        story.append(Paragraph("Found through open problem searches like \"how to get rid of...\", \"why does my...\", "
                               "\"what to do when...\". Fresh ideas rather than the niches we feed in.", SMALL))
        story.append(Spacer(1, 4))
        story.append(_topic_table(found[:15], markets, with_volume, avail))

    per_market = payload.get("per_market", {})
    if per_market:
        story.append(PageBreak())
        cols = []
        for code, items in per_market.items():
            rows = [[_p(i), _p(t["topic"], CELL_B), _p(f"{t['score']:.0f}"),
                     _p(_fmt_int((t.get("search_volume", {}).get(code) or {}).get("volume")) if with_volume else "-")]
                    for i, t in enumerate(items[:10], 1)]
            w = avail / max(len(per_market), 1) - 6 * mm
            tbl = _table(["#", "Topic", "Score", "Searches"], rows, [6 * mm, w - 34 * mm, 12 * mm, 16 * mm])
            cols.append([Paragraph(f"Top 10 in {escape(market_names.get(code, code))}", H2), tbl])
        grid = Table([cols], colWidths=[avail / len(cols)] * len(cols))
        grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(grid)

    downloads = [t for t in top if t.get("product_queries")][:12]
    if downloads:
        block = [Paragraph("What people want to download", H2)]
        for t in downloads:
            free = set(t.get("free_queries", []))
            qs = [f"{escape(q)}{' <i>(free)</i>' if q in free else ''}" for q in t["product_queries"][:6]]
            block.append(Paragraph(f"<b>{escape(t['topic'])}</b>: " + "; ".join(qs), BODY))
        story.append(KeepTogether(block))

    questions = payload.get("questions", [])
    if questions:
        story.append(Paragraph("Popular questions this week", H2))
        for q in questions[:12]:
            unit = "views" if q.get("source") == "stackexchange" else "upvotes"
            story.append(Paragraph(
                f'<a href="{escape(q["url"])}" color="#2563eb">{escape(q["title"])}</a> '
                f'<font color="#6b7280">({escape(q["where"])}, {q["weight"]:,} {unit})</font>', BODY))

    spikes = payload.get("spikes", [])
    if spikes:
        story.append(Paragraph("Spiking on Google Trends today (watch list)", H2))
        for s in spikes[:8]:
            story.append(Paragraph(f"{escape(s['market'])}: <b>{escape(s['query'])}</b>, ~{s['traffic']:,} searches", BODY))

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return out_path


def build_from_json(json_path: Path, out_path: Path | None = None, market_names: dict[str, str] | None = None) -> Path:
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    return build(payload, out_path or Path(json_path).with_suffix(".pdf"), market_names)
