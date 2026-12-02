#!/usr/bin/env bash
# Stop the app. Afterwards SHELVE the instance in Exosphere/Horizon so it stops using SUs.
set -uo pipefail
cd "$(dirname "$0")/../.."
pkill -f "streamlit run ui/app.py" && echo "Streamlit stopped"
docker stop uair_clef >/dev/null 2>&1 && echo "Clef stopped"
(cd database && COMPOSE_FILE=docker-compose.yml:../deploy/jetstream2/db.localhost.yml docker compose stop) && echo "PostgreSQL stopped (data kept)"
curl -s http://127.0.0.1:11434/api/generate -d "{\"model\":\"${OLLAMA_MODEL:-qwen3:4b}\",\"keep_alive\":0}" >/dev/null && echo "Qwen unloaded"
echo "Now shelve the instance: a g3.xl uses 64 SU per hour while it is active, even when idle."
