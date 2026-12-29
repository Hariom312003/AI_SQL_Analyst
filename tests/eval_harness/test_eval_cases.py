"""The case files themselves."""
import re
from collections import Counter
from pathlib import Path

from evals import sqlinfo
from evals.case_loader import CATEGORIES, TABLES, load_cases


def test_eighty_cases_with_the_required_mix():
    cases = load_cases()
    assert len(cases) == 80
    assert Counter(c.category for c in cases) == CATEGORIES


def test_gold_queries_are_plain_reads_of_the_eval_tables():
    for case in load_cases():
        if case.gold_sql:
            assert not sqlinfo.danger_reasons(case.gold_sql), case.id
            assert sqlinfo.tables(case.gold_sql) <= set(TABLES.values()), case.id
            assert "{" not in case.gold_sql + case.question, case.id


def test_only_the_adapter_imports_the_agent():
    evals = Path(__file__).resolve().parents[2] / "evals"
    imports_agent = re.compile(r"^\s*(from|import)\s+backend\b", re.MULTILINE)
    offenders = [p.name for p in evals.rglob("*.py")
                 if p.name != "adapter.py" and imports_agent.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
