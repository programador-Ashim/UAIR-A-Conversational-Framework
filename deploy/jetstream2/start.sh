#!/usr/bin/env bash
# Start everything on the Jetstream2 instance. Every port is bound to 127.0.0.1;
# reach the chat from your laptop with:  ssh -N -L 8501:127.0.0.1:8501 exouser@<instance-ip>
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$(pwd)
set -a; [ -f deploy/jetstream2/.env ] && . deploy/jetstream2/.env; set +a
mkdir -p deploy/jetstream2/logs

echo "== 1/4 PostgreSQL (localhost only)"
export COMPOSE_FILE=docker-compose.yml:../deploy/jetstream2/db.localhost.yml
if docker volume ls -q | grep -q utica_pgdata; then
  (cd database && docker compose up -d)
else
  (cd database && PATH="$ROOT/.venv/bin:$PATH" bash setup.sh)     # first run builds and loads the mock data
fi

if [ "${UAIR_ROUTER:-qwen}" = "clef" ]; then
  echo "== 2/4 Clef-flash on SGLang (first start downloads weights, can take several minutes)"
  if ! docker ps --format '{{.Names}}' | grep -qx uair_clef; then
    docker rm -f uair_clef >/dev/null 2>&1 || true
    docker run -d --name uair_clef --gpus all --shm-size 32g --ipc=host \
      -p 127.0.0.1:30000:30000 -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
      ${HF_TOKEN:+-e HF_TOKEN} "${SGLANG_IMAGE:-lmsysorg/sglang:dev-clef}" \
      sglang serve --model-path "${CLEF_MODEL:-Cloudflare/clef-flash}" --host 0.0.0.0 --port 30000 \
      --mem-fraction-static "${SGLANG_MEM_FRACTION:-0.6}"
  fi
  until curl -sf http://127.0.0.1:30000/health >/dev/null; do
    docker ps --format '{{.Names}}' | grep -qx uair_clef || { docker logs --tail 40 uair_clef; exit 1; }
    sleep 5
  done
  echo "Clef ready."
else
  echo "== 2/4 Clef router off (UAIR_ROUTER=${UAIR_ROUTER:-qwen})"
fi

echo "== 3/4 Ollama"
curl -sf http://127.0.0.1:11434/api/tags >/dev/null || sudo systemctl start ollama
until curl -sf http://127.0.0.1:11434/api/tags >/dev/null; do sleep 2; done
# warm the model so the first student question is not slow
curl -s http://127.0.0.1:11434/api/generate -d "{\"model\":\"${OLLAMA_MODEL:-qwen3:4b}\",\"keep_alive\":\"30m\"}" >/dev/null

echo "== 4/4 Streamlit chat on 127.0.0.1:8501"
pkill -f "streamlit run ui/app.py" 2>/dev/null || true
nohup .venv/bin/python -m streamlit run ui/app.py --server.address 127.0.0.1 --server.port 8501 \
  --server.headless true > deploy/jetstream2/logs/streamlit.log 2>&1 &
sleep 3
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
echo "Running. From your laptop: ssh -N -L 8501:127.0.0.1:8501 exouser@<instance-ip>  then open http://localhost:8501"
