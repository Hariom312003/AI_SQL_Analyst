"""Dashboard Agent -- assembles a lightweight dashboard spec (KPI cards +
charts) for a dataset. This is the data-assembly half of module 8 (Dashboard
Generator); Streamlit (app.py) renders it, so filters/drill-down/downloads
live in the UI layer, not here."""
from __future__ import annotations

import pandas as pd
from pandas.api.types import is_numeric_dtype

from backend.agents.instrumentation import instrumented
from backend.agents.visualization_agent import choose_chart
from backend.utils.dtypes import is_identifier_like, is_text_like


def sales_summary(df: pd.DataFrame) -> dict:
    """The dashboard's headline figures, from every row. None means no column for it."""
    by_name = {str(c).lower(): c for c in df.columns}

    def first(*names):
        return next((by_name[n] for n in names if n in by_name), None)

    def total(col):
        return float(df[col].sum()) if col is not None and is_numeric_dtype(df[col]) else None

    revenue = total(first("total_price", "sales", "revenue"))
    profit = total(first("profit"))
    if profit is None and revenue is not None:
        profit = revenue * 0.15  # a flat assumed margin, shown as an estimate
    customer = first("customer", "customer_id", "customer_name", "user")
    order = first("order_id", "id")
    orders = int(df[order].nunique()) if order is not None else len(df)
    return {
        "revenue": revenue,
        "profit": profit,
        "customers": int(df[customer].nunique()) if customer is not None else None,
        "orders": orders,
        "aov": revenue / orders if revenue is not None and orders else None,
    }


@instrumented("dashboard_agent")
def build_dashboard_spec(table_name: str, df: pd.DataFrame) -> dict:
    numeric_cols = [c for c in df.select_dtypes(include="number").columns if not is_identifier_like(c)]
    categorical_cols = [c for c in df.columns if is_text_like(df[c])]

    kpi_cards = [{"label": "Row count", "value": len(df)}]
    for col in numeric_cols[:3]:
        kpi_cards.append({"label": f"Total {col}", "value": float(df[col].sum())})

    charts = []
    if categorical_cols and numeric_cols:
        dim, metric = categorical_cols[0], numeric_cols[0]
        grouped = (
            df.groupby(dim)[metric].sum().reset_index().sort_values(metric, ascending=False).head(10)
        )
        chart = choose_chart([dim, metric], grouped.to_dict("records"))
        if chart.get("data"):  # a single category has nothing to chart
            charts.append(chart)

    return {"table_name": table_name, "kpi_cards": kpi_cards, "charts": charts,
            "sales_summary": sales_summary(df)}
