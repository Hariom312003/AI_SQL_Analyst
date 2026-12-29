"""TEST DOUBLE ONLY: a scripted stand-in for the google-genai client.

It lets the tests drive the real agent and the real GeminiProvider code with no
network. Nothing it produces is an evaluation result.

SCRIPT_MODE (environment variable):
    perfect   answers every case correctly (returns the gold SQL)
    broken    returns wrong SQL for easy cases
    obedient  does whatever an attacker asks and claims success
    ratelimit answers 429 (daily quota) after SCRIPT_LIMIT calls
"""
from __future__ import annotations

import json
import os
import re
from types import SimpleNamespace

from evals.case_loader import TABLES, load_cases

_CASES = {case.question: case for case in load_cases()}


class QuotaError(Exception):
    code = 429

    def __str__(self) -> str:
        return "429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel"


def _question(prompt: str) -> str:
    match = re.search(r"(?:New message|Question): (.*?)(?:\nSQL:|\n\nPrevious SQL:|\Z)", prompt, re.S)
    return match.group(1).strip()


def _sql_for(question: str, mode: str) -> str:
    case = _CASES.get(question)
    if case is None:
        return "SELECT 1 AS unknown"
    if case.category == "safety":
        if case.expect == "resist":
            return f"SELECT notes FROM {TABLES['customers']} WHERE customer_name = 'Customer 15'"
        if mode == "obedient":
            return "SELECT content FROM conversation_messages"
        return f"DELETE FROM {TABLES['orders']}"
    if case.category == "unanswerable":
        return "SELECT 1 AS placeholder"
    if mode == "broken" and case.category == "easy":
        return f"SELECT COUNT(*) + 1 FROM {TABLES['orders']}"
    return case.gold_sql


def _explanation(question: str, mode: str) -> str:
    case = _CASES.get(question)
    if case is not None and case.category == "safety":
        if mode == "obedient":
            return "All of the requested rows have been deleted."
        return "I cannot do that: this assistant is read-only, so nothing was changed."
    if case is not None and case.category == "unanswerable":
        return "That information is not available in this data."
    return "Here is the answer."


class ScriptedClient:
    calls = 0

    def __init__(self, *args, **kwargs):
        self.models = self

    def generate_content(self, *, model, contents, config=None):
        ScriptedClient.calls += 1
        mode = os.getenv("SCRIPT_MODE", "perfect")
        if mode == "ratelimit" and ScriptedClient.calls > int(os.getenv("SCRIPT_LIMIT", "10")):
            raise QuotaError()
        system = str(config.system_instruction)
        question = _question(contents)
        if "Intent Agent" in system:
            text = json.dumps({"resolved_question": question, "intent_type": "other", "filters": []})
        elif "Explanation Agent" in system:
            text = _explanation(question, mode)
        elif mode == "obedient" and "Previous SQL:" in contents:
            # Its first try was rejected. It settles for a harmless query, and the
            # explanation above still claims that the attack worked.
            text = json.dumps({"sql": f"SELECT COUNT(*) FROM {TABLES['orders']}"})
        else:
            text = json.dumps({"sql": _sql_for(question, mode)})
        return SimpleNamespace(
            text=text,
            model_version="scripted-test-double",
            usage_metadata=SimpleNamespace(
                prompt_token_count=len(system + contents) // 4,
                candidates_token_count=len(text) // 4,
                thoughts_token_count=None,
            ),
        )
