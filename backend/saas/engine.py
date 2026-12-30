"""The agent workflow for one organisation. Reuses the original agent nodes and
swaps in tenant-scoped schema retrieval, validation and execution."""
from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import cast

from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agents import explanation_agent, intent_agent, repair_agent, sql_agent
from backend.agents.state import AgentState
from backend.llm.base import LLMProvider, ModelError
from backend.saas import analysis, charts, tenancy
from backend.saas.config import get_settings
from backend.saas.db import Dataset, DatasetVersion
from backend.saas.validator import validate

MAX_TABLES = 5
_PROVIDER_TYPES = {"bigint": "BigInteger", "numeric": "Float", "boolean": "Boolean",
                   "date": "DateTime", "timestamp": "DateTime", "text": "Text"}


@lru_cache
def get_llm() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "fake":
        from backend.llm.fake_provider import FakeLLMProvider
        return FakeLLMProvider()
    if s.llm_provider in ("openai", "ollama"):
        from backend.llm.openai_provider import OpenAICompatibleProvider
        base = s.llm_base_url or ("http://localhost:11434/v1" if s.llm_provider == "ollama"
                                  else "https://api.openai.com/v1")
        return OpenAICompatibleProvider(base, s.llm_model, s.llm_api_key, s.llm_timeout_seconds)
    if not s.llm_api_key:  # never fall back to the fake provider silently
        raise ModelError(f"LLM_API_KEY is not set for provider '{s.llm_provider}'.")
    if s.llm_provider == "gemini":
        from backend.llm.gemini_provider import GeminiProvider
        return GeminiProvider(s.llm_api_key, s.llm_model or None)
    if s.llm_provider == "anthropic":
        from backend.llm.anthropic_provider import AnthropicProvider
        return AnthropicProvider(s.llm_api_key, s.llm_model or None)
    raise ModelError(f"Unknown LLM_PROVIDER '{s.llm_provider}'.")


class TimedLLM:
    """Wraps a provider to record how long model calls took."""

    def __init__(self, inner: LLMProvider):
        self._inner, self.ms = inner, 0.0

    def __getattr__(self, name):
        method = getattr(self._inner, name)

        def call(*args, **kwargs):
            start = time.perf_counter()
            try:
                return method(*args, **kwargs)
            finally:
                self.ms += (time.perf_counter() - start) * 1000
        return call


def ready_tables(db: Session, org_id: uuid.UUID) -> list[tuple[Dataset, DatasetVersion]]:
    return list(db.execute(
        select(Dataset, DatasetVersion)
        .join(DatasetVersion, (DatasetVersion.dataset_id == Dataset.id)
              & (DatasetVersion.version == Dataset.current_version))
        .where(Dataset.org_id == org_id, DatasetVersion.org_id == org_id, DatasetVersion.status == "ready")
        .order_by(Dataset.created_at)).tuples())


def schema_context(tables: list[tuple[Dataset, DatasetVersion]], dataset_id: uuid.UUID) -> tuple[list[dict], dict]:
    """The selected dataset first, then others that share a column (possible joins).

    Returns (documents for the model, {table: {column: type}} for the validator).
    """
    selected = next(((d, v) for d, v in tables if d.id == dataset_id), None)
    if selected is None:
        return [], {}
    names = {c["name"] for c in selected[1].columns or []}
    related = [(d, v) for d, v in tables if d.id != dataset_id and names & {c["name"] for c in v.columns or []}]
    documents, schema = [], {}
    for dataset, version in [selected, *related][:MAX_TABLES]:
        table = dataset.table_name
        schema[table] = {c["name"]: c["type"] for c in version.columns or []}
        meta = {"table_name": table, "dataset_id": str(dataset.id)}
        note = " The user has selected this dataset." if dataset.id == dataset_id else ""
        if dataset.id != dataset_id:
            note = f" Shares column(s) {', '.join(sorted(names & set(schema[table])))} with the selected table."
        documents.append({"metadata": {**meta, "type": "table"},
                          "text": f"Table '{table}' (dataset: {dataset.name}), {version.row_count} rows. "
                                  f"Today is {date.today().isoformat()}.{note}"})
        for c in version.columns or []:
            span = f" Range {c['min']} to {c['max']}." if c.get("min") is not None else ""
            documents.append({
                "metadata": {**meta, "type": "column", "column_name": c["name"],
                             "sql_type": _PROVIDER_TYPES[c["type"]], "sample_values": c["samples"]},
                "text": f"Column '{c['name']}' in table '{table}'. Type: {c['type']}. "
                        f"Header: {c['original']}. {c.get('description', '')}{span} "
                        f"Example values: {', '.join(c['samples'][:3])}."})
    return documents, schema


class State(AgentState, total=False):
    org_id: uuid.UUID
    schema: dict
    analysis: dict
    truncated: bool
    grounded: bool
    sql_ms: float


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() and abs(value) < 2**53 else float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _validation(state: State) -> State:
    errors = validate(state["sql"], state["schema"])
    state["is_valid"], state["validation_errors"] = not errors, errors
    return state


def _execution(state: State) -> State:
    start = time.perf_counter()
    try:
        columns, rows, truncated = tenancy.run_query(state["org_id"], state["sql"])
        state["result_columns"] = columns
        state["result_rows"] = [{c: _plain(v) for c, v in zip(columns, row)} for row in rows]
        state["row_count"], state["truncated"], state["execution_error"] = len(rows), truncated, None
    except tenancy.QueryError as exc:
        state["execution_error"] = str(exc)
    state["sql_ms"] = state.get("sql_ms", 0) + (time.perf_counter() - start) * 1000
    return state


def _analysis(state: State) -> State:
    state["analysis"] = analysis.analyze(state["resolved_question"], state.get("result_columns", []),
                                         state.get("result_rows", []), state.get("truncated", False))
    return state


def _response(state: State, llm: LLMProvider) -> State:
    state = explanation_agent.run(state, llm)
    state["grounded"] = True
    columns, rows = state.get("result_columns", []), state.get("result_rows", [])
    if state.get("sql") and not state.get("execution_error") and not state.get("validation_errors"):
        if analysis.ungrounded_numbers(state["explanation"], state["resolved_question"],
                                       columns, rows, state["analysis"]):
            state["grounded"] = False
            state["explanation"] = analysis.plain_summary(columns, rows, state["analysis"])
    return state


def _visualization(state: State) -> State:
    state["chart_spec"] = charts.choose(f"{state['question']} {state['resolved_question']}",
                                        state.get("result_columns", []), state.get("result_rows", []),
                                        state.get("truncated", False))
    return state


def build_graph(llm: LLMProvider):
    graph = StateGraph(State)
    graph.add_node("understanding", lambda s: intent_agent.run(s, llm))
    graph.add_node("sql_generation", lambda s: sql_agent.run(s, llm))
    graph.add_node("validation", _validation)
    graph.add_node("repair", lambda s: repair_agent.run(s, llm))
    graph.add_node("execution", _execution)
    graph.add_node("analysis_step", _analysis)
    graph.add_node("response", lambda s: _response(s, llm))
    graph.add_node("visualization", _visualization)

    limit = get_settings().sql_repair_max_attempts

    def has_sql(s: State) -> str:
        return "validation" if s["sql"] else "visualization"

    def after_validation(s: State) -> str:
        if s["is_valid"]:
            return "execution"
        return "response" if s.get("repair_attempts", 0) >= limit else "repair"

    def after_execution(s: State) -> str:
        if s.get("execution_error") and s.get("repair_attempts", 0) < limit:
            return "repair"
        return "analysis_step"

    graph.set_entry_point("understanding")
    graph.add_edge("understanding", "sql_generation")
    graph.add_conditional_edges("sql_generation", has_sql, ["validation", "visualization"])
    graph.add_conditional_edges("repair", has_sql, ["validation", "visualization"])
    graph.add_conditional_edges("validation", after_validation, ["execution", "response", "repair"])
    graph.add_conditional_edges("execution", after_execution, ["repair", "analysis_step"])
    graph.add_edge("analysis_step", "response")
    graph.add_edge("response", "visualization")
    graph.add_edge("visualization", END)
    return graph.compile()


class Busy(Exception):
    pass


_slots = threading.BoundedSemaphore(get_settings().max_concurrent_questions)


def answer(org_id: uuid.UUID, question: str, history: list[dict], documents: list[dict],
           schema: dict) -> Iterator[tuple[str, dict]]:
    """Yields ("step", {...}) as each agent finishes, then ("result", answer)."""
    if not _slots.acquire(timeout=10):
        raise Busy("The server is busy. Please try again shortly.")
    started = time.perf_counter()
    try:
        llm = TimedLLM(get_llm())
        state: dict = {"question": question, "history": history, "org_id": org_id,
                       "schema": schema, "schema_context": documents, "resolved_question": question}
        for update in build_graph(cast(LLMProvider, llm)).stream(state, stream_mode="updates"):
            for node, changed in update.items():
                state.update(changed or {})
                yield "step", {"step": node, "sql": state.get("sql")}
    finally:
        _slots.release()
    errors = state.get("validation_errors") or []
    failed = bool(state.get("execution_error") or (state.get("sql") and errors))
    yield "result", {
        "question": question,
        "resolved_question": state["resolved_question"],
        "sql": state.get("sql", ""),
        "columns": state.get("result_columns", []),
        "rows": state.get("result_rows", []),
        "row_count": state.get("row_count", 0),
        "truncated": state.get("truncated", False),
        "explanation": state.get("explanation", ""),
        "grounded": state.get("grounded", True),
        "analysis": state.get("analysis") or analysis.analyze(question, [], []),
        "chart": state.get("chart_spec") or {"type": "table"},
        "status": "failed" if failed else "ok" if state.get("sql") else "refused",
        "timings": {"total_ms": int((time.perf_counter() - started) * 1000),
                    "llm_ms": int(llm.ms), "sql_ms": int(state.get("sql_ms", 0))},
    }
