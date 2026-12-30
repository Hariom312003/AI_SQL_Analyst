# Platform API

Base path `/api/v1`. Interactive schema at `/docs` outside production. Send `Authorization: Bearer <access token>`.
Errors are `{"detail": "..."}`. Another organisation's resource is reported as 404.

## Authentication
| Endpoint | Body | Notes |
| --- | --- | --- |
| `POST /auth/register` | `email, password (10+), name, organization` | Creates an organisation; you are its admin |
| `POST /auth/login` | `email, password, organization_id?` | Returns `access_token`, sets the refresh cookie |
| `POST /auth/refresh` | cookie | Rotates the refresh token |
| `POST /auth/logout` | cookie | |
| `POST /auth/switch` | `organization_id` | |
| `GET /auth/me`, `PATCH /auth/me` | `name?, current_password?, new_password?` | |
| `POST /auth/invitations/accept` | `token, name, password` | |
| `GET /auth/options` | | Whether reset email and registration are on |
| `POST /auth/password/forgot` | `email` | Same reply whether or not the account exists; 3 a minute per address |
| `POST /auth/password/reset` | `token, password (10+)` | Single use; signs the user out everywhere |

## Endpoints (minimum role)
| Endpoint | Role |
| --- | --- |
| `GET /datasets`, `GET /datasets/{id}`, `GET /datasets/{id}/preview?page&size` | viewer |
| `POST /datasets` (multipart `file, name?, dataset_id?`), returns 202 | manager |
| `PATCH /datasets/{id}/columns/{column}` (`description`), `DELETE /datasets/{id}` | manager |
| `POST /chat/ask` | analyst |
| `GET /conversations`, `GET /conversations/{id}` | viewer (own; manager and admin see all) |
| `DELETE /conversations/{id}` | analyst |
| `GET /reports`, `GET /reports/{run_id}.{csv\|xlsx\|pdf}` | viewer (own and shared; manager and admin see all) |
| `PATCH /reports/{run_id}` (`shared`) | analyst, for own answers |
| `GET /dashboard`, `GET /analytics/{dataset_id}` | viewer |
| `GET /team` | manager |
| `POST /team/invitations`, `DELETE /team/invitations/{id}`, `PATCH`/`DELETE /team/members/{id}` | admin |
| `PATCH /organization`, `GET /audit` | admin |
| `GET /admin/organizations`, `PATCH /admin/organizations/{id}` (`active`) | super admin |
| `GET /health`, `GET /ready` | none |

## Asking a question
```json
POST /chat/ask
{"question": "total sales by category", "dataset_id": "…", "conversation_id": null}
```
The reply is server-sent events: `step` (`{"step": "validation", "sql": "…"}`) for each agent, then one
`result` or `error`. `result` has `run_id, conversation_id, sql, columns, rows, explanation, grounded,
analysis, chart, status (ok|refused|failed), timings, cached`.
