#!/usr/bin/env bash
# Runs on the server, from the unpacked repository:  DOMAIN=... scripts/deploy.sh < gemini-key
# The first run creates .env with fresh secrets; later runs keep them.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${DOMAIN:?set DOMAIN}"
[[ $DOMAIN =~ ^[A-Za-z0-9.-]+$ ]] || { echo "DOMAIN is not a host name" >&2; exit 1; }
ALLOW_REGISTRATION=${ALLOW_REGISTRATION:-true}
key=""
if [ ! -t 0 ]; then read -r key || true; fi # stdin, so the key never shows in a process list

command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
fi
docker=(docker)
docker info >/dev/null 2>&1 || docker=(sudo docker)

umask 077
touch .env
set_value() { # replaces NAME in .env
  grep -v "^$1=" .env > .env.new || true
  printf '%s=%s\n' "$1" "$2" >> .env.new
  mv .env.new .env
}
keep_or_set() { grep -q "^$1=." .env || set_value "$1" "$2"; }

keep_or_set POSTGRES_PASSWORD "$(openssl rand -hex 24)"
keep_or_set APP_DB_PASSWORD "$(openssl rand -hex 24)"
keep_or_set SECRET_KEY "$(openssl rand -hex 32)"
keep_or_set LLM_PROVIDER gemini
keep_or_set LLM_MODEL gemini-3.5-flash-lite
set_value ENVIRONMENT production
set_value COOKIE_SECURE true
set_value DOMAIN "$DOMAIN"
set_value ALLOW_REGISTRATION "$ALLOW_REGISTRATION"
[ -z "$key" ] || set_value LLM_API_KEY "$key"
grep -q "^LLM_API_KEY=." .env || { echo "No model key: pass it on standard input" >&2; exit 1; }

# shellcheck disable=SC2086  # COMPOSE_EXTRA holds further -f options
"${docker[@]}" compose -f docker-compose.platform.yml -f docker-compose.tls.yml ${COMPOSE_EXTRA:-} \
  up -d --build --wait --wait-timeout 600
