"""Tests for GeminiProvider using a mocked google-genai client.

These verify that OUR code drives the SDK correctly (right method calls,
right parameter shapes, retry behavior, JSON extraction) without needing a
real GEMINI_API_KEY or network access. They cannot verify Google's actual
API behavior -- only that this code would call it correctly. That's an
honest, meaningful limit: no test suite running in this sandbox can prove
a live third-party API integration works without live credentials, and
fabricating that claim would be dishonest. What CAN be verified -- request
shape, retry logic, JSON recovery, fail-fast on a missing key -- is
verified here.
"""
from __future__ import annotations

import socket
import threading
from unittest.mock import MagicMock, patch

import pytest
from google import genai
from google.genai import errors

from backend.agents import explanation_agent
from backend.llm import gemini_provider
from backend.llm.base import ModelError, ModelTimeout
from backend.llm.gemini_provider import GeminiProvider


def _make_provider_with_mock_client():
    with patch("backend.llm.gemini_provider.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        provider = GeminiProvider(api_key="fake-key-for-testing", model="gemini-2.5-flash")
    return provider, mock_client


def test_raises_a_clear_error_without_an_api_key():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider(api_key=None)


def test_complete_calls_generate_content_with_expected_shape():
    provider, mock_client = _make_provider_with_mock_client()
    mock_response = MagicMock()
    mock_response.text = "Hello from Gemini"
    mock_client.models.generate_content.return_value = mock_response

    result = provider._complete("system prompt", "user prompt")

    assert result == "Hello from Gemini"
    mock_client.models.generate_content.assert_called_once()
    _, kwargs = mock_client.models.generate_content.call_args
    assert kwargs["model"] == "gemini-2.5-flash"
    assert kwargs["contents"] == "user prompt"
    assert kwargs["config"].system_instruction == "system prompt"


def test_generate_sql_extracts_sql_from_a_json_response():
    provider, mock_client = _make_provider_with_mock_client()
    mock_response = MagicMock()
    mock_response.text = '{"sql": "SELECT 1;"}'
    mock_client.models.generate_content.return_value = mock_response

    assert provider.generate_sql("how many rows", []) == "SELECT 1;"


def test_generate_sql_handles_a_markdown_fenced_response():
    """Gemini sometimes wraps JSON in a fence even when asked not to --
    this is exactly what json_utils.extract_json exists to recover from."""
    provider, mock_client = _make_provider_with_mock_client()
    mock_response = MagicMock()
    mock_response.text = '```json\n{"sql": "SELECT 2;"}\n```'
    mock_client.models.generate_content.return_value = mock_response

    assert provider.generate_sql("how many rows", []) == "SELECT 2;"


def test_retries_once_on_a_transient_failure_then_succeeds():
    provider, mock_client = _make_provider_with_mock_client()
    ok_response = MagicMock()
    ok_response.text = "ok"
    mock_client.models.generate_content.side_effect = [Exception("transient"), ok_response]

    assert provider._complete("sys", "user") == "ok"
    assert mock_client.models.generate_content.call_count == 2


def test_raises_after_exhausting_all_retries():
    provider, mock_client = _make_provider_with_mock_client()
    mock_client.models.generate_content.side_effect = Exception("persistent failure")

    with pytest.raises(Exception, match="persistent failure"):
        provider._complete("sys", "user")


def test_client_is_built_with_a_time_limit():
    with patch("backend.llm.gemini_provider.genai.Client") as mock_client_cls:
        GeminiProvider(api_key="fake-key-for-testing")

    assert mock_client_cls.call_args.kwargs["http_options"].timeout == 60_000


def test_a_server_side_deadline_is_not_retried():
    provider, mock_client = _make_provider_with_mock_client()
    mock_client.models.generate_content.side_effect = errors.ServerError(504, {"error": {"message": "deadline"}})

    with pytest.raises(ModelTimeout):
        provider._complete("sys", "user")
    assert mock_client.models.generate_content.call_count == 1


def test_a_silent_model_times_out_through_the_real_sdk(monkeypatch):
    """A real SDK client against a local server that accepts the request and never answers."""
    monkeypatch.setattr(gemini_provider.settings, "llm_timeout_seconds", 1)
    requests_seen = []
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()

        def accept():
            while True:
                try:
                    requests_seen.append(server.accept()[0])
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        real_client = genai.Client
        url = f"http://127.0.0.1:{server.getsockname()[1]}"

        def local_client(api_key, http_options):
            return real_client(api_key=api_key, http_options=http_options.model_copy(update={"base_url": url}))

        with patch("backend.llm.gemini_provider.genai.Client", side_effect=local_client):
            provider = GeminiProvider(api_key="fake-key-for-testing")

        with pytest.raises(ModelTimeout):
            provider._complete("sys", "user")

    assert len(requests_seen) == 1  # no second attempt
    for connection in requests_seen:
        connection.close()


@pytest.mark.parametrize(
    "error, attempts, says",
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), 1, "usage limit"),
        (errors.ClientError(404, {"error": {"message": "no such model"}}), 1, "Check the GEMINI_MODEL"),
        (errors.ServerError(503, {"error": {"message": "busy"}}), 3, "overloaded"),
    ],
)
def test_an_api_error_names_the_model_and_the_reason(error, attempts, says):
    provider, mock_client = _make_provider_with_mock_client()
    mock_client.models.generate_content.side_effect = error

    with pytest.raises(ModelError, match=says) as raised:
        provider._complete("sys", "user")

    assert "gemini-2.5-flash" in str(raised.value)
    assert mock_client.models.generate_content.call_count == attempts


def test_a_failed_summary_keeps_the_query_results():
    provider, mock_client = _make_provider_with_mock_client()
    mock_client.models.generate_content.side_effect = errors.ClientError(429, {"error": {"message": "quota"}})

    state = explanation_agent.run(
        {"resolved_question": "total?", "sql": "SELECT 1", "result_columns": ["n"], "result_rows": [{"n": 1}]},
        provider,
    )

    assert state["explanation"].startswith("Here are the results")
    assert state["result_rows"] == [{"n": 1}]
