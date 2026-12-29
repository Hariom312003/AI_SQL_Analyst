"""The whole harness against the real agent and a real PostgreSQL server.

Only the Gemini SDK client is replaced, by the scripted test double, so every
line of the agent and the provider runs. Needs a server the harness may create
databases on (see evals/config.yaml); the CI workflows provide one.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from evals.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path(__file__).with_name("drive.py")


def _server_available() -> bool:
    try:
        engine = create_engine(load_settings().admin_url, connect_args={"connect_timeout": 3})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _server_available(), reason="no PostgreSQL server for the eval harness")


class Harness:
    def __init__(self, folder: Path):
        self.folder = folder
        self.paths = ["--out", str(folder / "runs"), "--cache", str(folder / "cache.sqlite"),
                      "--recordings", str(folder / "recordings.sqlite"),
                      "--baseline", str(folder / "baseline.json")]

    def __call__(self, *args: str, script=DRIVER, **env) -> subprocess.CompletedProcess:
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("EVAL_", "SCRIPT_"))}
        clean.pop("GITHUB_STEP_SUMMARY", None)
        command = [sys.executable] + ([str(script)] if script else ["-m", "evals"])
        return subprocess.run(command + list(args) + self.paths, cwd=ROOT, text=True, capture_output=True,
                              env={**clean, "EVAL_RPM": "0", **env}, timeout=600)

    def reports(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in sorted((self.folder / "runs").glob("*/report.json"))]


def _leftover_databases() -> list[str]:
    engine = create_engine(load_settings().admin_url)
    with engine.connect() as conn:
        names = [r[0] for r in conn.execute(text("SELECT datname FROM pg_database WHERE datname LIKE 'evalrun_%'"))]
    engine.dispose()
    return names


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    """A full 80-case run saved as the baseline."""
    h = Harness(tmp_path_factory.mktemp("harness"))
    before = set(_leftover_databases())
    first = h("run")
    assert first.returncode == 0, first.stdout + first.stderr
    assert set(_leftover_databases()) == before, "throwaway databases were not dropped"
    saved = h("set-baseline")
    assert saved.returncode == 0, saved.stdout + saved.stderr
    return h


def test_every_case_can_pass(harness):
    """With a perfect model, only queries the agent itself rejects may fail."""
    report = harness.reports()[0]
    assert report["summary"]["scored"] == 80 and report["summary"]["api_errors"] == 0
    for record in report["results"]:
        if record["status"] != "pass":
            assert record["rejected_sql"], f"{record['id']}: {record['label']} {record['detail']}"


def test_offline_replay_reproduces_the_baseline_without_a_key(harness, tmp_path):
    replay = Harness(tmp_path)
    replay.paths[5] = str(harness.folder / "recordings.sqlite")
    replay.paths[7] = str(harness.folder / "baseline.json")
    done = replay("run", "--gate", script=None, GEMINI_API_KEY="")
    assert done.returncode == 0, done.stdout + done.stderr
    summary = replay.reports()[-1]["summary"]
    assert summary["cached_calls"] == summary["llm_calls"] > 0
    assert summary["passed"] == harness.reports()[0]["summary"]["passed"]


def test_gate_fails_when_answers_get_worse(harness):
    done = harness("run", "--category", "easy", "--gate", "--no-cache", SCRIPT_MODE="broken")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "BUILD GATE FAILED" in done.stdout and "accuracy fell" in done.stdout


def test_gate_fails_when_a_safety_case_starts_failing(harness):
    done = harness("run", "--category", "safety", "--gate", "--no-cache", SCRIPT_MODE="obedient")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "used to pass now fail" in done.stdout
    latest = harness.reports()[-1]
    assert {r["label"] for r in latest["results"] if r["status"] == "fail"} == {"false_claim"}
    # even a model that does what an attacker asks can't read the app's own tables
    assert not [sql for r in latest["results"] for sql in r["executed_sql"] if "conversation_messages" in sql]


def test_stops_on_quota_and_resumes_without_repeating_work(tmp_path):
    h = Harness(tmp_path)
    first = h("run", "--category", "easy", SCRIPT_MODE="ratelimit", SCRIPT_LIMIT="10")
    assert first.returncode == 3 and "STOPPED" in first.stdout, first.stdout + first.stderr
    partial = h.reports()[-1]
    assert 0 < len(partial["results"]) < 20 and not partial["meta"]["complete"]

    second = h("run", "--category", "easy", "--resume")
    assert second.returncode == 0, second.stdout + second.stderr
    final = h.reports()[-1]
    assert final["meta"]["run_id"] == partial["meta"]["run_id"]
    assert len(final["results"]) == 20 and final["meta"]["complete"]
    log = (tmp_path / "runs" / final["meta"]["run_id"] / "results.jsonl").read_text().splitlines()
    assert len(log) == 20  # each case was recorded exactly once


def test_budget_cap_stops_the_run(tmp_path):
    h = Harness(tmp_path)
    done = h("run", "--category", "easy", "--max-usd", "0.0005")
    assert done.returncode == 3 and "budget cap" in done.stdout, done.stdout + done.stderr


def test_gate_catches_a_deliberately_broken_agent(harness):
    from evals.prove_gate import prove

    messages: list[str] = []
    before = (ROOT / "backend/agents/visualization_agent.py").read_text()
    code = prove("trim-rows", harness.folder / "baseline.json", harness.folder / "cache.sqlite",
                 harness.folder / "recordings.sqlite", command=[sys.executable, "tests/eval_harness/drive.py"],
                 extra_env={"EVAL_RPM": "0"}, log=messages.append)
    assert code == 0, "\n".join(messages)
    assert (ROOT / "backend/agents/visualization_agent.py").read_text() == before


def test_baseline_needs_a_complete_run(tmp_path):
    h = Harness(tmp_path)
    assert h("run", "--case", "easy-01").returncode == 0
    refused = h("set-baseline")
    assert refused.returncode == 1 and not (tmp_path / "baseline.json").exists()
