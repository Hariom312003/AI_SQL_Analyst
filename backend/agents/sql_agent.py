"""SQL Agent -- generates a single PostgreSQL SELECT statement from the
resolved question and retrieved schema context."""
from __future__ import annotations

from backend.agents.instrumentation import instrumented
from backend.agents.state import AgentState
from backend.llm.base import CannotAnswer, LLMProvider


@instrumented("sql_agent")
def run(state: AgentState, llm: LLMProvider) -> AgentState:
    question = state["resolved_question"]
    asked = state.get("question") or question
    if asked.strip() != question.strip():
        # The rewrite can drop part of a request (a DELETE, say), so show both.
        question = f"{question}\nThe user's own words: {asked}"
    state["repair_attempts"] = 0
    try:
        state["sql"] = llm.generate_sql(question, state["schema_context"])
    except CannotAnswer as refusal:
        state["sql"] = ""
        state["is_valid"] = False
        state["explanation"] = str(refusal)
    return state
