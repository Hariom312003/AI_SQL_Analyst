"""Runs the API next to the Streamlit app, and replaces it after a code update.

Streamlit picks up a new app.py on its own, but a server started earlier keeps
running the old code, so the new screens would talk to the old API.
"""
from __future__ import annotations

import hashlib
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

_APP = "backend.api.main:app"
_LOCK = threading.Lock()  # several visitors can load the page at once


def code_version() -> str:
    """A fingerprint of the backend's source files as they are on disk now."""
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def ensure_backend(api_base: str) -> None:
    """Have a current API serving `api_base`, if it points at this machine."""
    url = urlparse(api_base)
    if url.hostname not in ("localhost", "127.0.0.1"):
        return  # hosted separately: not ours to start or stop
    port = url.port or 8000
    with _LOCK:
        if _listening(port):
            if not _outdated(api_base) or not _stop(port):
                return
            _log("The FastAPI backend was running old code. Stopped it.")
        _start(api_base, port)


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _outdated(api_base: str) -> bool:
    try:
        reply = requests.get(f"{api_base}/health", timeout=5).json()
        return reply.get("version") != code_version()
    except (requests.RequestException, ValueError, AttributeError):
        return False  # busy, or not our API: leave it alone


def _stop(port: int) -> bool:
    """Stop our API process on `port`. Finds it through /proc, so Linux only."""
    pids = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = entry.read_bytes().split(b"\0")
        except OSError:
            continue
        if _APP.encode() in args and str(port).encode() in args:
            pids.append(int(entry.parent.name))
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        deadline = time.time() + 5
        while pids and _listening(port) and time.time() < deadline:
            time.sleep(0.1)
        if not _listening(port):
            break
    return bool(pids) and not _listening(port)


def _start(api_base: str, port: int, wait_s: float = 30.0) -> None:
    _log(f"Starting the FastAPI backend on port {port}...")
    try:
        # Its output goes to the same console, so it shows in the hosting logs.
        subprocess.Popen([sys.executable, "-m", "uvicorn", _APP, "--host", "0.0.0.0", "--port", str(port)])
    except OSError as exc:
        _log(f"Failed to start the FastAPI backend: {exc}")
        return
    deadline = time.time() + wait_s  # startup includes database migrations
    while time.time() < deadline:
        try:
            if requests.get(f"{api_base}/health", timeout=1).status_code == 200:
                _log("The FastAPI backend is healthy.")
                return
        except requests.RequestException:
            pass
        time.sleep(0.5)
    _log("The FastAPI backend did not become healthy in time.")
