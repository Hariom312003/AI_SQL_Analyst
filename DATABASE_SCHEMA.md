# Platform database

## Control plane: schema `saas`
Readable only by the application account. Created by `python -m backend.saas.db`.

```mermaid
erDiagram
    organizations ||--o{ memberships : has
    users ||--o{ memberships : joins
    organizations ||--o{ invitations : sends
    users ||--o{ refresh_tokens : holds
    organizations ||--o{ datasets : owns
    datasets ||--o{ dataset_versions : has
    datasets ||--o{ conversations : about
    conversations ||--o{ query_runs : contains
    organizations ||--o{ audit_log : records
```

| Table | Key columns |
| --- | --- |
| `organizations` | name, plan, currency, active |
| `users` | email (unique), password_hash, is_super_admin |
| `memberships` | org_id, user_id (unique together), role |
| `datasets` | org_id, name, table_name, current_version |
| `dataset_versions` | version, status, progress, row_count, columns (JSON), summary (JSON), heartbeat_at; also the job queue |
| `conversations` | org_id, user_id, dataset_id |
| `query_runs` | question, answer (JSON), status, shared, total/llm/sql milliseconds |
| `invitations`, `refresh_tokens` | only SHA-256 hashes of tokens |
| `audit_log` | org_id, user_id, action, detail |

Foreign keys are indexed and cascade on delete; `query_runs` is also indexed on `(org_id, created_at)`.

## Tenant data: schema `org_<uuid>`
Each upload becomes a table `<name>__v<n>`. A view `<name>` points at the current version and is the only
thing the organisation's role may `SELECT`. Replacing a dataset swaps the view in one transaction.
Column types are `boolean, bigint, numeric, date, timestamp, text`. Uploaded tables get no extra indexes.

## Changing the schema
`init_db` creates missing tables only. Before the first change to an existing table on a deployment with
data, add Alembic migrations for schema `saas` (the original app already uses Alembic for its own tables).
