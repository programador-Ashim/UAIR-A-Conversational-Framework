#!/usr/bin/env bash
# Stop the app. Afterwards SHELVE the instance in Exosphere/Horizon so it stops using SUs.
set -uo pipefail
cd "$(dirname "$0")/../.."
pkill -f "streamlit run ui/app.py" && echo "Streamlit stopped"
docker stop uair_clef >/dev/null 2>&1 && echo "Clef stopped"
(cd database && COMPOSE_FILE=docker-compose.yml:../deploy/jetstream2/db.localhost.yml docker compose stop) && echo "PostgreSQL stopped (data kept)"
bash deploy/jetstream2/ollama.sh stop
echo "Now shelve the instance: a g3.xl uses 64 SU per hour while it is active, even when idle."
