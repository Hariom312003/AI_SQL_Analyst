"""Every reference query must survive the platform's ingestion, validator and tenant role."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from tests.saas.conftest import DB

ROOT = Path(__file__).resolve().parents[2]


def test_platform_answers_every_reference_query(client, tmp_path):
    pytest.importorskip("pandas")
    admin = make_url(DB).set(database="postgres").render_as_string(hide_password=False)
    # A separate process: the platform reads its settings at import time.
    done = subprocess.run(
        [sys.executable, "-m", "backend.saas.evaluate", "--provider", "gold", "--out", str(tmp_path)],
        cwd=ROOT, env={**os.environ, "EVAL_ADMIN_DATABASE_URL": admin},
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert "60/60 passed" in done.stdout
