"""Report Generation: one answer as CSV, Excel or PDF, built only from stored results."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_PDF_ROWS, _CHART_POINTS = 100, 30
_PALETTE = ("#4f46e5", "#0891b2", "#d97706", "#059669", "#db2777", "#7c3aed", "#dc2626", "#64748b")


def safe_cell(value):
    """Stops spreadsheet formula injection from text in the uploaded data."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def to_csv(answer: dict) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([safe_cell(c) for c in answer["columns"]])
    for row in answer["rows"]:
        writer.writerow([safe_cell(row.get(c)) for c in answer["columns"]])
    return out.getvalue().encode("utf-8-sig")


def _series(answer: dict) -> tuple[list[str], list[float]] | None:
    chart = answer.get("chart") or {}
    if chart.get("type") not in ("bar", "line", "pie", "histogram"):
        return None
    points = [(str(r[chart["x"]]), r[chart["y"]]) for r in chart["data"]
              if isinstance(r.get(chart["y"]), (int, float))][:_CHART_POINTS]
    return ([p[0] for p in points], [p[1] for p in points]) if points else None


def _grid(chart: dict) -> tuple[list[str], list[str], dict]:
    """A heatmap as column labels, row labels and {(column, row): value}."""
    x, series, y = chart["x"], chart["series"], chart["y"]
    across = list(dict.fromkeys(r[x] for r in chart["data"]))
    down = list(dict.fromkeys(r[series] for r in chart["data"]))
    return across, down, {(r[x], r[series]): r[y] for r in chart["data"]}


def to_xlsx(answer: dict, meta: dict) -> bytes:
    book = Workbook()
    summary = book.active
    summary.title = "Summary"
    for label, value in [("Question", answer["question"]), ("Dataset", meta["dataset"]),
                         ("Answered", meta["asked_at"]), ("Answer", answer["explanation"])]:
        summary.append([label, safe_cell(value)])
    for kpi in answer["analysis"]["kpis"]:
        summary.append([safe_cell(kpi["label"]), kpi["value"]])
    summary.column_dimensions["A"].width, summary.column_dimensions["B"].width = 28, 90
    data = book.create_sheet("Data")
    data.append([safe_cell(c) for c in answer["columns"]])
    for cell in data[1]:
        cell.font = Font(bold=True)
    for row in answer["rows"]:
        data.append([safe_cell(row.get(c)) for c in answer["columns"]])
    chart_info = answer.get("chart") or {}
    series = _series(answer)
    if series:
        # The plotted points get their own sheet: a histogram's bins are not result rows.
        sheet = book.create_sheet("Chart")
        sheet.append([safe_cell(chart_info["x"]), safe_cell(chart_info["y"])])
        for label, value in zip(*series):
            sheet.append([safe_cell(label), value])
        chart = {"line": LineChart, "pie": PieChart}.get(chart_info["type"], BarChart)()
        last = len(series[0]) + 1
        chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=last), titles_from_data=True)
        chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=last))
        chart.width = 24
        sheet.add_chart(chart, "D2")
    if chart_info.get("type") == "heatmap":
        sheet = book.create_sheet("Heatmap")
        across, down, cells = _grid(chart_info)
        sheet.append([safe_cell(chart_info["series"]), *[safe_cell(a) for a in across]])
        for row in down:
            sheet.append([safe_cell(row), *[cells.get((a, row)) for a in across]])
        sheet.conditional_formatting.add(
            f"B2:{get_column_letter(len(across) + 1)}{len(down) + 1}",
            ColorScaleRule(start_type="min", start_color="EEF2FF", end_type="max", end_color="6366F1"))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def to_pdf(answer: dict, meta: dict) -> bytes:
    out = io.BytesIO()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(out, pagesize=A4, title="Business report", author=meta["organisation"])
    p = lambda text, style="BodyText": Paragraph(escape(str(text)), styles[style])  # noqa: E731
    story = [p(meta["organisation"], "Title"), p(answer["question"], "Heading2"),
             p(f"Dataset: {meta['dataset']}. Data as of {meta['asked_at']}. "
               f"Report created {datetime.now():%d %b %Y %H:%M}."),
             Spacer(1, 10), p(answer["explanation"])]
    for title, key in (("Insights", "insights"), ("Suggestions", "recommendations")):
        if answer["analysis"][key]:
            story += [p(title, "Heading3"), *[p(f"• {line}") for line in answer["analysis"][key]]]
    if answer["analysis"]["kpis"]:
        story += [Spacer(1, 8), Table([[k["label"], f"{k['value']:,}"] for k in answer["analysis"]["kpis"]],
                                      style=[("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey)])]
    series = _series(answer)
    if series:
        labels, values = series
        drawing = Drawing(480, 220)
        if answer["chart"]["type"] == "pie":
            pie = Pie()
            pie.x, pie.y, pie.width, pie.height = 165, 30, 150, 150
            pie.data, pie.labels = values, [label[:16] for label in labels]
            pie.slices.fontSize = 7
            for i in range(len(values)):
                pie.slices[i].fillColor = colors.HexColor(_PALETTE[i % len(_PALETTE)])
            drawing.add(pie)
        else:
            chart = HorizontalLineChart() if answer["chart"]["type"] == "line" else VerticalBarChart()
            chart.x, chart.y, chart.width, chart.height = 50, 55, 420, 150
            chart.data = [values]
            chart.categoryAxis.categoryNames = [label[:20] for label in labels]
            chart.categoryAxis.labels.angle = 35
            chart.categoryAxis.labels.boxAnchor = "ne"
            chart.categoryAxis.labels.fontSize = 7
            chart.valueAxis.valueMin = min(0, min(values))
            drawing.add(chart)
        story += [Spacer(1, 10), drawing]
    if answer["columns"]:
        cols = answer["columns"][:8]
        cell = styles["BodyText"].clone("cell", fontSize=7, leading=9)
        rows = [[Paragraph(escape(str(c)), cell) for c in cols]]
        rows += [[Paragraph(escape("" if r.get(c) is None else str(r.get(c))[:200]), cell) for c in cols]
                 for r in answer["rows"][:_PDF_ROWS]]
        story += [Spacer(1, 12), Table(rows, repeatRows=1, style=TableStyle(
            [("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke)]))]
        if len(answer["rows"]) > _PDF_ROWS or len(answer["columns"]) > 8:
            story.append(p("The table is shortened here; the CSV and Excel exports hold every returned row."))
    doc.build(story)
    return out.getvalue()
