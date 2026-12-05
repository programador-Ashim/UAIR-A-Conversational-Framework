#!/usr/bin/env bash
# One-time setup on a fresh Jetstream2 GPU instance (Ubuntu 22.04/24.04 featured image, g3.xl flavor).
# Run as the default user (exouser):  bash deploy/jetstream2/install.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

echo "== GPU"; nvidia-smi --query-gpu=name,memory.total --format=csv || { echo "No NVIDIA GPU visible. Use a g3 flavor."; exit 1; }

if ! command -v docker >/dev/null; then
  echo "== Installing Docker (Ubuntu packages)"
  sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2
  sudo usermod -aG docker "$USER"
  echo "Log out and back in (or run 'newgrp docker'), then run this script again."; exit 0
fi

echo "== NVIDIA container toolkit check"
if ! docker run --rm --gpus all ubuntu:24.04 nvidia-smi -L >/dev/null 2>&1; then
  echo "Docker cannot see the GPU. Install nvidia-container-toolkit:"
  echo "  https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html"
  echo "then: sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"; exit 1
fi

if ! command -v ollama >/dev/null; then
  echo "Ollama is not installed. Install it from https://ollama.com/download/linux (read the script first),"
  echo "then run this script again."; exit 1
fi
# Ollama's Linux service listens on 127.0.0.1:11434 by default. Do not set OLLAMA_HOST=0.0.0.0.
# On a shared instance the models folder may belong to the ollama user; then ask the admin to pull them.
ollama pull "${OLLAMA_MODEL:-qwen3:8b}"
[ "${UAIR_NATURAL_MODEL:-qwen3:8b}" = "${OLLAMA_MODEL:-qwen3:8b}" ] || ollama pull "${UAIR_NATURAL_MODEL:-qwen3:8b}"   # rewords answers
if [ "${CLEF_SERVER:-ollama}" = "ollama" ]; then
  ollama list | grep -q "^${CLEF_MODEL:-clef:latest}" || echo "Clef model ${CLEF_MODEL:-clef:latest} is not in Ollama yet; ask the admin to add it, or set CLEF_SERVER=sglang"
fi

echo "== Python environment"
sudo apt-get install -y python3-venv >/dev/null
python3 -m venv .venv
.venv/bin/pip install -q -r ui/requirements.txt

if [ "${CLEF_SERVER:-ollama}" = "sglang" ]; then
  echo "== SGLang image for Clef-flash (weights, about 18-20 GB, download on first start)"
  docker pull "${SGLANG_IMAGE:-lmsysorg/sglang:dev-clef}"
fi

[ -f deploy/jetstream2/.env ] || cp deploy/jetstream2/env.example deploy/jetstream2/.env
echo "Done. Next: bash deploy/jetstream2/start.sh"
