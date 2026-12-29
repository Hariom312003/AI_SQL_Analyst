"""Caching, retries, rate limiting, quota, budget and secret redaction."""
import json
import time

import pytest

from evals.llm import (APIFailure, BudgetExceeded, FatalAPIError, LLMResult, Meter, QuotaExhausted,
                       RateLimiter, Recorder, ResponseCache, current_recorder)
from evals.pricing import PriceTable

PRICES = PriceTable({"checked_on": "x", "models": {
    "m-1": [{"from": "2000-01-01", "input": 1.0, "output": 2.0}],
    "m-1-lite": [{"from": "2000-01-01", "input": 0.5, "output": 0.5}]}})


class Fail(Exception):
    def __init__(self, code, text="boom"):
        super().__init__(f"{code} {text}")
        self.code = code


def make(tmp_path, **kwargs):
    sleeps = []
    defaults = dict(cache=ResponseCache(tmp_path / "c.sqlite"), limiter=RateLimiter(0), prices=PRICES,
                    sleep=sleeps.append)
    meter = Meter(**{**defaults, **kwargs})
    return meter, sleeps


def call(meter, live, user="u"):
    return meter.call(provider="p", model="m-1", stage="sql", system="s", user=user, params={}, live=live)


def recording():
    recorder = Recorder()
    current_recorder.set(recorder)
    return recorder


def answer(text="ok"):
    return lambda: LLMResult(text=text, input_tokens=1_000_000, output_tokens=500_000)


def test_cache_replays_original_tokens_latency_and_cost(tmp_path):
    meter, _ = make(tmp_path)
    first = recording()
    call(meter, answer())
    second = recording()
    call(meter, lambda: pytest.fail("must come from the cache"))
    assert second.calls[0].cached and not first.calls[0].cached
    assert second.calls[0].input_tokens == 1_000_000
    assert second.calls[0].latency_s == first.calls[0].latency_s
    assert second.calls[0].cost_usd == pytest.approx(2.0)
    assert meter.spend_usd == pytest.approx(2.0)  # the replay cost nothing


def test_repeated_request_in_one_case_is_a_new_sample(tmp_path):
    meter, _ = make(tmp_path)
    recording()
    assert call(meter, answer("first")).text == "first"
    assert call(meter, answer("second")).text == "second"
    recording()
    assert [call(meter, answer("x")).text, call(meter, answer("x")).text] == ["first", "second"]


def test_retries_with_backoff_then_succeeds(tmp_path):
    meter, sleeps = make(tmp_path)
    recording()
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 3:
            raise Fail(503)
        return LLMResult(text="ok")

    assert call(meter, flaky).text == "ok"
    assert len(attempts) == 3 and len(sleeps) == 2 and sleeps[1] > sleeps[0]


def test_gives_up_and_does_not_let_the_agent_hammer_the_api(tmp_path):
    meter, _ = make(tmp_path, max_retries=2)
    recorder = recording()
    attempts = []

    def down():
        attempts.append(1)
        raise Fail(500)

    for _ in range(3):  # the agent's own retry loop
        with pytest.raises(APIFailure):
            call(meter, down)
    assert len(attempts) == 3 and recorder.api_error


def test_daily_quota_and_bad_key_stop_the_run(tmp_path):
    for error, kind in ((Fail(429, "GenerateRequestsPerDayPerProject"), QuotaExhausted),
                        (Fail(403, "PERMISSION_DENIED"), FatalAPIError)):
        meter, sleeps = make(tmp_path)
        recording()

        def refuse(error=error):
            raise error

        with pytest.raises(kind):
            call(meter, refuse, user=str(error))
        with pytest.raises(kind):
            call(meter, lambda: pytest.fail("no more calls"), user="next")
        assert not sleeps


def test_per_minute_429_is_retried(tmp_path):
    meter, sleeps = make(tmp_path)
    recording()
    attempts = []

    def limited():
        attempts.append(1)
        if len(attempts) == 1:
            raise Fail(429, "PerMinute retryDelay: 7s")
        return LLMResult(text="ok")

    call(meter, limited)
    assert sleeps == [7.0]


def test_budget_cap(tmp_path):
    meter, _ = make(tmp_path, max_usd=1.0)
    recording()
    call(meter, answer(), user="one")
    with pytest.raises(BudgetExceeded):
        call(meter, answer(), user="two")


def test_secrets_are_redacted(tmp_path):
    meter, _ = make(tmp_path, secrets=("AIza-secret",), max_retries=0)
    recorder = recording()

    def leak():
        raise Fail(500, "key AIza-secret is broken")

    with pytest.raises(APIFailure):
        call(meter, leak)
    assert "AIza-secret" not in recorder.api_error and "[redacted]" in recorder.api_error


def test_offline_replay_and_recordings(tmp_path):
    online, _ = make(tmp_path)
    recorder = recording()
    call(online, answer("kept"))
    recordings = tmp_path / "rec.sqlite"
    assert online.cache.export(recorder.cache_keys, recordings) == 1
    offline, _ = make(tmp_path, cache=ResponseCache(tmp_path / "empty.sqlite", recordings), offline=True)
    recording()
    assert call(offline, lambda: pytest.fail("offline")).text == "kept"
    with pytest.raises(FatalAPIError, match="not in cache"):
        call(offline, lambda: pytest.fail("offline"), user="never seen")


def test_empty_answers_are_not_cached(tmp_path):
    meter, _ = make(tmp_path)
    recording()
    call(meter, answer(""))
    recording()
    assert call(meter, answer("real")).text == "real"


def test_rate_limiter_spaces_calls():
    now = [100.0]
    limiter = RateLimiter(6, clock=lambda: now[0])
    assert limiter.reserve() == 0
    assert limiter.reserve() == pytest.approx(10)
    now[0] += 30
    assert limiter.reserve() == 0


def test_price_matching():
    assert PRICES.rate("m-1") == (1.0, 2.0)
    assert PRICES.rate("m-1", "m-1-001") == (1.0, 2.0)
    assert PRICES.rate("m-1", "m-1-lite") == (0.5, 0.5)  # charged as the model that answered
    assert PRICES.rate("unknown") is None


def _timed_out_run(waiting_for_model: bool):
    from evals.adapter import Adapter
    from evals.llm import Recorder, current_recorder

    class SlowWorkflow:
        def invoke(self, state):
            current_recorder.get().in_flight = waiting_for_model
            time.sleep(1)
            return {}

    adapter = Adapter.__new__(Adapter)  # only `run` is under test, no database
    adapter.workflow = SlowWorkflow()
    recorder = Recorder()
    output = adapter.run("q", (), recorder, timeout_s=0.1)
    assert output.timed_out and recorder.abandoned
    return recorder


def test_timeout_while_waiting_for_the_model_is_an_api_error_not_a_wrong_answer():
    assert "no reply from the model" in _timed_out_run(waiting_for_model=True).api_error


def test_timeout_inside_the_agent_still_counts_against_the_agent():
    assert _timed_out_run(waiting_for_model=False).api_error is None


def test_no_more_requests_once_a_case_is_abandoned(tmp_path):
    from evals.llm import APIFailure, Meter, RateLimiter, Recorder, ResponseCache, current_recorder
    from evals.pricing import PriceTable

    recorder, calls = Recorder(), []
    current_recorder.set(recorder)

    def live():
        calls.append(1)
        recorder.abandoned = True  # the case gave up while this request was out
        raise TimeoutError("slow")

    meter = Meter(cache=ResponseCache(tmp_path / "c.sqlite"), limiter=RateLimiter(0),
                  prices=PriceTable.load(), sleep=lambda s: None, log=lambda line: None)
    with pytest.raises(APIFailure):
        meter.call(provider="gemini", model="m", stage="sql", system="s", user="u", params={}, live=live)
    assert len(calls) == 1
    current_recorder.set(None)
