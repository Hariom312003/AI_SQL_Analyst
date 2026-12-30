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

## Public deployment with HTTPS
You need a Linux server with Docker (2 to 4 vCPU and 8 GB is a sensible start), a domain name whose DNS
record points at it, and ports 80 and 443 open.

```bash
git clone https://github.com/Hariom312003/AI_SQL_Analyst.git && cd AI_SQL_Analyst
cp .env.example .env   # set DOMAIN, SECRET_KEY, both database passwords, LLM_PROVIDER, LLM_API_KEY
docker compose -f docker-compose.platform.yml -f docker-compose.tls.yml up -d --build --wait
```
Caddy gets the certificate by itself and replaces Nginx. Keep `ENVIRONMENT=production` and
`COOKIE_SECURE=true`. Decide whether strangers may sign up: `ALLOW_REGISTRATION=false` after creating your
own account closes it.

**Or from GitHub.** Add the secret `DEPLOY_SSH_KEY` (a private key the server accepts) and, preferably,
`DEPLOY_KNOWN_HOSTS` (the output of `ssh-keyscan SERVER`). Then run **Actions → Deploy** with the server
address, user and domain. It uses the `GEMINI_API_KEY` secret, creates the other secrets on the server on
the first run, and checks `/api/v1/ready`. Run it again with sign-ups turned off once you have your account.
The free Gemini tier lets Google use what is sent to improve its products, and questions send sample values
and result rows: do not put real customer data on a free key.

**Password reset email** needs `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM` from any mail
service. Without them, run `... exec api python -m backend.saas.admin reset-link EMAIL` and send the link to
the account's owner.

## Operations
- **Platform admin:** register, then `docker compose -f docker-compose.platform.yml exec api python -m backend.saas.admin promote you@example.com`.
- **Health:** `/api/v1/health` (process up), `/api/v1/ready` (database reachable; reports Redis).
- **Logs:** standard output, one line per request with a request id.
- **Backup:** `scripts/backup.sh DIR`. Restore into a freshly started stack with `scripts/restore.sh ROLES.sql DB.dump`.
  Both were tested on an empty-volume restore. Schedule backups, store them encrypted and off the machine.
- **Upgrade:** back up, pull, `up -d --build --wait`. Database migrations run by themselves before the API starts.
- **Changed `SECRET_KEY`:** `... exec api python -m backend.saas.admin reprovision`.

## Cloud
**Nothing has been deployed to a public server yet.** The HTTPS setup above was tested on one machine with a
local certificate. The images are provider-neutral. If you put a different proxy in front of Nginx, configure
its `real_ip` module or all users will share one rate limit. Move to managed PostgreSQL and Redis when
downtime or backups justify the cost; the managed database account must be allowed `CREATEROLE`.

## Troubleshooting
| Symptom | Likely cause |
| --- | --- |
| API exits with "Insecure production settings" | Fix the settings it lists |
| Signed out on every reload | `COOKIE_SECURE=true` over plain HTTP |
| Dataset stays `queued` | Worker not running |
| `password authentication failed for user "org_…"` | `SECRET_KEY` changed: reprovision |
| `too many connections` | Raise `max_connections` or lower pool sizes and processes |
| `permission denied to create role` | The app account lacks `CREATEROLE` |
