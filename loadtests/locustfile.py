"""Load test: `locust -f loadtests/locustfile.py --host http://localhost:8000 --headless -u 50 -r 10 -t 60s`

Every virtual user signs in to one shared organisation and mixes dashboard
reads with questions. Run the API with a high AUTH_RATE_LIMIT_PER_MINUTE and
RATE_LIMIT_PER_MINUTE, since all users share one address and account.
"""
import io
import random
import time
import uuid

import requests
from locust import HttpUser, between, events, task

SHARED: dict = {}
QUESTIONS = ["total total_price by category", "average total_price", "total quantity by region",
             "top 5 product by total_price", "count of orders"]


@events.test_start.add_listener
def setup(environment, **_):
    base = environment.host + "/api/v1"
    token = requests.post(f"{base}/auth/register", json={
        "email": f"load-{uuid.uuid4().hex[:8]}@example.com", "password": "load-test-password",
        "name": "Load", "organization": "Load Ltd"}, timeout=30).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    with open("examples/orders_demo.csv", "rb") as fh:
        data = requests.post(f"{base}/datasets", headers=headers,
                             files={"file": ("orders.csv", io.BytesIO(fh.read()))}, timeout=60).json()
    for _ in range(60):
        data = requests.get(f"{base}/datasets/{data['id']}", headers=headers, timeout=30).json()
        if data["status"] == "ready":
            break
        time.sleep(1)
    SHARED.update(headers=headers, dataset=data["id"])


class Analyst(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.client.headers.update(SHARED["headers"])

    @task(3)
    def dashboard(self):
        self.client.get("/api/v1/dashboard")

    @task(2)
    def preview(self):
        self.client.get(f"/api/v1/datasets/{SHARED['dataset']}/preview", name="/api/v1/datasets/[id]/preview")

    def _ask(self, question, name):
        with self.client.post("/api/v1/chat/ask", json={"question": question, "dataset_id": SHARED["dataset"]},
                              name=name, catch_response=True) as reply:
            if "event: result" not in reply.text:
                reply.failure(reply.text[:120])

    @task(3)
    def repeated_question(self):
        self._ask(random.choice(QUESTIONS), "ask (cacheable)")

    @task(2)
    def new_question(self):
        # A unique suffix forces the whole pipeline to run.
        self._ask(f"{random.choice(QUESTIONS)} {uuid.uuid4().hex[:6]}", "ask (uncached)")
