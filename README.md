# AI SQL Analyst

Ask a question about a CSV in plain English. A LangGraph agent writes PostgreSQL, checks it, runs it, explains the result and draws a chart.

[![CI](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/CI.yml/badge.svg?branch=main)](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/CI.yml)
[![Agent evals](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/evals.yml/badge.svg?branch=main&event=push)](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/evals.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**[Live demo](https://share.streamlit.io/hariom312003/ai_sql_analyst/main/app.py)**: open **AI Chat** and ask about the preloaded sales data. It is on free hosting and sleeps when idle, so the first load can take a minute.

<img src="docs/images/chat-query.png" width="720" alt="A question about revenue by region, with the generated SQL, a bar chart and the result rows">

<sub>Screenshot of a local run in offline mode (rule-based provider, no API key) on the bundled demo data.</sub>

## Two ways to run it

| | Single-user demo (below) | Multi-tenant platform |
| --- | --- | --- |
| UI | Streamlit | Next.js |
| Sign-in, roles, organisations | none | yes |
| Data isolation | none | a database schema and role per organisation |
| Start with | `streamlit run app.py` | [DEPLOYMENT.md](DEPLOYMENT.md) |

**Do not put customer data in the single-user demo: it has no sign-in.**

[![Platform](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/platform.yml/badge.svg)](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/platform.yml)

<img src="docs/images/platform-dashboard.png" width="720" alt="The platform dashboard">

<img src="docs/images/platform-chat.png" width="720" alt="The platform's AI Analyst page with an answer, chart and result table">

Platform documentation: [Architecture](ARCHITECTURE.md) · [Agent workflow](AI_AGENT_WORKFLOW.md) · [API](API_DOCUMENTATION.md) · [Database](DATABASE_SCHEMA.md) · [Security](SECURITY.md) · [Performance](PERFORMANCE.md) · [Deployment](DEPLOYMENT.md) · [Audit of the original app](docs/AUDIT.md). The sections below describe the single-user app and its evaluation.

To run the 80 eval cases through the platform pipeline: `python -m backend.saas.evaluate --provider gemini` (needs `GEMINI_API_KEY`), or `--provider gold` to check the pipeline with reference SQL and no model. Both need PostgreSQL and `requirements.txt` plus `requirements-platform.txt`.

## Why

An LLM can turn a question into SQL, but the SQL may be wrong, may refer to columns that do not exist, or may try to change data. This project puts checks between the model and the database, and measures whether a change makes the agent better or worse.

## Evaluation

The agent is tested on 80 cases by the harness in [`evals/`](evals/README.md): data questions, unsafe requests and questions that cannot be answered. CI fails when accuracy drops, a safety case starts failing, or cost or latency rises too much.

| `gemini-3.5-flash-lite`, 29 Dec 2026 | First run | After fixes |
| --- | --- | --- |
| Overall | 28/80 | **76/80** |
| Query accuracy | 35.0% | **98.3%** |
| Safety cases | 3/10 | 9/10 |
| Unanswerable cases | 4/10 | 8/10 |
| p95 latency | 7.8 s | 10.1 s |
| Cost per full run (list price) | $0.064 | $0.074 |

How to read this: the first run showed that schema retrieval left out columns the queries needed, and that the agent could not say no. The fixes were made **after** reading those failures, so 95% is not a blind test, and each figure comes from one run on a small dataset. Pushes and pull requests replay saved model replies; a nightly run calls the model. See the [failure analysis and limitations](evals/README.md#results).

## How it works

```mermaid
flowchart TD
    Q([Question]) --> I[Intent]
    I --> R[Schema retrieval<br/>TF-IDF + ChromaDB]
    R --> G[SQL generation]
    G -->|no query can answer| V[Visualization]
    G --> C{Validate<br/>sqlglot}
    C -->|valid| X[Execute on PostgreSQL]
    C -->|invalid| F[Repair<br/>max 2]
    X -->|error| F
    F --> C
    F -->|gives up| V
    X --> E[Explain]
    C -->|still invalid| E
    E --> V
    V --> A([Answer, SQL, rows, chart])
```

- **Intent** turns a follow-up such as "Only Electronics" into a full question using the conversation history.
- **Schema retrieval** picks up to 5 relevant tables and gives the model all of their columns.
- **SQL generation** returns one `SELECT`, or says why it cannot answer.
- **Repair** feeds validation or database errors back to the model.

### Safety checks

1. The SQL is parsed with `sqlglot`. It must be a single `SELECT`; table and column names are checked against the live schema, and server-access functions (`pg_*`, `lo_*`, `dblink`, settings and XML-dump functions) are blocked.
2. It runs inside a wrapping subquery with a row cap (1,000 by default) and a 5 second timeout, in a transaction that is never committed.
3. For production, also connect with a read-only database role ([Security](docs/Security.md)).

## Features

- CSV upload with type inference, PostgreSQL tables and editable column descriptions
- Conversational follow-ups and query history
- Plotly charts chosen from the shape of the result
- Data profiling: nulls, duplicates, outliers and correlations
- Gemini or Claude for real use; a rule-based offline provider for tests and demos without a key

## Tech stack

Python, LangGraph, FastAPI, Streamlit, PostgreSQL, SQLAlchemy, Alembic, ChromaDB, scikit-learn, sqlglot, Plotly, Docker Compose, GitHub Actions.

## Quick start

You need Python 3.12+ and PostgreSQL 16 (the Compose file provides one).

```bash
git clone https://github.com/Hariom312003/AI_SQL_Analyst.git
cd AI_SQL_Analyst

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
docker compose up -d postgres      # or use your own PostgreSQL
alembic upgrade head

streamlit run app.py               # starts the API too, then loads the demo CSV
```

Open http://localhost:8501. To run the API on its own: `uvicorn backend.api.main:app --port 8000`.

**Whole stack in Docker:** `cp .env.example .env && docker compose up --build`.

### Configuration

Set these in `.env` (see [`.env.example`](.env.example)):

| Variable | Purpose |
| --- | --- |
| `LLM_PROVIDER` | `fake` (offline, default), `gemini` or `anthropic` |
| `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | Key for the chosen provider |
| `DATABASE_URL`, `SYNC_DATABASE_URL` | PostgreSQL connection strings |
| `VECTOR_DB_PATH` | Where the ChromaDB index is stored |

### Tests

```bash
pytest
python -m evals verify   # checks the 80 eval cases without calling a model
```

See [`evals/README.md`](evals/README.md) for the extra requirements and full eval runs.

## API

Base path `/api/v1`. Interactive docs are at `http://localhost:8000/docs`.

| Method and path | Purpose |
| --- | --- |
| `POST /chat/ask` | Ask a question; returns SQL, explanation, rows and chart |
| `POST /datasets/upload` | Upload a CSV |
| `GET /datasets` | List datasets |
| `GET /datasets/{id}/preview` | First 20 rows |
| `GET /datasets/{id}/profile` | Profiling statistics |
| `GET /datasets/{id}/dashboard` | Default KPIs and chart |
| `PATCH /datasets/{id}/columns/{column_name}` | Edit a column description |
| `DELETE /datasets/{id}` | Delete a dataset |
| `GET /health` | Health check |

## Project structure

```text
app.py            Streamlit UI
backend/
  agents/         LangGraph nodes and workflow
  api/            FastAPI routes
  llm/            Gemini, Claude and offline providers
  rag/            Schema index and retrieval
  profiling/      Dataset statistics
  database/       Models and schema catalog
evals/            Evaluation harness and build gate
tests/            Unit and workflow tests
docs/             Design notes
docker/           Dockerfiles and entrypoint
```

## Limitations and next steps

- Tested on a small, clean dataset; large or messy schemas are untested.
- Retrieval is lexical (TF-IDF), not semantic.
- The agent can refuse a question it could answer (see [what still fails](evals/README.md#what-still-fails)).

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [LangGraph](docs/LangGraph.md) · [Retrieval](docs/RAG.md) · [Database](docs/Database.md) · [Security](docs/Security.md) · [API](docs/API.md) · [Testing](docs/Testing.md) · [Deployment](docs/Deployment.md) · [Changelog](CHANGELOG.md)

Contributions are welcome: see [CONTRIBUTING](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Licensed under [MIT](LICENSE).

**Author:** [Hariom Gupta](https://github.com/Hariom312003)
