"""Real LLM backend using Google's Gemini API via the `google-genai` SDK --
the unified SDK Google currently recommends for new projects (the older
`google-generativeai` package is deprecated; see
https://ai.google.dev/gemini-api/docs/libraries).

Set LLM_PROVIDER=gemini and GEMINI_API_KEY in .env to use this. Get a free
API key -- no credit card, no GCP project needed -- from Google AI Studio:
https://aistudio.google.com/app/apikey

Default model is gemini-3.5-flash-lite: the one the eval scores in evals/ were
measured with, and quick enough for chat. Set GEMINI_MODEL in .env to use
another; nothing else in this file needs to change.
"""
from __future__ import annotations

import time

from google import genai
from google.genai import errors, types
from loguru import logger

from backend.config import get_settings
from backend.llm.base import LLMProvider, ModelError, ModelTimeout, sql_from_reply
from backend.llm.json_utils import extract_json
from backend.prompts.explanation_prompts import (
    EXPLANATION_SYSTEM_PROMPT,
    build_explanation_user_prompt,
)
from backend.prompts.intent_prompts import (
    INTENT_SYSTEM_PROMPT,
    build_intent_user_prompt,
)
from backend.prompts.sql_prompts import (
    SQL_GENERATION_SYSTEM_PROMPT,
    SQL_REPAIR_SYSTEM_PROMPT,
    build_sql_generation_user_prompt,
    build_sql_repair_user_prompt,
)

settings = get_settings()


_REASONS = {  # what to tell the user, by HTTP status from Google
    400: "rejected the request. Check the GEMINI_API_KEY and GEMINI_MODEL settings",
    401: "rejected the API key. Check the GEMINI_API_KEY setting",
    403: "rejected the API key. Check the GEMINI_API_KEY setting",
    404: "is not available. Check the GEMINI_MODEL setting",
    429: "has reached its usage limit. Try again later",
    500: "had an error on Google's side. Try again in a moment",
    503: "is overloaded right now. Try again in a moment",
}


def _timed_out(exc: Exception) -> bool:
    # Our own limit (the SDK may use httpx or httpx2, so match by name), or the
    # server giving up at the deadline we sent it (504).
    by_us = any(cls.__name__ == "TimeoutException" for cls in type(exc).__mro__)
    return by_us or (isinstance(exc, errors.APIError) and exc.code == 504)


class GeminiProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None):
        key = api_key or settings.gemini_api_key
        if not key:
            raise ValueError(
                "GEMINI_API_KEY is not set. Get a free key (no credit card required) "
                "from https://aistudio.google.com/app/apikey and set it in .env, "
                "or set LLM_PROVIDER=fake / LLM_PROVIDER=anthropic instead."
            )
        # The SDK waits forever by default.
        self._client = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=settings.llm_timeout_seconds * 1000)
        )
        self._model = model or settings.gemini_model

    def _complete(self, system: str, user: str) -> str:
        last_exc: Exception | None = None
        for attempt in range(settings.llm_max_retries + 1):
            started = time.perf_counter()
            try:
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=user,
                    config=types.GenerateContentConfig(system_instruction=system, temperature=0.1),
                )
                logger.info("{} replied in {:.1f}s", self._model, time.perf_counter() - started)
                return response.text or ""
            except Exception as exc:  # noqa: BLE001 - broad on purpose, we retry any failure
                if _timed_out(exc):  # trying again would only double the wait
                    logger.warning("{} gave no reply after {:.1f}s", self._model, time.perf_counter() - started)
                    raise ModelTimeout(f"The AI model ({self._model}) took too long to answer. Please try again.") from exc
                last_exc = exc
                logger.warning("Gemini call failed (attempt {}): {}", attempt + 1, exc)
                if isinstance(exc, errors.ClientError):  # a 4xx: the same request would fail again
                    break
        assert last_exc is not None
        if isinstance(last_exc, errors.APIError):
            reason = _REASONS.get(last_exc.code, f"returned error {last_exc.code}")
            raise ModelError(f"The AI model ({self._model}) {reason}.") from last_exc
        raise last_exc

    def _complete_json(self, system: str, user: str) -> dict:
        strict_system = system + "\n\nRespond with ONLY valid JSON, no markdown fences, no commentary."
        raw = self._complete(strict_system, user)
        return extract_json(raw)

    def resolve_intent(self, question: str, history: list[dict]) -> dict:
        history_text = "\n".join(f"{h['role']}: {h['content']}" for h in history[-6:])
        return self._complete_json(INTENT_SYSTEM_PROMPT, build_intent_user_prompt(question, history_text))

    def generate_sql(self, question: str, schema_context: list[dict]) -> str:
        user = build_sql_generation_user_prompt(question, schema_context)
        return sql_from_reply(self._complete_json(SQL_GENERATION_SYSTEM_PROMPT, user))

    def repair_sql(self, question: str, schema_context: list[dict], bad_sql: str, error: str) -> str:
        user = build_sql_repair_user_prompt(question, schema_context, bad_sql, error)
        return sql_from_reply(self._complete_json(SQL_REPAIR_SYSTEM_PROMPT, user))

    def explain_results(self, question: str, sql: str, columns: list[str], rows: list[dict]) -> str:
        user = build_explanation_user_prompt(question, sql, columns, rows)
        return self._complete(EXPLANATION_SYSTEM_PROMPT, user)
