import httpx
import pytest

from backend.llm.base import ModelError, ModelTimeout
from backend.llm.fake_provider import FakeLLMProvider
from backend.llm.openai_provider import OpenAICompatibleProvider
from backend.saas import datasets, engine
from backend.saas.db import engine as database


def test_no_app_connection_is_held_while_an_answer_is_worked_out(make_org, monkeypatch):
    """Regression: holding one here deadlocked the pool at 250 concurrent users."""
    shop = make_org()
    data = shop.upload().json()
    held = []

    class Spy(FakeLLMProvider):
        def resolve_intent(self, question, history):
            held.append(database.pool.checkedout())
            return super().resolve_intent(question, history)

    monkeypatch.setattr(engine, "get_llm", lambda: Spy())
    assert shop.ask("total quantity", data["id"])[-1][0] == "result"
    assert held == [0]


def test_a_model_timeout_is_reported(make_org, monkeypatch):
    shop = make_org()
    data = shop.upload().json()

    class Slow(FakeLLMProvider):
        def generate_sql(self, *args):
            raise ModelTimeout("The AI model took too long to answer.")

    monkeypatch.setattr(engine, "get_llm", lambda: Slow())
    name, payload = shop.ask("total quantity", data["id"])[-1]
    assert name == "error" and "too long" in payload["detail"]


def test_queued_jobs_are_claimed_once(make_org, monkeypatch):
    from backend.saas.config import get_settings

    shop = make_org()
    monkeypatch.setattr(get_settings(), "jobs_inline", False)
    assert shop.upload().json()["status"] == "queued"
    job = datasets.claim_job()
    assert job and datasets.claim_job() is None
    datasets.process(job)
    assert shop.get("/datasets").json()[0]["status"] == "ready"


def _provider(handler):
    return OpenAICompatibleProvider("http://llm.test/v1", "m", transport=httpx.MockTransport(handler))


def test_openai_compatible_provider():
    def ok(request):
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"sql": "SELECT 1", "note": ""}'}}]})

    assert _provider(ok).generate_sql("q", []) == "SELECT 1"
    with pytest.raises(ModelError, match="429"):
        _provider(lambda r: httpx.Response(429)).generate_sql("q", [])

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ModelTimeout):
        _provider(slow).generate_sql("q", [])
