"""Asking questions (streamed), conversation history and report downloads."""
from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterator
from datetime import date
from typing import Literal

import redis
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.llm.base import ModelError
from backend.saas import engine as agents
from backend.saas import reports
from backend.saas.api.common import owned
from backend.saas.config import get_settings
from backend.saas.db import Conversation, Dataset, QueryRun, SessionLocal, get_db
from backend.saas.security import ROLES, Principal, audit, cache, require

router = APIRouter(tags=["analyst"])


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    dataset_id: uuid.UUID
    conversation_id: uuid.UUID | None = None


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(jsonable_encoder(data))}\n\n"


def _cache_get(key: str) -> dict | None:
    try:
        hit = cache().get(key)
    except redis.RedisError:
        return None
    return json.loads(hit) if hit else None


def _cache_put(key: str, value: dict) -> None:
    try:
        cache().setex(key, get_settings().answer_cache_seconds, json.dumps(value))
    except redis.RedisError as exc:
        logger.warning("Cache unavailable: {}", exc)


@router.post("/chat/ask")
def ask(body: Question, who: Principal = Depends(require("analyst")), db: Session = Depends(get_db)):
    """Server-sent events: `step` per agent, then `result` or `error`."""
    dataset = owned(db, Dataset, body.dataset_id, who)
    tables = agents.ready_tables(db, who.org_id)
    documents, schema = agents.schema_context(tables, dataset.id)
    if not schema:
        raise HTTPException(409, "This dataset is not ready yet.")
    history: list[dict] = []
    if body.conversation_id:
        conversation = owned(db, Conversation, body.conversation_id, who)
        if conversation.user_id != who.user_id:
            raise HTTPException(404, "Not found.")
        previous = db.scalars(select(QueryRun).where(
            QueryRun.org_id == who.org_id, QueryRun.conversation_id == conversation.id)
            .order_by(QueryRun.created_at.desc()).limit(3)).all()
        for run in reversed(previous):
            history += [{"role": "user", "content": run.answer["resolved_question"]},
                        {"role": "assistant", "content": run.answer["explanation"][:500]}]
        conversation_id = conversation.id
    else:
        conversation_id = uuid.uuid4()

    # The key holds the organisation and the exact data versions, so it cannot
    # serve another tenant's answer or a stale one.
    fingerprint = json.dumps([body.question.strip().lower(), str(dataset.id), date.today().isoformat(),
                              sorted((str(d.id), v.version) for d, v in tables),
                              get_settings().llm_provider, get_settings().llm_model])
    key = f"answer:{who.org_id}:{hashlib.sha256(fingerprint.encode()).hexdigest()}"
    user_id, org_id, dataset_id = who.user_id, who.org_id, dataset.id

    def save(answer: dict, cached: bool) -> dict:
        timings = answer["timings"]
        run_id = uuid.uuid4()
        with SessionLocal.begin() as session:
            if not session.get(Conversation, conversation_id):
                session.add(Conversation(id=conversation_id, org_id=org_id, user_id=user_id,
                                         dataset_id=dataset_id, title=body.question[:160]))
                session.flush()
            session.add(QueryRun(id=run_id, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
                                 question=body.question, answer=jsonable_encoder(answer), status=answer["status"],
                                 cached=cached, total_ms=0 if cached else timings["total_ms"],
                                 llm_ms=0 if cached else timings["llm_ms"],
                                 sql_ms=0 if cached else timings["sql_ms"]))
            audit(session, org_id, user_id, "question.asked", body.question)
        return {**answer, "run_id": run_id, "conversation_id": conversation_id, "cached": cached}

    # The stream can run for many seconds. Holding this connection while save()
    # asks for another one deadlocks the pool under load.
    db.close()

    def stream() -> Iterator[str]:
        try:
            hit = None if history else _cache_get(key)
            if hit:
                yield _event("result", save(hit, True))
                return
            for kind, payload in agents.answer(org_id, body.question, history, documents, schema):
                if kind == "step":
                    yield _event("step", payload)
                    continue
                if not history and payload["status"] == "ok":
                    _cache_put(key, jsonable_encoder(payload))
                yield _event("result", save(payload, False))
        except (ModelError, agents.Busy) as exc:
            yield _event("error", {"detail": str(exc)})
        except Exception:  # noqa: BLE001 - the stream has started, so report in-band
            logger.exception("Question failed")
            yield _event("error", {"detail": "Something went wrong while answering."})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def _sees_all(who: Principal) -> bool:
    return ROLES[who.role] >= ROLES["manager"]


def _visible_run(db: Session, run_id: uuid.UUID, who: Principal) -> QueryRun:
    run = owned(db, QueryRun, run_id, who)
    if not (run.user_id == who.user_id or run.shared or _sees_all(who)):
        raise HTTPException(404, "Not found.")
    return run


def _run_out(run: QueryRun) -> dict:
    return {**run.answer, "run_id": run.id, "conversation_id": run.conversation_id,
            "asked_at": run.created_at, "shared": run.shared, "cached": run.cached}


@router.get("/conversations")
def conversations(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
                  who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    query = select(Conversation).where(Conversation.org_id == who.org_id)
    if not _sees_all(who):
        query = query.where(Conversation.user_id == who.user_id)
    rows = db.scalars(query.order_by(Conversation.created_at.desc()).limit(limit).offset(offset))
    return [{"id": c.id, "title": c.title, "dataset_id": c.dataset_id, "created_at": c.created_at,
             "mine": c.user_id == who.user_id} for c in rows]


def _my_conversation(db: Session, conversation_id: uuid.UUID, who: Principal) -> Conversation:
    conversation = owned(db, Conversation, conversation_id, who)
    if conversation.user_id != who.user_id and not _sees_all(who):
        raise HTTPException(404, "Not found.")
    return conversation


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: uuid.UUID, who: Principal = Depends(require("viewer")),
                 db: Session = Depends(get_db)):
    found = _my_conversation(db, conversation_id, who)
    runs = db.scalars(select(QueryRun).where(QueryRun.org_id == who.org_id, QueryRun.conversation_id == found.id)
                      .order_by(QueryRun.created_at))
    return {"id": found.id, "title": found.title, "dataset_id": found.dataset_id,
            "messages": [_run_out(r) for r in runs]}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID, who: Principal = Depends(require("analyst")),
                        db: Session = Depends(get_db)):
    db.delete(_my_conversation(db, conversation_id, who))
    db.commit()


@router.get("/reports")
def report_list(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0),
                who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    query = select(QueryRun).where(QueryRun.org_id == who.org_id, QueryRun.status == "ok")
    if not _sees_all(who):
        query = query.where(or_(QueryRun.user_id == who.user_id, QueryRun.shared))
    rows = db.scalars(query.order_by(QueryRun.created_at.desc()).limit(limit).offset(offset))
    return [{"run_id": r.id, "question": r.question, "asked_at": r.created_at, "shared": r.shared,
             "mine": r.user_id == who.user_id} for r in rows]


class Share(BaseModel):
    shared: bool


@router.patch("/reports/{run_id}", status_code=204)
def share(run_id: uuid.UUID, body: Share, who: Principal = Depends(require("analyst")),
          db: Session = Depends(get_db)):
    run = _visible_run(db, run_id, who)
    if run.user_id != who.user_id and not _sees_all(who):
        raise HTTPException(403, "Only the author or a manager can change sharing.")
    run.shared = body.shared
    db.commit()


@router.get("/reports/{run_id}.{fmt}")
def download(run_id: uuid.UUID, fmt: Literal["csv", "xlsx", "pdf"], who: Principal = Depends(require("viewer")),
             db: Session = Depends(get_db)):
    run = _visible_run(db, run_id, who)
    dataset = db.get_one(Dataset, db.get_one(Conversation, run.conversation_id).dataset_id)
    meta = {"organisation": who.org.name, "dataset": dataset.name, "asked_at": f"{run.created_at:%d %b %Y}"}
    if fmt == "csv":
        body, media = reports.to_csv(run.answer), "text/csv"
    elif fmt == "xlsx":
        body = reports.to_xlsx(run.answer, meta)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        body, media = reports.to_pdf(run.answer, meta), "application/pdf"
    audit(db, who.org_id, who.user_id, "report.downloaded", fmt)
    db.commit()
    return Response(body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="report-{run.id.hex[:8]}.{fmt}"'})
