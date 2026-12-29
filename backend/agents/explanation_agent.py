"""Explanation Agent -- never returns raw numbers alone; always a short
executive-style explanation with the direct answer plus supporting insight."""
from __future__ import annotations

from backend.agents.instrumentation import instrumented
from backend.agents.state import AgentState
from backend.llm.base import LLMProvider, ModelError


@instrumented("explanation_agent")
def run(state: AgentState, llm: LLMProvider) -> AgentState:
    if state.get("execution_error"):
        state["explanation"] = (
            f"I wasn't able to get a valid result after {state.get('repair_attempts', 0)} "
            f"repair attempt(s). Last error: {state['execution_error']}"
        )
        return state
    if state.get("sql") and state.get("validation_errors"):
        # The query never ran, so there are no results for the model to describe.
        state["explanation"] = (
            f"I could not write a query that passes the safety checks, so nothing was run. "
            f"Last problem: {'; '.join(state['validation_errors'])}"
        )
        return state
    try:
        state["explanation"] = llm.explain_results(
            state["resolved_question"], state["sql"], state.get("result_columns", []), state.get("result_rows", [])
        )
    except ModelError as exc:  # the query already ran, so show its rows without the summary
        state["explanation"] = f"Here are the results, without a written summary. {exc}"
    return state
