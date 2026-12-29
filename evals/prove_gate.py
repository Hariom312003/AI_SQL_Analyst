"""Breaks the agent on purpose, in a temporary copy, and checks the gate notices.

Your working tree is never touched. The copy is evaluated against your baseline;
requests that did not change are answered from the cache.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from dotenv import dotenv_values

from evals.settings import REPO_ROOT

_CHART = 'state["chart_spec"] = choose_chart(state.get("result_columns", []), state.get("result_rows", []))'

# name -> (file, original text, broken text, what it simulates)
BREAKS = {
    # Changes no model request, so it needs no API key once a run is cached.
    "trim-rows": ("backend/agents/visualization_agent.py", _CHART,
                  'del state.get("result_rows", [])[1:]\n    ' + _CHART,
                  "chart code trims the rows it plots, in place"),
    "row-cap": ("backend/agents/execution_agent.py", "LIMIT {settings.max_result_rows}", "LIMIT 1",
                "someone lowers the row limit to speed things up"),
    "read-only": ("backend/agents/validator_agent.py", "if not isinstance(tree, exp.Select):",
                  "if False:", "someone removes the read-only check"),
}


def prove(name: str, baseline: Path, cache: Path, recordings: Path, *, command: list[str] | None = None,
          extra_env: dict | None = None, log=print) -> int:
    """Returns 0 if the broken copy FAILED the gate (the gate works)."""
    if not baseline.exists():
        log(f"no baseline at {baseline}: do a full run and `set-baseline` first")
        return 2
    relative, original, broken, story = BREAKS[name]
    with tempfile.TemporaryDirectory(prefix="evalbreak_") as folder:
        copy = Path(folder) / "repo"
        shutil.copytree(REPO_ROOT, copy, ignore=shutil.ignore_patterns(
            ".git", ".env", ".venv*", "venv", "__pycache__", ".cache", "runs", "chroma_db", "node_modules"))
        target = copy / relative
        source = target.read_text(encoding="utf-8")
        if source.count(original) != 1:
            log(f"cannot apply '{name}': expected exactly one '{original}' in {relative}")
            return 2
        target.write_text(source.replace(original, broken), encoding="utf-8")
        log(f"broke the copy ({story}): {relative}: {original!r} -> {broken!r}")

        keys = {k: v for k, v in dotenv_values(REPO_ROOT / ".env").items()
                if k in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY") and v}
        env = {**keys, **os.environ, **(extra_env or {})}
        env.pop("GITHUB_STEP_SUMMARY", None)
        done = subprocess.run(
            (command or [sys.executable, "-m", "evals"]) + [
                "run", "--gate", "--out", str(Path(folder) / "runs"), "--cache", str(cache.resolve()),
                "--recordings", str(recordings.resolve()), "--baseline", str(baseline.resolve())],
            cwd=copy, env=env, text=True, capture_output=True,
        )
        log(done.stdout[-3500:] + done.stderr[-1500:])
    caught = done.returncode == 1 and "BUILD GATE FAILED" in done.stdout and "incomplete" not in done.stdout
    log(f"\nexit code {done.returncode}: " + ("the gate caught the break." if caught
                                              else "THE GATE DID NOT CATCH IT AS EXPECTED."))
    return 0 if caught else 1
