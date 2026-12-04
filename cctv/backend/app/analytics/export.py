"""CSV and PDF rendering (Phase 6F). CSV is stdlib; PDF uses ReportLab. Both are generated in memory from already
tenant-scoped rows, and are size-capped."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

CSV_MAX_ROWS = 50_000
PDF_MAX_ROWS = 2_000
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v) -> str:
    """Neutralise spreadsheet formula injection (a seat label like '=HYPERLINK(...)' must stay text)."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(_FORMULA) else s


def to_csv(columns: list[tuple[str, str]], rows: list[dict]) -> bytes:
    """columns = [(key, header)]. UTF-8 with BOM so Excel opens non-ASCII names correctly."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([h for _, h in columns])
    for r in rows[:CSV_MAX_ROWS]:
        w.writerow([safe_cell(r.get(k)) for k, _ in columns])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def to_pdf(title: str, subtitle: str, columns: list[tuple[str, str]], rows: list[dict]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title=title, author="TexaVision AI")
    st = getSampleStyleSheet()
    cell = st["BodyText"].clone("cell", fontSize=8, leading=10)
    shown = rows[:PDF_MAX_ROWS]
    data = [[Paragraph(h, cell) for _, h in columns]]
    for r in shown:
        data.append([Paragraph(_esc(r.get(k)), cell) for k, _ in columns])
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#9ca3af")),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")]),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story = [Paragraph(_esc(title), st["Title"]), Paragraph(_esc(subtitle), st["Normal"]), Spacer(1, 6 * mm)]
    story.append(table if shown else Paragraph("No data for the selected period.", st["Normal"]))
    if len(rows) > len(shown):
        story += [Spacer(1, 3 * mm), Paragraph(f"Showing the first {len(shown)} of {len(rows)} rows. Use the CSV export for the full data.", st["Italic"])]
    story += [Spacer(1, 4 * mm), Paragraph(f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by TexaVision AI", st["Italic"])]
    doc.build(story)
    return buf.getvalue()


def _esc(v) -> str:
    s = "" if v is None else str(v)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
