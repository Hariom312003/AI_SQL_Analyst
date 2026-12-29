from decimal import Decimal

import pytest

from backend.agents.execution_agent import execute_sql
from backend.agents.visualization_agent import choose_chart
from backend.charts.plotly_chart import build_figure
from backend.database.postgres import sync_engine


@pytest.mark.parametrize("dimension", ["month", "customer_name"])
def test_a_single_row_is_not_charted(dimension):
    spec = choose_chart([dimension, "revenue"], [{dimension: "2025-07-01", "revenue": 24871.76}])

    assert spec["type"] == "table"
    assert build_figure(spec) is None


@pytest.mark.parametrize("dimension, chart", [("month", "line"), ("customer_name", "bar")])
def test_two_or_more_rows_are_still_charted(dimension, chart):
    rows = [{dimension: "2025-06-01", "revenue": 10.0}, {dimension: "2025-07-01", "revenue": 20.0}]

    spec = choose_chart([dimension, "revenue"], rows)

    assert spec["type"] == chart
    assert build_figure(spec) is not None


@pytest.mark.parametrize("total", ["SUM", "AVG"])
def test_totals_of_whole_numbers_are_charted(total):
    # PostgreSQL returns both as Decimal, which used to leave the answer without a chart.
    columns, rows = execute_sql(
        f"SELECT product, {total}(quantity) AS units "
        "FROM (VALUES ('Notebook', 147::bigint), ('Webcam', 143::bigint)) AS o(product, quantity) "
        "GROUP BY product ORDER BY units DESC",
        sync_engine,
    )
    assert isinstance(rows[0]["units"], Decimal)

    spec = choose_chart(columns, rows)

    assert spec["type"] == "bar"
    assert [row["units"] for row in spec["data"]] == [147.0, 143.0]
    assert all(type(row["units"]) is float for row in spec["data"])
    assert build_figure(spec) is not None
