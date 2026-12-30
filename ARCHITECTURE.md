# Platform architecture

This describes the multi-tenant platform. The original single-user app is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
and the reasons for the changes are in [docs/AUDIT.md](docs/AUDIT.md).

```mermaid
flowchart LR
    B[Browser] --> N[Nginx]
    N -->|/| W[Next.js]
    N -->|/api| A[FastAPI]
    A --> R[(Redis<br/>rate limits, answer cache)]
    A -->|app account| C[(PostgreSQL<br/>schema saas)]
    A -->|one role per organisation| T[(PostgreSQL<br/>schema org_&lt;id&gt;)]
    A --> L[Model provider]
    A -->|save upload| V[/Shared volume/]
    K[Worker] -->|claim job| C
    K --> V
    K -->|COPY| T
```

| Path | Responsibility |
| --- | --- |
| `backend/saas/api/` | HTTP endpoints |
| `backend/saas/security.py` | Passwords, tokens, roles, rate limits, audit |
| `backend/saas/tenancy.py` | Schemas, roles and tenant query execution |
| `backend/saas/ingest.py`, `datasets.py`, `worker.py` | CSV loading, versions, job queue |
| `backend/saas/engine.py`, `validator.py`, `analysis.py`, `reports.py` | Agent workflow and outputs |
| `backend/agents/`, `backend/llm/` | Agent nodes and providers shared with the original app |
| `frontend/` | Next.js application |

## Decisions

| Decision | Reason | Cost |
| --- | --- | --- |
| Schema and login role per organisation | The database enforces isolation even if the validator has a bug | A connection pool per active organisation; not suited to tens of thousands of organisations on one server |
| Job queue in PostgreSQL (`SKIP LOCKED`) | A job cannot be lost with Redis; no extra service | Workers poll once a second |
| Schema context built from stored metadata, no vector store | The selected table and those sharing a column are enough at this size | Joins between columns with different names are not found |
| Sync endpoints in a thread pool | Keeps the agent graph simple; measured latency is acceptable | About 40 concurrent blocking requests per process, and questions are capped at 16 |
| Separate package, original app untouched | The live demo and evaluation gate keep working | Two APIs to maintain until the demo is retired |

To scale: add API processes (`API_WORKERS`) and workers (`docker compose up --scale worker=3`). Workers on
other machines need shared storage for uploads. Raise PostgreSQL `max_connections` with the process count.
