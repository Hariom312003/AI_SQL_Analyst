"""The UI must replace a server that is still running old code.

A small stand-in process plays the server: it has the same command-line markers
as the real one, so it is found and stopped the same way.
"""
from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from backend import launcher

pytestmark = pytest.mark.skipif(not Path("/proc").exists(), reason="finding the old server needs Linux")

STAND_IN = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
version, port = sys.argv[2], int(sys.argv[4])
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"status": "ok"} if version == "-" else {"status": "ok", "version": version}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", port), Health).serve_forever()
"""


@pytest.fixture
def server():
    """`server(version, app_name)` starts a stand-in and returns (process, api_base)."""
    started = []

    def start(version: str, app_name: str = "backend.api.main:app"):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([sys.executable, "-c", STAND_IN, app_name, version, "--port", str(port)])
        started.append(process)
        deadline = time.time() + 10
        while not launcher._listening(port):
            assert time.time() < deadline, "the stand-in server did not start"
            time.sleep(0.05)
        return process, f"http://127.0.0.1:{port}/api/v1"

    yield start
    for process in started:
        process.kill()
        process.wait()


@pytest.mark.parametrize("old_version", ["-", "0123456789ab"])  # before and after /health reported one
def test_a_server_running_old_code_is_stopped_and_started_again(server, old_version):
    process, api_base = server(old_version)

    with patch.object(launcher, "_start") as start:
        launcher.ensure_backend(api_base)

    assert process.wait(timeout=10) is not None
    start.assert_called_once()


def test_a_server_running_the_current_code_is_left_alone(server):
    process, api_base = server(launcher.code_version())

    with patch.object(launcher, "_start") as start:
        launcher.ensure_backend(api_base)

    assert process.poll() is None
    start.assert_not_called()


def test_someone_elses_server_on_the_port_is_never_stopped(server):
    process, api_base = server("-", app_name="another.app:app")

    with patch.object(launcher, "_start") as start:
        launcher.ensure_backend(api_base)

    assert process.poll() is None
    start.assert_not_called()


def test_a_separately_hosted_api_is_not_touched():
    with patch.object(launcher, "_start") as start, patch.object(launcher, "_listening") as listening:
        launcher.ensure_backend("http://backend:8000/api/v1")

    start.assert_not_called()
    listening.assert_not_called()


def test_the_health_check_reports_the_code_it_runs():
    from backend.api.routes import _VERSION

    assert _VERSION == launcher.code_version()
