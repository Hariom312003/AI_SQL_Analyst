"""Times a large upload and checks the API keeps answering meanwhile.

usage: python loadtests/big_upload.py FILE.csv API_PID WORKER_PID
"""
import sys
import time
import uuid

import requests

path, api_pid, worker_pid = sys.argv[1:]
base = "http://127.0.0.1:8000/api/v1"


def peak(pid):
    return next(int(l.split()[1]) // 1024 for l in open(f"/proc/{pid}/status") if l.startswith("VmHWM"))


token = requests.post(f"{base}/auth/register", json={
    "email": f"big-{uuid.uuid4().hex[:8]}@example.com", "password": "load-test-password",
    "name": "Big", "organization": "Big Ltd"}).json()["access_token"]
headers = {"Authorization": f"Bearer {token}"}
start = time.time()
with open(path, "rb") as fh:
    data = requests.post(f"{base}/datasets", headers=headers, files={"file": ("big.csv", fh)}).json()
print(f"upload accepted in {time.time() - start:.1f}s")
health = []
while data["status"] in ("queued", "processing"):
    t = time.time()
    requests.get(f"{base}/health")
    health.append((time.time() - t) * 1000)
    data = requests.get(f"{base}/datasets/{data['id']}", headers=headers).json()
    time.sleep(0.25)
print(f"{data['status']}: {data['row_count']:,} rows ready after {time.time() - start:.1f}s")
print(f"health during processing: max {max(health):.0f}ms over {len(health)} probes")
print(f"peak memory: API {peak(api_pid)} MB, worker {peak(worker_pid)} MB")
