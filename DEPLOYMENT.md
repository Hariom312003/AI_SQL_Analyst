# Deploying the platform

## Run with Docker Compose
```bash
cp .env.example .env    # fill in the platform section
docker compose -f docker-compose.platform.yml up -d --build --wait
```
Open http://localhost:8080. To try it on your own machine without a model key, set `ENVIRONMENT=local`,
`COOKIE_SECURE=false`, `LLM_PROVIDER=fake`. The fake provider only understands simple questions such as
"total total_price by category".

Required: `POSTGRES_PASSWORD`, `APP_DB_PASSWORD` (letters and digits, since it goes into a URL),
`SECRET_KEY`, `LLM_PROVIDER`. If `.env` still has `ENVIRONMENT=local` from the original app, change it for
production.

| Provider | Settings |
| --- | --- |
| Gemini / Claude | `LLM_PROVIDER=gemini` or `anthropic`, `LLM_API_KEY`, optional `LLM_MODEL` |
| OpenAI-compatible | `LLM_PROVIDER=openai`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` |
| Ollama on the host | `LLM_PROVIDER=ollama`, `LLM_MODEL`, `LLM_BASE_URL=http://host.docker.internal:11434/v1` (Linux also needs a `host-gateway` entry) |

## Run without Docker
Needs Python 3.12+, Node 22, PostgreSQL 16 and Redis. The database account needs `CREATEROLE` and ownership
of the database.
```bash
pip install -r requirements-platform.txt
uvicorn backend.saas.main:app --port 8000     # terminal 1
python -m backend.saas.worker                 # terminal 2
cd frontend && npm ci && npm run dev          # terminal 3, http://localhost:3000
```

## Operations
- **Platform admin:** register, then `docker compose -f docker-compose.platform.yml exec api python -m backend.saas.admin promote you@example.com`.
- **Health:** `/api/v1/health` (process up), `/api/v1/ready` (database reachable; reports Redis).
- **Logs:** standard output, one line per request with a request id.
- **Backup:** `scripts/backup.sh DIR`. Restore into a freshly started stack with `scripts/restore.sh ROLES.sql DB.dump`.
  Both were tested on an empty-volume restore. Schedule backups, store them encrypted and off the machine.
- **Upgrade:** back up, pull, `up -d --build --wait`. See the schema note in [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md).
- **Changed `SECRET_KEY`:** `... exec api python -m backend.saas.admin reprovision`.

## Cloud
**Nothing has been deployed to a cloud.** The images are provider-neutral. The cheapest reasonable start is
one VM (2 to 4 vCPU, 8 GB) on AWS, Azure or Google Cloud running this Compose file, behind a TLS
terminator (the provider's load balancer, or Caddy), with the port bound to localhost or a private address
(`BIND_ADDRESS`). If Nginx sits behind another proxy, configure its `real_ip` module or all users will share
one rate limit. Move to managed PostgreSQL and Redis when downtime or backups justify the cost; the managed
database account must be allowed `CREATEROLE`.

## Troubleshooting
| Symptom | Likely cause |
| --- | --- |
| API exits with "Insecure production settings" | Fix the settings it lists |
| Signed out on every reload | `COOKIE_SECURE=true` over plain HTTP |
| Dataset stays `queued` | Worker not running |
| `password authentication failed for user "org_…"` | `SECRET_KEY` changed: reprovision |
| `too many connections` | Raise `max_connections` or lower pool sizes and processes |
| `permission denied to create role` | The app account lacks `CREATEROLE` |
