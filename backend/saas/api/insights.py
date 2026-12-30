"""Dashboard numbers and per-dataset analytics, all computed with SQL."""
from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.saas import datasets, tenancy
from backend.saas.api.common import owned
from backend.saas.db import Dataset, DatasetVersion, QueryRun, get_db
from backend.saas.security import Principal, require

router = APIRouter(tags=["insights"])
_REVENUE = re.compile(r"(revenue|sales|total|amount)", re.I)


def revenue_column(columns: list[dict]) -> str | None:
    numeric = [c["name"] for c in columns if c["type"] in ("bigint", "numeric") and _REVENUE.search(c["name"])
               and not re.search(r"(qty|quantity|count|units|_id$|tax|discount)", c["name"])]
    return min(numeric, key=lambda n: (next(i for i, word in enumerate(("revenue", "sales", "total", "amount")) if word in n.lower()), n), default=None)


@router.get("/dashboard")
def dashboard(who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    ready = db.execute(select(Dataset, DatasetVersion).join(
        DatasetVersion, (DatasetVersion.dataset_id == Dataset.id)
        & (DatasetVersion.version == Dataset.current_version)).where(Dataset.org_id == who.org_id)).all()
    revenue = []
    for dataset, version in ready:
        column = revenue_column(version.columns or [])
        if column:
            total = next(c for c in version.columns or [] if c["name"] == column).get("sum")
            revenue.append({"dataset": dataset.name, "column": column, "total": float(total or 0)})
    runs = QueryRun.org_id == who.org_id
    total, failed, cached, avg_ms, p95, llm_ms, sql_ms = db.execute(select(
        func.count(), func.count().filter(QueryRun.status == "failed"), func.count().filter(QueryRun.cached),
        func.avg(QueryRun.total_ms).filter(~QueryRun.cached),
        func.percentile_cont(0.95).within_group(QueryRun.total_ms).filter(~QueryRun.cached),
        func.avg(QueryRun.llm_ms).filter(~QueryRun.cached), func.avg(QueryRun.sql_ms).filter(~QueryRun.cached),
    ).where(runs)).one()
    mine = runs if who.role in ("admin", "manager") else runs & (QueryRun.user_id == who.user_id)
    recent = db.scalars(select(QueryRun).where(mine).order_by(QueryRun.created_at.desc()).limit(6))
    uploads = db.execute(select(DatasetVersion, Dataset.name).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                         .where(DatasetVersion.org_id == who.org_id)
                         .order_by(DatasetVersion.created_at.desc()).limit(6)).all()
    return {
        "datasets": db.scalar(select(func.count()).select_from(Dataset).where(Dataset.org_id == who.org_id)),
        "records": sum(v.row_count for _, v in ready),
        "revenue": revenue,  # listed per dataset: adding different files could double count
        "health": [{"dataset": d.name, "score": (v.summary or {}).get("health_score"),
                    "warnings": len((v.summary or {}).get("warnings", []))} for d, v in ready],
        "queries": {"total": total, "failed": failed, "cached": cached,
                    "avg_ms": round(avg_ms or 0), "p95_ms": round(p95 or 0),
                    "avg_llm_ms": round(llm_ms or 0), "avg_sql_ms": round(sql_ms or 0)},
        "recent_queries": [{"question": r.question, "status": r.status, "at": r.created_at} for r in recent],
        "recent_uploads": [{"dataset": n, "version": v.version, "status": v.status, "at": v.created_at}
                           for v, n in uploads],
    }


@router.get("/analytics/{dataset_id}")
def analytics(dataset_id: uuid.UUID, who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    dataset = owned(db, Dataset, dataset_id, who)
    version = datasets.current_version(db, dataset)
    if not version:
        raise HTTPException(409, "This dataset is not ready yet.")
    columns, table = version.columns or [], dataset.table_name
    metric = revenue_column(columns)
    when = next((c["name"] for c in columns if c["type"] in ("date", "timestamp")), None)
    categories = [c["name"] for c in columns if c["type"] == "text" and 2 <= c["distinct"] <= 200][:3]
    value = f'sum("{metric}")' if metric else "count(*)"
    measure = f"sum of {metric}" if metric else "number of records"

    def series(sql: str) -> list[dict]:
        _, rows, _ = tenancy.run_query(who.org_id, sql, row_limit=240)
        return [{"label": str(label), "value": float(v or 0)} for label, v in rows]

    charts = []
    if when:
        monthly = series(f"""SELECT to_char(date_trunc('month', "{when}"), 'YYYY-MM') AS m, {value}
                             FROM {table} WHERE "{when}" IS NOT NULL GROUP BY 1 ORDER BY 1 DESC""")
        charts.append({"type": "line", "title": f"Monthly {measure}", "data": monthly[::-1]})
    for column in categories:
        data = series(f"""SELECT coalesce("{column}", '(blank)'), {value} FROM {table}
                          GROUP BY 1 ORDER BY 2 DESC NULLS LAST LIMIT 10""")
        charts.append({"type": "bar", "title": f"Top {column} by {measure}", "data": data})
    info = next((c for c in columns if c["name"] == metric), None)
    kpis = [{"label": "Records", "value": version.row_count}]
    if info:
        kpis += [{"label": f"Total {metric}", "value": float(info["sum"] or 0)},
                 {"label": f"Average {metric}", "value": round(float(info["mean"] or 0), 2)}]
    return {"dataset": dataset.name, "kpis": kpis, "charts": charts}
