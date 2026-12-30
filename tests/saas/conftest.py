"""Platform tests run against real PostgreSQL and Redis. They skip if either is
missing, unless REQUIRE_SERVICES=1 (set in CI) makes that a failure."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid

import pytest

DB = os.environ.get("SAAS_TEST_DATABASE_URL",
                    "postgresql+psycopg2://sql_analyst:sql_analyst@localhost:5432/saas_test")
UPLOADS = tempfile.mkdtemp(prefix="saas-test-")
# Set before backend.saas is imported: it reads settings at import time.
os.environ.update(SAAS_DATABASE_URL=DB, REDIS_URL=os.environ.get("SAAS_TEST_REDIS_URL", "redis://localhost:6379/15"),
                  JOBS_INLINE="true", UPLOAD_DIR=UPLOADS, LLM_PROVIDER="fake", ENVIRONMENT="test",
                  AUTH_RATE_LIMIT_PER_MINUTE="1000", RATE_LIMIT_PER_MINUTE="10000", MAX_UPLOAD_MB="2")

SALES = ("order_date,product,category,quantity,total_price\n"
         "2026-10-03,Kettle,Home,2,2400\n2026-10-19,Lamp,Home,1,900\n"
         "2026-11-02,Phone,Electronics,1,15000\n2026-11-21,Kettle,Home,3,3600\n"
         "2026-12-05,Phone,Electronics,2,30000\n2026-12-18,Lamp,Home,4,3600\n")


@pytest.fixture(scope="session")
def client():
    from sqlalchemy import text

    try:
        from backend.saas.db import engine
        from backend.saas.security import cache
        cache().flushdb()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        if os.environ.get("REQUIRE_SERVICES"):
            raise
        pytest.skip(f"PostgreSQL/Redis not available: {exc}")
    from fastapi.testclient import TestClient

    from backend.saas.main import app

    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS saas CASCADE"))
    with TestClient(app) as test_client:
        yield test_client
    shutil.rmtree(UPLOADS, ignore_errors=True)


class Org:
    def __init__(self, client, label="Shop"):
        self.client = client
        self.email = f"{uuid.uuid4().hex[:10]}@example.com"
        self.password = "correct-horse-battery"
        reply = client.post("/api/v1/auth/register", json={
            "email": self.email, "password": self.password, "name": "Owner", "organization": f"{label} Ltd"})
        assert reply.status_code == 201, reply.text
        self.headers = {"Authorization": f"Bearer {reply.json()['access_token']}"}
        self.id = uuid.UUID(self.get("/auth/me").json()["organization"]["id"])

    def get(self, path, **kw):
        return self.client.get(f"/api/v1{path}", headers=self.headers, **kw)

    def post(self, path, **kw):
        return self.client.post(f"/api/v1{path}", headers=self.headers, **kw)

    def patch(self, path, **kw):
        return self.client.patch(f"/api/v1{path}", headers=self.headers, **kw)

    def delete(self, path):
        return self.client.delete(f"/api/v1{path}", headers=self.headers)

    def upload(self, content=SALES, name="sales", **data):
        body = content.encode() if isinstance(content, str) else content
        return self.post("/datasets", files={"file": (f"{name}.csv", body, "text/csv")}, data=data)

    def ask(self, question, dataset_id, **extra):
        reply = self.post("/chat/ask", json={"question": question, "dataset_id": dataset_id, **extra})
        assert reply.status_code == 200, reply.text
        events = [(block.split("\n")[0][7:], json.loads(block.split("\n")[1][6:]))
                  for block in reply.text.strip().split("\n\n")]
        return events

    def member(self, role):
        email = f"{uuid.uuid4().hex[:10]}@example.com"
        token = self.post("/team/invitations", json={"email": email, "role": role}).json()["token"]
        reply = self.client.post("/api/v1/auth/invitations/accept", json={
            "token": token, "name": role, "password": "another-long-password"})
        assert reply.status_code == 200, reply.text
        other = object.__new__(Org)
        other.client, other.id, other.email = self.client, self.id, email
        other.headers = {"Authorization": f"Bearer {reply.json()['access_token']}"}
        return other


@pytest.fixture
def make_org(client):
    return lambda label="Shop": Org(client, label)
