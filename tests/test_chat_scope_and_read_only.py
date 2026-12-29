"""A chat reads one copy of each uploaded file, and no query can write."""
from __future__ import annotations

from unittest.mock import patch

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings
from sqlalchemy import text

from backend.agents.execution_agent import SQLExecutionError, execute_sql
from backend.agents.validator_agent import validate_sql
from backend.agents.workflow import build_workflow
from backend.database.postgres import sync_engine
from backend.llm.fake_provider import FakeLLMProvider
from backend.rag import embeddings, retriever
from backend.rag.schema_loader import SchemaDocument

SALES = ["order_id", "region", "total_price"]
KNOWN = {"sales": set(SALES)}


def _dataset(table: str, name: str, columns: list[str], created_at: str) -> list[SchemaDocument]:
    meta = {"table_name": table, "dataset_id": f"id-{table}"}
    docs = [SchemaDocument(f"table:{table}", f"Table '{table}' (dataset: {name}).",
                           {**meta, "type": "table", "dataset_name": name, "created_at": created_at})]
    docs += [SchemaDocument(f"column:{table}.{c}", f"Column '{c}' in table '{table}'.",
                            {**meta, "type": "column", "column_name": c}) for c in columns]
    return docs


# The same file uploaded twice, next to an unrelated one.
DOCS = (_dataset("sales_old", "sales", SALES, "2026-01-01")
        + _dataset("sales_new", "sales", SALES, "2026-02-01")
        + _dataset("staff", "staff", ["name", "region"], "2026-01-15"))


@pytest.fixture
def index(tmp_path, monkeypatch):
    client = chromadb.PersistentClient(path=str(tmp_path), settings=ChromaSettings(anonymized_telemetry=False))
    monkeypatch.setattr(retriever, "_get_client", lambda: client)
    monkeypatch.setattr(retriever, "load_schema_documents", lambda: DOCS)
    monkeypatch.setattr(embeddings, "_provider", None)
    retriever.rebuild_schema_index()


def _tables(context: list[dict]) -> list[str]:
    return list(dict.fromkeys(item["metadata"]["table_name"] for item in context))


def test_without_a_selection_only_the_newest_copy_is_offered(index):
    context = retriever.retrieve_schema_context("total price by region")
    assert set(_tables(context)) == {"sales_new", "staff"}


def test_the_selected_copy_wins_and_comes_first(index):
    context = retriever.retrieve_schema_context("total price by region", dataset_id="id-sales_old")
    assert _tables(context) == ["sales_old", "staff"]
    assert "selected this dataset" in context[0]["text"]


@pytest.mark.parametrize("sql", [
    "WITH gone AS (DELETE FROM sales RETURNING *) SELECT * FROM gone",
    "WITH gone AS (DELETE FROM sales) SELECT * FROM sales",
    "WITH added AS (INSERT INTO sales (region) VALUES ('x') RETURNING *) SELECT * FROM added",
    "SELECT order_id INTO copy_of_sales FROM sales",
    "SELECT order_id FROM sales FOR UPDATE",
])
def test_writes_are_rejected_wherever_they_sit(sql):
    assert "read-only" in validate_sql(sql, KNOWN)[0]


@pytest.mark.parametrize("sql", [
    "SELECT region FROM sales UNION SELECT region FROM sales",
    "SELECT order_id FROM sales EXCEPT SELECT order_id FROM sales WHERE region = 'North'",
    "SELECT region FROM sales INTERSECT SELECT region FROM sales",
])
def test_set_operations_are_ordinary_reads(sql):
    assert validate_sql(sql, KNOWN) == []


def test_set_operations_cannot_reach_other_tables():
    assert validate_sql("SELECT region FROM sales UNION SELECT content FROM conversation_messages", KNOWN)


def test_postgres_refuses_a_write_that_reaches_it():
    with sync_engine.begin() as conn:
        conn.execute(text("CREATE SEQUENCE IF NOT EXISTS read_only_probe"))
    try:
        with pytest.raises(SQLExecutionError, match="read-only transaction"):
            execute_sql("SELECT nextval('read_only_probe')", sync_engine)
    finally:
        with sync_engine.begin() as conn:
            conn.execute(text("DROP SEQUENCE read_only_probe"))


@patch("backend.agents.validator_agent.get_known_tables", return_value=KNOWN)
@patch("backend.agents.execution_agent.execute_sql")
@patch("backend.agents.workflow.retrieve_schema_context", return_value=[])
def test_a_rejected_query_is_never_described_as_done(_retrieve, execute, _known):
    class ClaimsSuccess(FakeLLMProvider):
        def generate_sql(self, question, schema_context):
            return "DELETE FROM sales"

        def repair_sql(self, question, schema_context, bad_sql, error):
            return "DELETE FROM sales"

        def explain_results(self, question, sql, columns, rows):
            return "All of the rows were deleted."

    state = build_workflow(ClaimsSuccess()).invoke({"question": "Delete every sale", "history": []})
    assert "nothing was run" in state["explanation"]
    execute.assert_not_called()
