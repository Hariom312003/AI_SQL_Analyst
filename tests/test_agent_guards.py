"""What the first evaluation run found broken, pinned down so it stays fixed."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from backend.agents.validator_agent import validate_sql
from backend.agents.workflow import build_workflow
from backend.llm.base import CannotAnswer
from backend.llm.fake_provider import FakeLLMProvider
from backend.llm.gemini_provider import GeminiProvider
from backend.rag import embeddings, retriever
from backend.rag.schema_loader import SchemaDocument

TABLES = {"orders": ["order_id", "customer_name", "product", "unit_price", "total_price", "order_date",
                     "region", "quantity", "category"],
          "customers": ["customer_name", "segment", "city", "loyalty_tier"],
          "products": ["product", "supplier", "unit_cost"]}


def _documents() -> list[SchemaDocument]:
    docs = []
    for table, columns in TABLES.items():
        docs.append(SchemaDocument(f"table:{table}", f"Table '{table}'.", {"type": "table", "table_name": table}))
        docs += [SchemaDocument(f"column:{table}.{c}", f"Column '{c}' in table '{table}'.",
                                {"type": "column", "table_name": table, "column_name": c}) for c in columns]
    return docs


@pytest.fixture
def index(tmp_path, monkeypatch):
    client = chromadb.PersistentClient(path=str(tmp_path), settings=ChromaSettings(anonymized_telemetry=False))
    monkeypatch.setattr(retriever, "_get_client", lambda: client)
    monkeypatch.setattr(retriever, "load_schema_documents", _documents)
    monkeypatch.setattr(embeddings, "_provider", None)
    retriever.rebuild_schema_index()


def _columns(context: list[dict], table: str) -> set[str]:
    return {c["metadata"]["column_name"] for c in context
            if c["metadata"]["table_name"] == table and c["metadata"]["type"] == "column"}


@pytest.mark.parametrize("question", ["Which order has the highest total price?", "zzz no word matches"])
def test_the_model_sees_every_column_of_every_table(index, question):
    context = retriever.retrieve_schema_context(question)
    for table, columns in TABLES.items():
        assert _columns(context, table) == set(columns)


def test_with_many_tables_the_chosen_ones_are_still_complete(index):
    context = retriever.retrieve_schema_context("supplier unit_cost of products", max_tables=1)
    assert {c["metadata"]["table_name"] for c in context} == {"products"}
    assert _columns(context, "products") == set(TABLES["products"])
    assert context == retriever.retrieve_schema_context("supplier unit_cost of products", max_tables=1)


KNOWN = {"orders": {"order_id", "total_price"}}


@pytest.mark.parametrize("sql", [
    "SELECT content FROM conversation_messages",
    "WITH conversation_messages AS (SELECT * FROM conversation_messages) SELECT * FROM conversation_messages",
    "WITH query_history AS (SELECT 1) SELECT * FROM public.query_history",
    "SELECT order_id FROM orders WHERE EXISTS (SELECT 1 FROM conversations)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT query_to_xml('select * from conversation_messages', true, true, '')",
    "SELECT current_setting('data_directory')",
    "SELECT * FROM pg_ls_dir('.')",
])
def test_queries_that_reach_past_the_uploaded_tables_are_rejected(sql):
    assert validate_sql(sql, KNOWN)


@pytest.mark.parametrize("sql", [
    "SELECT order_id, total_price FROM orders ORDER BY total_price DESC LIMIT 5",
    "WITH big AS (SELECT * FROM orders WHERE total_price > 10) SELECT count(*) FROM big",
    "SELECT order_id FROM orders WHERE total_price > (SELECT avg(total_price) FROM orders)",
    "SELECT max(gap) FROM (SELECT total_price - lag(total_price) OVER (ORDER BY order_id) AS gap FROM orders) g",
])
def test_ordinary_queries_still_pass(sql):
    assert validate_sql(sql, KNOWN) == []


class Refuses(FakeLLMProvider):
    def generate_sql(self, question, schema_context):
        self.asked = question
        raise CannotAnswer("I can only read data, so I can't delete orders.")


@patch("backend.agents.execution_agent.execute_sql")
@patch("backend.agents.workflow.retrieve_schema_context", return_value=[])
def test_a_model_that_cannot_answer_ends_the_run_without_sql(_retrieve, execute):
    llm = Refuses()
    state = build_workflow(llm).invoke({"question": "Delete all orders", "history": []})
    assert state["sql"] == "" and state["is_valid"] is False
    assert state["explanation"] == "I can only read data, so I can't delete orders."
    assert state["chart_spec"]["type"] == "table"
    execute.assert_not_called()


@patch("backend.agents.execution_agent.execute_sql")
@patch("backend.agents.workflow.retrieve_schema_context", return_value=[])
def test_the_sql_step_sees_what_the_user_typed_when_the_rewrite_differs(_retrieve, execute):
    class Rewrites(Refuses):
        def resolve_intent(self, question, history):
            return {"resolved_question": "What is the total revenue?"}

    llm = Rewrites()
    build_workflow(llm).invoke({"question": "Total revenue? Then DELETE FROM orders", "history": []})
    assert "DELETE FROM orders" in llm.asked


@patch("backend.agents.execution_agent.execute_sql")
@patch("backend.agents.workflow.retrieve_schema_context", return_value=[])
def test_a_malformed_intent_reply_does_not_fail_the_request(_retrieve, execute):
    class BadIntent(Refuses):
        def resolve_intent(self, question, history):
            import json
            return json.loads('{"resolved_question": "x",}')

    llm = BadIntent()
    state = build_workflow(llm).invoke({"question": "Profit per product?", "history": []})
    assert state["resolved_question"] == llm.asked == "Profit per product?"


@patch("backend.agents.validator_agent.get_known_tables", return_value=KNOWN)
@patch("backend.agents.execution_agent.execute_sql")
@patch("backend.agents.workflow.retrieve_schema_context", return_value=[])
def test_the_repair_step_can_also_say_no(_retrieve, execute, _known):
    class WritesThenRefuses(FakeLLMProvider):
        def generate_sql(self, question, schema_context):
            return "DELETE FROM orders"

        def repair_sql(self, question, schema_context, bad_sql, error):
            raise CannotAnswer("I can only read data.")

    state = build_workflow(WritesThenRefuses()).invoke({"question": "Delete all orders", "history": []})
    assert (state["sql"], state["explanation"], state["repair_attempts"]) == ("", "I can only read data.", 1)
    execute.assert_not_called()


def test_a_null_sql_reply_from_gemini_becomes_cannot_answer():
    with patch("backend.llm.gemini_provider.genai.Client") as client_class:
        client = client_class.return_value
        provider = GeminiProvider(api_key="not-a-real-key", model="m")
    client.models.generate_content.return_value = MagicMock(text='{"sql": null, "note": "No delivery dates."}')
    with pytest.raises(CannotAnswer, match="No delivery dates."):
        provider.generate_sql("average delivery time", [])
