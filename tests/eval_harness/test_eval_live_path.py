"""The real Gemini SDK against a local stand-in server: no key, no network, no quota."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from evals.adapter import _wrap_client
from evals.llm import APIFailure, Meter, RateLimiter, Recorder, ResponseCache, current_recorder
from evals.pricing import PriceTable

REPLY = {
    "candidates": [{"content": {"parts": [{"text": "hello"}], "role": "model"}}],
    "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2, "thoughtsTokenCount": 3},
    "modelVersion": "stand-in-1",
}


@pytest.fixture
def server():
    state = {"delay": 0.0, "status": 200, "paths": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["paths"].append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(state["delay"])
            body = REPLY if state["status"] == 200 else {"error": {"code": state["status"], "message": "busy"}}
            try:
                self.send_response(state["status"])
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client gave up, which is what the timeout test wants

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}"
    yield state
    httpd.shutdown()


def _provider(server, tmp_path, **options):
    from google import genai
    from google.genai import types

    from backend.llm.gemini_provider import GeminiProvider

    provider = GeminiProvider(api_key="not-a-real-key", model="gemini-3.5-flash-lite")
    provider._client = genai.Client(api_key="not-a-real-key",
                                    http_options=types.HttpOptions(base_url=server["url"]))
    meter = Meter(cache=ResponseCache(tmp_path / "c.sqlite"), limiter=RateLimiter(0),
                  prices=PriceTable.load(), sleep=lambda s: None, log=lambda line: None, **options)
    _wrap_client(provider, "gemini", meter)
    recorder = Recorder()
    current_recorder.set(recorder)
    return provider, recorder


def test_a_real_sdk_request_goes_through_the_meter(server, tmp_path):
    provider, recorder = _provider(server, tmp_path)
    assert provider._complete("system prompt", "question") == "hello"
    assert [p.rsplit("/", 1)[-1] for p in server["paths"]] == ["gemini-3.5-flash-lite:generateContent"]
    call = recorder.calls[0]
    assert (call.input_tokens, call.output_tokens) == (7, 5)
    current_recorder.set(None)


@pytest.mark.parametrize("trouble", [{"delay": 1.0}, {"status": 503}])
def test_a_slow_or_failing_api_is_reported_as_an_api_error(server, tmp_path, trouble):
    server.update(trouble)
    provider, recorder = _provider(server, tmp_path, request_timeout_s=0.3, max_retries=1)
    with pytest.raises(APIFailure):
        provider._complete("system prompt", "question")
    assert recorder.api_error
    assert len(server["paths"]) == 2  # one try and one retry, none from the agent's own loop
    current_recorder.set(None)
