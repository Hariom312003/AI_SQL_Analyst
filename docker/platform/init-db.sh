#!/bin/sh
# Creates the application's database account on first start. It is not a
# superuser: CREATEROLE (for the per-organisation roles) and database ownership.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE analyst_app LOGIN CREATEROLE PASSWORD :'pw';
ALTER DATABASE analyst OWNER TO analyst_app;
REVOKE TEMPORARY ON DATABASE analyst FROM PUBLIC;
SQL
