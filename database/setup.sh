#!/usr/bin/env bash
# One command to build the whole database:  bash setup.sh
# Needs: Docker, Python 3 with `pip install psycopg2-binary`
set -e
cd "$(dirname "$0")"
docker compose up -d
echo "Waiting for PostgreSQL..."; until docker compose exec -T db pg_isready -U postgres -d utica >/dev/null 2>&1; do sleep 1; done
docker compose exec -T db psql -q -U postgres -d utica -v ON_ERROR_STOP=1 < sql/01_schema.sql
export PGHOST=localhost PGPORT=5432 PGUSER=postgres PGPASSWORD=utica PGDATABASE=utica
python3 load.py --mock
docker compose exec -T db psql -q -U postgres -d utica -v ON_ERROR_STOP=1 < sql/02_views.sql
python3 checks.py
