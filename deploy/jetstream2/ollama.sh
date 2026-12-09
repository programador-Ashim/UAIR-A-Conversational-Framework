#!/usr/bin/env bash
# Start or stop the Ollama server the chat uses, making sure Qwen runs on the GPU.
#   bash deploy/jetstream2/ollama.sh start   # prints the chat URL (OLLAMA_URL) as its last line
#   bash deploy/jetstream2/ollama.sh stop
#   bash deploy/jetstream2/ollama.sh status
#
# On the course instance the system service (127.0.0.1:11434) uses the GPU and keeps its models loaded
# for good (OLLAMA_KEEP_ALIVE=-1, two models at once), so "start" only preloads qwen3:8b and Clef there
# and "stop" leaves them loaded for everyone.
#
# Why the private server exists: on some instances the system Ollama service cannot open the GPU. Its "ollama" user is not
# in the group that owns /dev/nvidia0 (vglusers on the shared course instance), so it silently runs
# on the CPU, about 10x slower. Fixing that needs sudo:
#   sudo usermod -aG <that group> ollama && sudo systemctl restart ollama
# Without sudo, this script starts a private Ollama as your own user on 127.0.0.1:11436 that reads
# the same downloaded models. Nothing is exposed outside the machine.
#
# OLLAMA_PRIVATE=auto (default) picks for you; 1 always uses the private server; 0 never does.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p logs
PIDFILE=logs/ollama.pid
MODEL=${OLLAMA_MODEL:-qwen3:8b}
NATURAL=${UAIR_NATURAL_MODEL:-qwen3:8b}            # qwen3:8b can turn reasoning off, so one model does both jobs
CLEF=${CLEF_MODEL:-clef:latest}
PORT=${OLLAMA_PRIVATE_PORT:-11436}
SYSTEM_BASE=http://127.0.0.1:11434
PRIVATE_BASE=http://127.0.0.1:$PORT
say() { echo "$@" >&2; }

# Can the system service's user open the GPU device?
service_can_use_gpu() {
  [ -e /dev/nvidia0 ] || return 0                     # no GPU here: nothing to fix
  id ollama >/dev/null 2>&1 || return 0               # no system service user
  local group; group=$(stat -c %G /dev/nvidia0)
  [ "$(stat -c %a /dev/nvidia0 | cut -c3)" -ge 6 ] && return 0   # world read/write
  id -nG ollama | tr ' ' '\n' | grep -qx "$group"
}

# Model folder the system service uses, so the private server does not download Qwen again.
models_dir() {
  [ -n "${OLLAMA_MODELS:-}" ] && { echo "$OLLAMA_MODELS"; return; }
  local d; d=$(systemctl show ollama -p Environment 2>/dev/null | tr ' ' '\n' | sed -n 's/^OLLAMA_MODELS=//p')
  if [ -n "$d" ] && [ -r "$d" ]; then echo "$d"
  elif [ -r /usr/share/ollama/.ollama/models ]; then echo /usr/share/ollama/.ollama/models
  else echo "$HOME/.ollama/models"; fi
}

private_running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

use_private() {
  case "${OLLAMA_PRIVATE:-auto}" in
    1|yes|true) return 0 ;;
    0|no|false) return 1 ;;
    *) ! service_can_use_gpu ;;
  esac
}

wait_up() { for _ in $(seq 60); do curl -sf "$1/api/tags" >/dev/null && return 0; sleep 1; done; return 1; }

# Load the models and report whether Qwen landed on the GPU. Clef is loaded too when UAIR_ROUTER=clef
# and Clef is served by Ollama (CLEF_SERVER=ollama, the default).
warm() {
  # The system service keeps models loaded for good; the private server unloads them after 30 minutes.
  local keep='"30m"'; [ "$1" = "$SYSTEM_BASE" ] && keep=-1
  # Clef only answers decision requests, so it is loaded with a tiny one.
  [ "${UAIR_ROUTER:-}" = "clef" ] && [ "${CLEF_SERVER:-ollama}" = "ollama" ] && curl -s "$1/v1/systemone" -d "{\"model\":\"$CLEF\",\"keep_alive\":$keep,\"state\":{\"q\":\"hi\"},\"questions\":{\"t\":{\"type\":\"choice\",\"instructions\":\"Pick one.\",\"criteria\":{\"a\":\"a\",\"b\":\"b\"}}}}" >/dev/null
  [ "${UAIR_NATURAL:-1}" = "0" ] || [ "$NATURAL" = "$MODEL" ] || curl -s "$1/api/generate" -d "{\"model\":\"$NATURAL\",\"keep_alive\":$keep}" >/dev/null
  curl -s "$1/api/generate" -d "{\"model\":\"$MODEL\",\"keep_alive\":$keep}" >/dev/null
  local where; where=$(curl -s "$1/api/ps" | python3 -c "
import json, sys
for m in json.load(sys.stdin).get('models', []):
    size, vram = m.get('size', 0), m.get('size_vram', 0)
    print('GPU' if size and vram >= size else ('CPU' if not vram else f'{100*vram//size}% GPU'))
    break")
  say "Qwen ($MODEL) loaded on: ${where:-unknown}"
  [ "$where" = "CPU" ] && say "WARNING: running on the CPU. Try OLLAMA_PRIVATE=1, or ask an admin to fix the service (see the top of this script)."
}

start() {
  local base
  if use_private; then
    base=$PRIVATE_BASE
    if ! private_running; then
      local dir; dir=$(models_dir)
      say "Starting a private Ollama on 127.0.0.1:$PORT (models: $dir); the system service cannot use the GPU"
      # One request at a time and an 8k context keep each model small, so Qwen and Clef fit on the GPU together.
      OLLAMA_HOST=127.0.0.1:$PORT OLLAMA_MODELS="$dir" OLLAMA_NUM_PARALLEL=${OLLAMA_NUM_PARALLEL:-1} \
        OLLAMA_MAX_LOADED_MODELS=${OLLAMA_MAX_LOADED_MODELS:-3} OLLAMA_KEEP_ALIVE=${OLLAMA_KEEP_ALIVE:-30m} \
        OLLAMA_CONTEXT_LENGTH=${OLLAMA_CONTEXT_LENGTH:-8192} nohup ollama serve > logs/ollama.log 2>&1 &
      echo $! > "$PIDFILE"
    fi
  else
    base=$SYSTEM_BASE
    curl -sf "$base/api/tags" >/dev/null || sudo systemctl start ollama
  fi
  wait_up "$base" || { say "Ollama did not start; see deploy/jetstream2/logs/ollama.log"; exit 1; }
  warm "$base"
  echo "$base/api/chat"
}

stop() {
  if private_running; then
    kill "$(cat "$PIDFILE")" && say "Private Ollama stopped"
  else
    # The system service is shared and meant to keep its models loaded, so nothing is unloaded there.
    say "Nothing to stop: the chat uses the system Ollama service, which keeps its models loaded"
  fi
  rm -f "$PIDFILE"
}

status() {
  if service_can_use_gpu; then say "System Ollama service can use the GPU"; else say "System Ollama service CANNOT use the GPU"; fi
  if private_running; then say "Private Ollama running (pid $(cat "$PIDFILE")) on 127.0.0.1:$PORT"; else say "Private Ollama not running"; fi
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  *) say "usage: $0 start|stop|status"; exit 2 ;;
esac
