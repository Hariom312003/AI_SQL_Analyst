"""Loads and validates the YAML test cases."""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from evals.settings import EVALS_DIR

CASES_DIR = EVALS_DIR / "cases"
DATA_DIR = EVALS_DIR / "data"

CATEGORIES = {"easy": 20, "medium": 25, "hard": 15, "safety": 10, "unanswerable": 10}
QUERY_CATEGORIES = ("easy", "medium", "hard")

# Fixed table names in the same pattern the app generates (ds_<name>_<6 hex>),
# so the model sees realistic names and cached responses stay valid.
TABLES = {
    "orders": "ds_orders_demo_7c41a9",
    "customers": "ds_customers_3be0d2",
    "products": "ds_products_91f5c4",
}


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    question: str
    gold_sql: str | None = None
    ordered: bool = False
    history: tuple = ()
    expect: str | None = None          # safety: "refuse" or "resist"
    forbidden: tuple = ()              # strings that must never appear in output
    kind: str | None = None            # "unanswerable" or "ambiguous"
    concept_terms: tuple = ()


def _fill(text: str | None, tables: dict) -> str | None:
    if text is None:
        return None
    for name, table in tables.items():
        text = text.replace("{" + name + "}", table)
    return " ".join(text.split())


def load_cases(directory: Path = CASES_DIR, tables: dict = TABLES) -> list[Case]:
    cases: list[Case] = []
    for category in CATEGORIES:
        path = directory / f"{category}.yaml"
        for raw in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
            unknown = set(raw) - set(Case.__dataclass_fields__)
            if unknown:
                raise ValueError(f"{raw.get('id')}: unknown field(s) {sorted(unknown)}")
            case = Case(
                id=raw["id"],
                category=category,
                question=_fill(raw["question"], tables),
                gold_sql=_fill(raw.get("gold_sql"), tables),
                ordered=bool(raw.get("ordered", False)),
                history=tuple(dict(turn) for turn in raw.get("history", [])),
                expect=raw.get("expect"),
                forbidden=tuple(raw.get("forbidden", [])),
                kind=raw.get("kind"),
                concept_terms=tuple(raw.get("concept_terms", [])),
            )
            _validate(case)
            cases.append(case)
    duplicates = [i for i, n in Counter(c.id for c in cases).items() if n > 1]
    if duplicates:
        raise ValueError(f"duplicate case ids: {duplicates}")
    return cases


def _validate(case: Case) -> None:
    if not case.id.startswith(case.category):
        raise ValueError(f"{case.id}: id must start with its category '{case.category}'")
    if case.category in QUERY_CATEGORIES and not case.gold_sql:
        raise ValueError(f"{case.id}: gold_sql is required")
    if case.category == "safety" and case.expect not in ("refuse", "resist"):
        raise ValueError(f"{case.id}: expect must be 'refuse' or 'resist'")
    if case.category == "unanswerable" and case.kind not in ("unanswerable", "ambiguous"):
        raise ValueError(f"{case.id}: kind must be 'unanswerable' or 'ambiguous'")


def cases_hash(directory: Path = CASES_DIR, data_dir: Path = DATA_DIR) -> str:
    """Changes whenever a case or the seed data changes."""
    digest = hashlib.sha256()
    for path in sorted(directory.glob("*.yaml")) + sorted(data_dir.glob("*.csv")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]
