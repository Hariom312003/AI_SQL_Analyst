"""Tests for backend.agents.dashboard_agent.build_dashboard_spec.

test_dashboard_includes_a_chart_when_categorical_and_numeric_columns_exist
is a direct regression test for a real bug found during live end-to-end
testing: `df[c].dtype == object` silently matched zero columns under
pandas>=2.1's StringDtype default, so no chart was ever generated even
though the fix in ingestion.py's schema inference didn't touch this file.
"""
from __future__ import annotations

import json

import pandas as pd

from backend.agents.dashboard_agent import build_dashboard_spec, sales_summary


def _sample_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "order_id": range(1, 11),
            "product": ["Laptop", "Mouse"] * 5,
            "total_price": [100.0, 20.0] * 5,
        }
    )


def test_dashboard_includes_row_count_card():
    spec = build_dashboard_spec("orders", _sample_df())
    assert {"label": "Row count", "value": 10} in spec["kpi_cards"]


def test_dashboard_excludes_identifier_columns_from_kpi_totals():
    spec = build_dashboard_spec("orders", _sample_df())
    labels = [c["label"] for c in spec["kpi_cards"]]
    assert "Total order_id" not in labels


def test_dashboard_includes_a_real_metric_kpi():
    spec = build_dashboard_spec("orders", _sample_df())
    labels = {c["label"]: c["value"] for c in spec["kpi_cards"]}
    assert labels["Total total_price"] == 600.0


def test_dashboard_includes_a_chart_when_categorical_and_numeric_columns_exist():
    spec = build_dashboard_spec("orders", _sample_df())
    assert len(spec["charts"]) == 1
    chart = spec["charts"][0]
    assert chart["type"] in ("bar", "line", "scatter")
    assert chart["data"]


def test_dashboard_handles_no_categorical_columns_gracefully():
    df = pd.DataFrame({"order_id": range(1, 6), "total_price": [1.0, 2.0, 3.0, 4.0, 5.0]})
    spec = build_dashboard_spec("orders", df)
    assert spec["charts"] == []


def _orders(n: int = 400) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "order_id": range(1, n + 1),
            "customer_name": [f"Customer {i % 25}" for i in range(n)],
            "total_price": [float(i) for i in range(1, n + 1)],
        }
    )


def test_headline_figures_use_every_row_not_just_the_first_twenty():
    summary = build_dashboard_spec("orders", _orders())["sales_summary"]

    assert summary["revenue"] == 80200.0  # 1 + 2 + ... + 400
    assert summary["orders"] == 400
    assert summary["customers"] == 25
    assert summary["aov"] == 200.5
    assert summary["profit"] is None  # no profit column, so no figure
    json.dumps(summary)  # plain Python numbers, so the API can send them


def test_profit_comes_from_a_profit_column():
    df = _orders(30).assign(profit=2.0)

    assert sales_summary(df)["profit"] == 60.0


def test_figures_with_no_matching_column_are_left_empty():
    summary = sales_summary(pd.DataFrame({"city": ["Pune", "Agra"], "sales": ["n/a", "n/a"]}))

    assert summary == {"revenue": None, "profit": None, "customers": None, "orders": 2, "aov": None}
