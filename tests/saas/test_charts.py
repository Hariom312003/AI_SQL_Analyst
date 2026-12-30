from backend.saas import charts

REGIONS = [{"region": r, "revenue": v} for r, v in [("East", 40.0), ("North", 30.0), ("West", 30.0)]]
GRID = [{"region": r, "category": c, "revenue": 10} for r in ("East", "West") for c in ("Home", "Office")]


def kind(question, columns, rows, **kw):
    return charts.choose(question, columns, rows, **kw)["type"]


def test_pie_only_when_a_share_is_asked_for():
    assert kind("What share of revenue is each region?", ["region", "revenue"], REGIONS) == "pie"
    assert kind("Revenue by region", ["region", "revenue"], REGIONS) == "bar"
    negative = REGIONS + [{"region": "South", "revenue": -5.0}]
    assert kind("Revenue share by region", ["region", "revenue"], negative) == "bar"
    many = [{"region": str(i), "revenue": 1} for i in range(12)]
    assert kind("Revenue share by region", ["region", "revenue"], many) == "bar"


def test_histogram_counts_every_value():
    rows = [{"total_price": float(v)} for v in range(1, 101)]
    chart = charts.choose("Show the distribution of order values", ["total_price"], rows)
    assert chart["type"] == "histogram"
    assert sum(b["count"] for b in chart["data"]) == 100
    same = charts.choose("histogram of price", ["price"], [{"price": 5}] * 10)
    assert [b["count"] for b in same["data"]] == [10]


def test_heatmap_needs_two_labels_and_one_value_per_cell():
    columns = ["region", "category", "revenue"]
    assert kind("Revenue by region and category", columns, GRID) == "heatmap"
    assert kind("Revenue by region and category", columns, GRID + GRID[:1]) != "heatmap"
    assert kind("Revenue by region and category", columns, GRID, truncated=True) != "heatmap"


def test_reports_draw_every_chart_type():
    import io

    from openpyxl import load_workbook

    from backend.saas import reports

    histogram = charts.choose("histogram of price", ["price"], [{"price": float(v)} for v in range(20)])
    heatmap = charts.choose("by region and category", ["region", "category", "revenue"], GRID)
    pie = charts.choose("share by region", ["region", "revenue"], REGIONS)
    for chart, columns, rows, sheet in [(histogram, ["price"], [{"price": 1.0}], "Chart"),
                                        (heatmap, ["region", "category", "revenue"], GRID, "Heatmap"),
                                        (pie, ["region", "revenue"], REGIONS, "Chart")]:
        answer = {"question": "q", "explanation": "e", "columns": columns, "rows": rows, "chart": chart,
                  "analysis": {"kpis": [], "insights": [], "recommendations": []}}
        meta = {"organisation": "o", "dataset": "d", "asked_at": "today"}
        assert sheet in load_workbook(io.BytesIO(reports.to_xlsx(answer, meta))).sheetnames
        assert reports.to_pdf(answer, meta).startswith(b"%PDF")
