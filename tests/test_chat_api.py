"""The chat endpoint must not freeze the server while the model is slow.

The database session and the workflow are replaced through FastAPI's dependency
overrides, so these run without Postgres or a model.
"""
from __future__ import annotations

import asyncio
import threading

import httpx
import pytest

from backend.api.main import app
from backend.api.routes import get_workflow
from backend.database.postgres import get_db
from backend.llm.base import ModelError, ModelTimeout


class EmptySession:
    async def execute(self, *args, **kwargs):
        class Result:
            def scalar_one_or_none(self):
                return None

            def scalars(self):
                return self

            def all(self):
                return []

        return Result()

    def add(self, row):
        pass

    async def flush(self):
        pass

    async def commit(self):
        pass


def _ask(workflow, during=None, **extra):
    """POST one question; `during(client)` runs while it is still being answered."""

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            chat = asyncio.create_task(client.post("/api/v1/chat/ask", json={"question": "total revenue?", **extra}))
            seen = await during(client) if during else None
            return await chat, seen

    app.dependency_overrides[get_db] = EmptySession
    app.dependency_overrides[get_workflow] = lambda: workflow
    try:
        return asyncio.run(scenario())
    finally:
        app.dependency_overrides.clear()


def test_the_server_keeps_answering_while_a_question_is_being_worked_on():
    started, release = threading.Event(), threading.Event()

    class SlowWorkflow:
        released = None

        def invoke(self, state):
            started.set()
            # A frozen event loop could never let the health check through to set this.
            self.released = release.wait(timeout=5)
            return {"explanation": "done"}

    workflow = SlowWorkflow()

    async def health_check(client):
        while not started.is_set():
            await asyncio.sleep(0.01)
        reply = await client.get("/api/v1/health")
        release.set()
        return reply

    chat, health = _ask(workflow, during=health_check)

    assert health.status_code == 200
    assert workflow.released is True
    assert chat.json()["explanation"] == "done"


@pytest.mark.parametrize("error, status", [(ModelTimeout("Too slow."), 504), (ModelError("Over the limit."), 502)])
def test_a_model_failure_says_why(error, status):
    class FailingWorkflow:
        def invoke(self, state):
            raise error

    chat, _ = _ask(FailingWorkflow())

    assert chat.status_code == status
    assert chat.json()["detail"] == str(error)


def test_the_selected_dataset_reaches_the_agent():
    seen = {}

    class RecordingWorkflow:
        def invoke(self, state):
            seen.update(state)
            return {"explanation": "done"}

    chat, _ = _ask(RecordingWorkflow(), dataset_id="00000000-0000-0000-0000-000000000001")

    assert chat.status_code == 200
    assert seen["dataset_id"] == "00000000-0000-0000-0000-000000000001"
