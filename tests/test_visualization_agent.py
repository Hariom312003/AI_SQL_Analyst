import pytest

from backend.agents.visualization_agent import choose_chart
from backend.charts.plotly_chart import build_figure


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
