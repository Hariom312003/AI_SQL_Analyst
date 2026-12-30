# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Multi-tenant platform (`backend/saas`, `frontend/`): organisations, sign-in, four roles and a platform admin,
  invitations, database-level tenant isolation, streaming CSV ingestion with versions and a background worker,
  streamed answers, conversation history, PDF/Excel/CSV reports, dashboard and analytics, audit log.
- Provider for OpenAI-compatible APIs, including Ollama.
- Password reset by email or operator command, pie, histogram and heatmap charts, database migrations, and an
  HTTPS deployment file.
- `python -m backend.saas.evaluate` runs the 80 eval cases through the platform, with a `Platform model eval` workflow.
- Docker Compose stack with Nginx, backup and restore scripts, load tests and a `Platform` CI workflow.

### Fixed
- Chat no longer counts rows twice after a file is uploaded again: it reads one copy, the selected dataset.
- Queries run in a read-only transaction, and writes hidden inside `WITH`, `SELECT INTO` and `FOR UPDATE` are rejected.
- `UNION`, `INTERSECT` and `EXCEPT` queries are no longer rejected.
- A query that fails the safety checks is reported as not run, instead of as validated.
- The first page load after a quiet spell no longer fails: dropped database connections are replaced before use.
- Totals and averages of whole-number columns, such as units sold, now get a chart.

## [1.0.0] - 2026-07-14

### Added
- **LangGraph Agent Workflow**: Implemented Intent, SQL Generation, SQL Validation, SQL Repair, and Explanation agents.
- **RAG Schema Index**: Integrated ChromaDB for semantic search over dataset column glossary context.
- **FastAPI Backend Services**: Exposed routes for database upload, dynamic profiles, Plotly charts, and chat executions.
- **Modernized UI Layout**: Sidebar navigation containing 🏠 Dashboard, 💬 AI Chat, 📂 Dataset Manager, 📊 Data Explorer, and 📈 Analytics Dashboard.
- **Dataset Manager Actions**: Added lightweight HTTP support to preview datasets (first 20 rows) and delete datasets (drop table).
- **Default Ingest**: Built first-boot auto-ingest for sample `orders_demo.csv` file.

### Fixed
- Fixed host compatibility with Python 3.14 by launching the uvicorn backend and test execution environments inside WSL Ubuntu (running Python 3.12).
- Resolved system-level cp1252 charmap encoding exception on Windows command prompts.
