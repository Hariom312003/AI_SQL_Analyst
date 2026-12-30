# Technical audit of the original project (commit 3d773a2)

## What exists
Streamlit UI (`app.py`, 624 lines) over a FastAPI API (one router, no auth), a LangGraph pipeline
(intent, schema retrieval, SQL generation, validation, execution, repair, explanation, chart),
providers for Gemini, Claude and an offline rule-based fake, pandas CSV ingestion into PostgreSQL,
TF-IDF + ChromaDB retrieval, two Alembic-managed schemas' worth of tables, Docker Compose, CI, and an
80-case evaluation harness with a regression gate.

Baseline on 30 Dec 2026: 186 tests pass; `python -m evals verify` passes (60/60 gold queries agree).

## Worth keeping
The agent nodes, the provider interface, the sqlglot validator, read-only transactions with a
statement timeout and row cap, and the evaluation harness.

## Findings (reproduced locally unless marked "code review")
| # | Severity | Finding |
|---|---|---|
| 1 | Critical | No authentication: an anonymous client can list, preview, query and delete every dataset. |
| 2 | Critical | One shared namespace; no notion of organisation. Any conversation id can be reused by anyone (code review). |
| 3 | High | Uploading 1,000,000 rows (27 MB) took 37.7 s, blocked `/health` for 34.7 s and peaked at about 690 MB RSS. |
| 4 | High | No upload size limit; the whole file is read into memory (code review). |
| 5 | High | Validator accepts `SELECT version()` and `repeat('x',1000000000)`: a function deny-list cannot be complete. |
| 6 | High | Validator checks columns against the union of all tables (`SELECT y FROM a` passes when `y` is in `b`) and skips the check when a CTE is present. |
| 7 | High | Queries run with the application's own database account, so the validator is the only barrier. |
| 8 | Medium | Preview, profile and dashboard load the whole table into pandas (code review). |
| 9 | Medium | The explanation model sees only the first 20 rows and nothing checks its numbers (code review). |
| 10 | Medium | A missing API key silently selects the fake provider (code review). |
| 11 | Low | Migration failures at start-up are logged and ignored (code review). |

## Roadmap
A new package, `backend/saas`, holds the multi-tenant product and reuses the existing agent nodes.
The original single-user API and Streamlit demo stay as they are, so the live demo and the eval gate
keep working. Choices:

- **Isolation in the database:** one schema and one login role per organisation.
- **Background worker that claims jobs from PostgreSQL** (`FOR UPDATE SKIP LOCKED`) instead of Celery: one job type does not justify another moving part, and a job cannot be lost if Redis restarts.
- **No ChromaDB in the platform:** a tenant's schema is small enough to rank in memory per request.
- **Sync endpoints** run in FastAPI's thread pool; an async rewrite of the agent graph would add risk without measured need.
