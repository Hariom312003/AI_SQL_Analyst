"""TEST DOUBLE ONLY: runs the real CLI with the scripted client swapped in.

Refuses to run unless every output location is explicit, so scripted answers
can never leak into real results.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from google import genai  # noqa: E402

from scripted_llm import ScriptedClient  # noqa: E402

from evals.cli import main  # noqa: E402

REQUIRED = {"run": {"--cache", "--out", "--recordings"},
            "set-baseline": {"--cache", "--out", "--recordings", "--baseline"}}

if __name__ == "__main__":
    args = sys.argv[1:]
    if args and (missing := REQUIRED.get(args[0], set()) - set(args)):
        raise SystemExit(f"test driver: {sorted(missing)} required")
    genai.Client = ScriptedClient
    os.environ["GEMINI_API_KEY"] = "test-only-not-a-real-key"
    raise SystemExit(main(args))
