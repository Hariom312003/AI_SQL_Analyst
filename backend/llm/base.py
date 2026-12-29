"""Common interface every LLM backend (Anthropic, offline fallback, ...) must
implement. Each method corresponds to one reasoning step in the agent
pipeline, rather than a single raw completion call -- this keeps prompts
co-located with whichever provider must fulfil them, and makes every agent
trivially testable against FakeLLMProvider with no network access."""
from __future__ import annotations

from abc import ABC, abstractmethod


class CannotAnswer(Exception):
    """No query can honestly answer this. The message is meant for the user."""


class ModelError(Exception):
    """The model could not answer. The message is safe to show the user."""


class ModelTimeout(ModelError):
    """The model did not reply within the time limit."""


def sql_from_reply(reply: dict) -> str:
    if reply.get("sql"):
        return reply["sql"]
    raise CannotAnswer(reply.get("note") or "I can't answer that from the data available.")


class LLMProvider(ABC):
    @abstractmethod
    def resolve_intent(self, question: str, history: list[dict]) -> dict:
        """Returns {"resolved_question": str, "intent_type": str, "filters": list[str]}."""

    @abstractmethod
    def generate_sql(self, question: str, schema_context: list[dict]) -> str:
        """Returns a single SELECT SQL statement, or raises CannotAnswer."""

    @abstractmethod
    def repair_sql(self, question: str, schema_context: list[dict], bad_sql: str, error: str) -> str:
        """Returns a corrected SELECT SQL statement given the validation/execution error."""

    @abstractmethod
    def explain_results(self, question: str, sql: str, columns: list[str], rows: list[dict]) -> str:
        """Returns a natural-language explanation of the query results."""
