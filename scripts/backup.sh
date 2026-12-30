#!/bin/sh
# usage: scripts/backup.sh DIRECTORY   (keep the output private: it holds customer data)
set -eu
out=${1:?directory}; mkdir -p "$out"; umask 077
c="docker compose ${COMPOSE_OVERRIDE:--f docker-compose.platform.yml} exec -T postgres"
stamp=$(date +%Y%m%d-%H%M%S)
$c pg_dumpall -U postgres --roles-only > "$out/roles-$stamp.sql"
$c pg_dump -U postgres -Fc analyst > "$out/analyst-$stamp.dump"
echo "$out/analyst-$stamp.dump"
