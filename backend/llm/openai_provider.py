"""Any OpenAI-compatible chat API: OpenAI, Ollama (/v1), vLLM, LM Studio, OpenRouter."""
from __future__ import annotations

import httpx

from backend.llm.base import LLMProvider, ModelError, ModelTimeout, sql_from_reply
from backend.llm.json_utils import extract_json
from backend.prompts.explanation_prompts import EXPLANATION_SYSTEM_PROMPT, build_explanation_user_prompt
from backend.prompts.intent_prompts import INTENT_SYSTEM_PROMPT, build_intent_user_prompt
from backend.prompts.sql_prompts import (
    SQL_GENERATION_SYSTEM_PROMPT,
    SQL_REPAIR_SYSTEM_PROMPT,
    build_sql_generation_user_prompt,
    build_sql_repair_user_prompt,
)

_JSON_ONLY = "\n\nRespond with ONLY valid JSON, no markdown fences, no commentary."


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: int = 60,
                 transport: httpx.BaseTransport | None = None):
        if not base_url or not model:
            raise ValueError("LLM_BASE_URL and LLM_MODEL are required for this provider.")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(base_url=base_url.rstrip("/") + "/", headers=headers,
                                    timeout=timeout, transport=transport)
        self._model = model

    def _complete(self, system: str, user: str) -> str:
        body = {"model": self._model, "temperature": 0.1,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        try:
            reply = self._client.post("chat/completions", json=body)
            reply.raise_for_status()
            return reply.json()["choices"][0]["message"]["content"] or ""
        except httpx.TimeoutException as exc:
            raise ModelTimeout(f"The AI model ({self._model}) took too long to answer.") from exc
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"The AI model ({self._model}) returned error {exc.response.status_code}.") from exc
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise ModelError(f"The AI model ({self._model}) could not be reached or gave a bad reply.") from exc

    def resolve_intent(self, question: str, history: list[dict]) -> dict:
        history_text = "\n".join(f"{h['role']}: {h['content']}" for h in history[-6:])
        return extract_json(self._complete(INTENT_SYSTEM_PROMPT + _JSON_ONLY,
                                           build_intent_user_prompt(question, history_text)))

    def generate_sql(self, question: str, schema_context: list[dict]) -> str:
        return sql_from_reply(extract_json(self._complete(
            SQL_GENERATION_SYSTEM_PROMPT + _JSON_ONLY,
            build_sql_generation_user_prompt(question, schema_context))))

    def repair_sql(self, question: str, schema_context: list[dict], bad_sql: str, error: str) -> str:
        return sql_from_reply(extract_json(self._complete(
            SQL_REPAIR_SYSTEM_PROMPT + _JSON_ONLY,
            build_sql_repair_user_prompt(question, schema_context, bad_sql, error))))

    def explain_results(self, question: str, sql: str, columns: list[str], rows: list[dict]) -> str:
        return self._complete(EXPLANATION_SYSTEM_PROMPT,
                              build_explanation_user_prompt(question, sql, columns, rows))
