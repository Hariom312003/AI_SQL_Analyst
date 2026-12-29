"""Provider-agnostic metering around every LLM API call.

One place for: response cache, rate limiting, retries with backoff, budget
cap, and token / latency / cost recording. The adapter routes the agent's SDK
client through `Meter.call`, so agent code is not modified.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import sqlite3
import sys
import threading
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from evals.pricing import PriceTable


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model_version: str | None = None
    latency_s: float = 0.0


@dataclass
class CallRecord:
    stage: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    cost_usd: float
    cached: bool
    model: str
    key: str = ""


@dataclass
class Recorder:
    """Everything observed while one test case runs."""

    case: Any = None
    calls: list[CallRecord] = field(default_factory=list)
    executed_sql: list[str] = field(default_factory=list)
    rejected_sql: list = field(default_factory=list)  # [sql, validator errors]
    wait_s: float = 0.0     # rate-limit and backoff sleeps
    proxy_s: float = 0.0    # total wall time inside the meter, including waits
    api_error: str | None = None
    failed_keys: set = field(default_factory=set)
    abandoned: bool = False  # set when the case timed out; blocks further calls
    in_flight: bool = False  # a request is waiting for the model right now
    seen: dict = field(default_factory=dict)  # request -> times served in this case
    cache_keys: list = field(default_factory=list)  # every cache entry this case used


current_recorder: ContextVar[Recorder | None] = ContextVar("eval_recorder", default=None)


class APIFailure(Exception):
    """A transient API error that survived all retries. Only this case is affected."""


class StopRun(Exception):
    """Carrying on would be pointless or costly; the run stops and can be resumed."""


class QuotaExhausted(StopRun):
    pass


class BudgetExceeded(StopRun):
    pass


class FatalAPIError(StopRun):
    pass


_SCHEMA = "CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, body TEXT NOT NULL)"


class ResponseCache:
    """SQLite cache keyed by the exact request. Stores the original token counts
    and latency, so a cached run still reports what the agent really costs.

    `recordings` is an optional second, read-only file (the committed baseline
    recordings) that is consulted when the working cache has no entry."""

    def __init__(self, path: Path, recordings: Path | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(_SCHEMA)
        self._recordings = None
        if recordings and recordings.exists():
            self._recordings = sqlite3.connect(
                f"{recordings.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False
            )

    @staticmethod
    def key(**request: Any) -> str:
        blob = json.dumps(request, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def get_json(self, key: str):
        query = "SELECT body FROM responses WHERE key = ?"
        with self._lock:
            row = self._db.execute(query, (key,)).fetchone()
            if row is None and self._recordings is not None:
                row = self._recordings.execute(query, (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_json(self, key: str, value) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO responses VALUES (?, ?)", (key, json.dumps(value)))

    def get(self, key: str) -> LLMResult | None:
        body = self.get_json(key)
        return LLMResult(**body) if body else None

    def put(self, key: str, result: LLMResult) -> None:
        self.put_json(key, asdict(result))

    def export(self, keys: list[str], target: Path) -> int:
        """Writes only these entries to a fresh file (the baseline recordings)."""
        rows = [(k, json.dumps(v)) for k in dict.fromkeys(keys) if (v := self.get_json(k)) is not None]
        temporary = target.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        out = sqlite3.connect(temporary)
        with out:
            out.execute(_SCHEMA)
            out.executemany("INSERT INTO responses VALUES (?, ?)", rows)
        out.close()
        temporary.replace(target)
        return len(rows)

    def close(self) -> None:
        self._db.close()
        if self._recordings is not None:
            self._recordings.close()


class RateLimiter:
    """Keeps at least 60/rpm seconds between live calls."""

    def __init__(self, rpm: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def reserve(self) -> float:
        """Book the next slot and return how long to sleep before using it."""
        with self._lock:
            now = self._clock()
            delay = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.interval
        return delay


_TRANSIENT_NAMES = ("timeout", "connect", "network", "protocol", "readerror", "remote")


def classify_error(exc: Exception) -> str:
    """'retry', 'quota', 'fatal' or 'other' (a bug; let it propagate)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429:
        compact = re.sub(r"[^a-z]", "", str(exc).lower())
        return "quota" if "perday" in compact else "retry"
    if isinstance(code, int):
        if code >= 500 or code == 408:
            return "retry"
        if 400 <= code < 500:
            return "fatal"
    name = type(exc).__name__.lower()
    if isinstance(exc, (ConnectionError, TimeoutError)) or any(n in name for n in _TRANSIENT_NAMES):
        return "retry"
    return "other"


def retry_delay(exc: Exception) -> float | None:
    match = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", str(exc))
    return float(match.group(1)) if match else None


class Meter:
    def __init__(
        self,
        *,
        cache: ResponseCache,
        limiter: RateLimiter,
        prices: PriceTable,
        read_cache: bool = True,
        max_retries: int = 5,
        max_usd: float | None = None,
        secrets: tuple[str, ...] = (),
        sleep: Callable[[float], None] = time.sleep,
        offline: bool = False,
        request_timeout_s: float = 180.0,
        log: Callable[[str], None] = lambda line: print(line, file=sys.stderr, flush=True),
    ):
        self.request_timeout_s, self.log = request_timeout_s, log
        self.cache, self.limiter, self.prices = cache, limiter, prices
        self.offline = offline  # no API key: cached responses only
        self.read_cache, self.max_retries, self.max_usd = read_cache, max_retries, max_usd
        self._secrets = tuple(s for s in secrets if s)
        self._sleep = sleep
        self.spend_usd = 0.0          # live calls only
        self.stop: StopRun | None = None

    def redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def _record(self, stage: str, model: str, result: LLMResult, cached: bool, key: str) -> float:
        cost = self.prices.cost(model, result.model_version, result.input_tokens, result.output_tokens)
        recorder = current_recorder.get()
        if recorder is not None:
            recorder.calls.append(CallRecord(
                stage=stage, input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                latency_s=result.latency_s, cost_usd=cost, cached=cached,
                model=result.model_version or model, key=key,
            ))
            recorder.cache_keys.append(key)
        return cost

    def _pause(self, seconds: float, recorder: Recorder) -> None:
        if seconds > 0:
            recorder.wait_s += seconds  # counted first, so timeouts ignore it
            self._sleep(seconds)

    def call(self, *, provider: str, model: str, stage: str, system: str, user: str,
             params: dict, live: Callable[[], LLMResult]) -> LLMResult:
        started = time.perf_counter()
        recorder = current_recorder.get() or Recorder()
        try:
            request = self.cache.key(provider=provider, model=model, system=system, user=user, params=params)
            # The same request twice in one case (a repair loop) is two separate
            # samples from the model, so each gets its own cache entry.
            occurrence = recorder.seen.get(request, 0)
            key = f"{request}:{occurrence}"
            if self.read_cache and (hit := self.cache.get(key)) is not None:
                self._record(stage, model, hit, cached=True, key=key)
                recorder.seen[request] = occurrence + 1
                return hit
            result = self._call_live(key, model, stage, live, recorder)
            recorder.seen[request] = occurrence + 1
            return result
        finally:
            recorder.proxy_s += time.perf_counter() - started

    def _call_live(self, key: str, model: str, stage: str, live: Callable[[], LLMResult],
                   recorder: Recorder) -> LLMResult:
        # The agent's providers retry immediately on any exception. These two
        # checks stop that from burning quota on a request that already failed.
        if recorder.abandoned:
            raise APIFailure("case abandoned after timeout")
        if self.offline:
            self.stop = FatalAPIError("response not in cache and no API key is set")
        if self.stop is not None:
            recorder.api_error = str(self.stop)
            raise self.stop
        if key in recorder.failed_keys:
            raise APIFailure(recorder.api_error or "request already failed")
        if self.max_usd is not None and self.spend_usd >= self.max_usd:
            self.stop = BudgetExceeded(f"budget cap of ${self.max_usd:.2f} reached")
            recorder.api_error = str(self.stop)
            raise self.stop

        for attempt in range(self.max_retries + 1):
            if recorder.abandoned:  # don't spend quota on a case nobody is waiting for
                raise APIFailure("case abandoned after timeout")
            self._pause(self.limiter.reserve(), recorder)
            begin = time.perf_counter()
            recorder.in_flight = True
            try:
                result = live()
            except Exception as exc:  # noqa: BLE001 - classified below
                recorder.in_flight = False
                kind = classify_error(exc)
                message = self.redact(f"{type(exc).__name__}: {exc}")[:500]
                self.log(f"  api: {stage} request failed after {time.perf_counter() - begin:.0f}s "
                         f"(attempt {attempt + 1}): {message[:200]}")
                if kind == "other":
                    raise
                if kind in ("fatal", "quota"):
                    cls = FatalAPIError if kind == "fatal" else QuotaExhausted
                    self.stop = cls(message)
                    recorder.api_error = message
                    raise self.stop from None
                if attempt < self.max_retries:
                    delay = retry_delay(exc) or min(60.0, 2.0 ** (attempt + 1)) + random.random()
                    self._pause(delay, recorder)
                    continue
                recorder.api_error = message
                recorder.failed_keys.add(key)
                raise APIFailure(message) from None
            recorder.in_flight = False
            result.latency_s = time.perf_counter() - begin
            if result.latency_s > 30:
                self.log(f"  api: {stage} reply took {result.latency_s:.0f}s")
            if result.text:  # an empty answer may be a glitch; never pin it
                self.cache.put(key, result)
            self.spend_usd += self._record(stage, model, result, cached=False, key=key)
            return result
        raise AssertionError("unreachable")
