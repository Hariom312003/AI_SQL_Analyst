#!/bin/sh
# usage: scripts/restore.sh roles-*.sql analyst-*.dump   (into an EMPTY, freshly started stack)
set -eu
c="docker compose ${COMPOSE_OVERRIDE:--f docker-compose.platform.yml} exec -T postgres"
# Stop writers while data is replaced.
docker compose ${COMPOSE_OVERRIDE:--f docker-compose.platform.yml} stop api worker
# Roles that already exist (postgres, analyst_app) report an error and are skipped.
$c psql -U postgres -q -d postgres < "$1" || true
$c pg_restore -U postgres --clean --if-exists --exit-on-error -d analyst < "$2"
echo restored
docker compose ${COMPOSE_OVERRIDE:--f docker-compose.platform.yml} start api worker
