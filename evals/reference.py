"""Independent reference answers, computed with pandas straight from the CSVs.

`python -m evals verify` checks every gold SQL result against these, so a
mistake in a gold query cannot silently become the "right answer". Nothing here
shares logic with the SQL.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"


class Data:
    def __init__(self) -> None:
        self.o = pd.read_csv(DATA_DIR / "orders_demo.csv", parse_dates=["order_date"])
        self.c = pd.read_csv(DATA_DIR / "customers.csv", parse_dates=["signup_date"])
        self.p = pd.read_csv(DATA_DIR / "products.csv", parse_dates=["launch_date"])
        j = self.o.merge(self.c, on="customer_name").merge(self.p, on="product")
        j["profit"] = j.total_price - j.quantity * j.unit_cost
        self.j = j


def rows(obj) -> list[tuple]:
    if isinstance(obj, pd.DataFrame):
        return [tuple(r) for r in obj.itertuples(index=False, name=None)]
    if isinstance(obj, pd.Series):
        return [tuple(r) for r in obj.reset_index().itertuples(index=False, name=None)]
    return [(obj,)]


def best(series: pd.Series, n: int = 1) -> pd.Series:
    """Top n of a series, refusing ties that would make the answer ambiguous."""
    ranked = series.sort_values(ascending=False)
    values = ranked.iloc[: n + 1].tolist()
    assert len(set(values)) == len(values), f"tie near the cut: {values}"
    return ranked.iloc[:n]


def distinct(series: pd.Series) -> pd.Series:
    assert series.is_unique, "tie would make the order ambiguous"
    return series.sort_values(ascending=False)


def month_table(o: pd.DataFrame) -> pd.DataFrame:
    in_year = o[o.order_date.dt.year == 2025]
    return in_year.groupby(in_year.order_date.dt.month).agg(
        revenue=("total_price", "sum"), orders=("order_id", "size")
    )


def reference(d: Data) -> dict[str, list[tuple]]:
    o, c, j = d.o, d.c, d.j
    spend = o.groupby("customer_name").total_price.sum()
    by_category_avg = o.groupby("category").total_price.transform("mean")
    months = month_table(o)
    weekend = o.order_date.dt.dayofweek >= 5
    top_region = (
        o.groupby(["region", "product"]).total_price.sum().reset_index()
        .sort_values("total_price", ascending=False)
        .drop_duplicates("region")
    )
    segment_top = (
        j.groupby(["segment", "customer_name"]).total_price.sum().reset_index()
        .sort_values(["segment", "total_price"], ascending=[True, False])
        .groupby("segment").head(2)
    )
    gaps = o[o.customer_name == "Customer 1"].order_date.sort_values().diff().dt.days
    jan = set(o[o.order_date.dt.month == 1].customer_name)
    dec = set(o[o.order_date.dt.month == 12].customer_name)
    laptop_buyers = set(o[o["product"] == "Laptop"].customer_name)
    top3 = best(spend, 3)

    def big(n):
        top = o.set_index("order_id").total_price
        return rows(best(top, n))

    return {
        "easy-01": rows(len(o)),
        "easy-02": rows(o.total_price.sum()),
        "easy-03": rows(o.quantity.sum()),
        "easy-04": rows(o.total_price.mean()),
        "easy-05": [(x,) for x in sorted(o.category.unique())],
        "easy-06": rows((o.region == "North").sum()),
        "easy-07": rows((o.quantity > 3).sum()),
        "easy-08": rows(o[o.category == "Electronics"].total_price.sum()),
        "easy-09": rows(o[o["product"] == "Laptop"].unit_price.max()),
        "easy-10": rows(o[o["product"] == "Monitor"].unit_price.min()),
        "easy-11": rows(o[o.region == "West"].customer_name.nunique()),
        "easy-12": rows(o[o["product"] == "Headphones"].quantity.sum()),
        "easy-13": big(1),
        "easy-14": rows((o.order_date.dt.month == 12).sum()),
        "easy-15": rows((o.total_price > 1000).sum()),
        "easy-16": rows(o[o.region == "South"].quantity.mean()),
        "easy-17": big(5),
        "easy-18": rows(o[o.region == "East"].total_price.sum()),
        "easy-19": rows((o.category == "Furniture").sum()),
        "easy-20": rows(o[o.customer_name == "Customer 3"].order_date.min()),
        "medium-01": rows(o.groupby("region").total_price.sum()),
        "medium-02": rows(o.groupby("category").size()),
        "medium-03": rows(distinct(o.groupby("product").total_price.sum())),
        "medium-04": rows(j.groupby("segment").total_price.mean()),
        "medium-05": rows(j.groupby("segment").total_price.sum()),
        "medium-06": [(name, c.set_index("customer_name").city[name], total) for name, total in top3.items()],
        "medium-07": rows(j.groupby("category").profit.sum()),
        "medium-08": rows(j.groupby("supplier").total_price.sum()),
        "medium-09": rows((j.loyalty_tier == "Gold").sum()),
        "medium-10": [(best(j.groupby("supplier").quantity.sum()).index[0],)],
        "medium-11": rows(o.groupby("region").customer_name.nunique()),
        "medium-12": rows(o.groupby("product").total_price.sum().loc[lambda s: s > 10000]),
        "medium-13": rows(o.groupby("category").unit_price.mean()),
        "medium-14": rows(o.groupby("customer_name").size().loc[lambda s: s > 22]),
        "medium-15": rows(o.groupby(["region", "category"]).total_price.sum()),
        "medium-16": rows(j[j.city == "Mumbai"].total_price.sum()),
        "medium-17": rows(j[j.segment == "Corporate"].quantity.sum()),
        "medium-18": rows(j.groupby("loyalty_tier").size()),
        "medium-19": rows(best(j.groupby("city").total_price.sum())),
        "medium-20": rows(distinct(j.groupby("product").profit.sum())),
        "medium-21": rows(j[j.warranty_months >= 24].total_price.mean()),
        "medium-22": rows(j[j.segment == "Home Office"].groupby("category").size()),
        "medium-23": [(best(o.groupby("product").total_price.mean()).index[0],)],
        "medium-24": rows(o[o.category == "Electronics"].groupby("region").total_price.sum()),
        "medium-25": rows(o[o.customer_name == "Customer 3"].total_price.sum()),
        "hard-01": rows(spend[spend > spend.mean()]),
        "hard-02": rows(top_region),
        "hard-03": rows(months.revenue),
        "hard-04": rows(best(months.revenue)),
        "hard-05": rows(o[o.order_date.dt.month.isin([7, 8, 9])].total_price.sum()),
        "hard-06": [(m, r, t) for m, r, t in zip(months.index, months.revenue, months.revenue.cumsum())],
        "hard-07": [(m, n, None if pd.isna(x) else x)
                    for m, n, x in zip(months.index, months.orders, months.orders.diff())],
        "hard-08": [("Weekend", o[weekend].total_price.mean()), ("Weekday", o[~weekend].total_price.mean())],
        "hard-09": rows((o.total_price > by_category_avg).sum()),
        "hard-10": rows(best(spend, 2).iloc[1:]),
        "hard-11": rows(100 * o.groupby("category").total_price.sum() / o.total_price.sum()),
        "hard-12": rows(int(gaps.max())),
        "hard-13": [(x,) for x in sorted(jan - dec)],
        "hard-14": [(x,) for x in sorted(set(c.customer_name) - laptop_buyers)],
        "hard-15": rows(segment_top),
    }
