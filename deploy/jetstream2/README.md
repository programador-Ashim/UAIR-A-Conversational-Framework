# Running UAIR on Jetstream2

This moves the chatbot from our laptops to one Jetstream2 GPU instance:

| Part | Where it runs | Port |
|---|---|---|
| PostgreSQL + pgvector | Docker container `utica_db` | 127.0.0.1:5432 |
| Clef-flash router (optional) | Docker container `uair_clef` (SGLang) | 127.0.0.1:30000 |
| Qwen3 4B | Ollama system service, or a private Ollama if the service can't use the GPU (`ollama.sh`) | 127.0.0.1:11434 or 127.0.0.1:11436 |
| Streamlit chat | Python virtual environment | 127.0.0.1:8501 |

Every service listens on 127.0.0.1 only. Nothing is reachable from the internet. You open the chat
through an SSH tunnel.

## 1. Pick the instance

- **Flavor: g3.xl** (one A100 with 40 GB, 64 SU per hour). Clef-flash in bf16 needs about 18-20 GB and
  Qwen3 4B about 4 GB. They fit together with room left for the KV cache.
- g3.large (20 GB) is enough for Qwen alone (`UAIR_ROUTER=qwen`), but not for Clef and Qwen together.
- Your ACCESS allocation must include **Jetstream2 GPU**. Without it the g3 flavors do not appear.
- Image: the latest Ubuntu 24.04 featured image. Root disk: at least 80 GB (Docker images and model weights).
- **Shelve the instance whenever no one is using it.** An active instance uses SUs even when idle.
  For example, 40 hours of testing on a g3.xl is about 2,560 SU.

## 2. One-time setup on the instance

```bash
git clone https://github.com/programador-Ashim/UAIR-A-Conversational-Framework.git UAIR
cd UAIR && git checkout suman/clef-router-jetstream
bash deploy/jetstream2/install.sh
```

The script checks the GPU and that Docker can see it, pulls `qwen3:4b`, creates `.venv`, pulls the
SGLang image and copies `env.example` to `.env`. It stops and tells you what is missing: Docker group
membership, the NVIDIA container toolkit or Ollama. Install Ollama from https://ollama.com/download/linux.

## 3. Start and stop

```bash
bash deploy/jetstream2/start.sh     # database -> Clef -> Ollama -> Streamlit
bash deploy/jetstream2/stop.sh      # then shelve the instance
```

On the first run, `start.sh` builds the database with `database/setup.sh` (mock students only).
Clef starts before Ollama so that SGLang can reserve its share of GPU memory (`SGLANG_MEM_FRACTION`,
default 0.6) and leave the rest for Qwen. Logs are in `deploy/jetstream2/logs/` and in
`docker logs uair_clef`.

From your laptop:

```bash
ssh -N -L 8501:127.0.0.1:8501 exouser@<instance-ip>
```

Then open http://localhost:8501.

## 4. Settings (`deploy/jetstream2/.env`)

| Variable | Default | Meaning |
|---|---|---|
| `UAIR_ROUTER` | `clef` | `clef` = Clef-flash picks the tool first. `qwen` = old behavior. |
| `CLEF_MIN_CONFIDENCE` | `0.6` | Below this, Clef's choice is ignored and Qwen chooses. |
| `SGLANG_MEM_FRACTION` | `0.6` | Share of GPU memory SGLang reserves. |
| `OLLAMA_MODEL` | `qwen3:4b` | Any Ollama model with tool calling. |
| `OLLAMA_PRIVATE` | `auto` | `auto` = private GPU Ollama only when the service can't use the GPU. `1` = always. `0` = never. |

Never commit `.env`. It is in `.gitignore`.

### Qwen must run on the GPU

On some instances, including the shared course instance, the system Ollama service runs on the CPU
without any error. Its `ollama` user is not in the group that owns `/dev/nvidia0` (`vglusers`), so it
can't open the GPU. On the course instance that made Qwen about 11 times slower (13.5 vs 148 tokens per second).

`start.sh` checks this through `ollama.sh`. If the service can't use the GPU, it starts a private
Ollama as your own user on `127.0.0.1:11436`. It reads the same downloaded models and points the chat
at it. `start.sh` prints where Qwen loaded. Check it any time with:

```bash
bash deploy/jetstream2/ollama.sh status
```

The real fix needs sudo, so ask the instance admin to run:
`sudo usermod -aG vglusers ollama && sudo systemctl restart ollama`.

## 5. Security notes

- Docker bypasses `ufw`. That is why `db.localhost.yml` changes the database port from `5432:5432`
  to `127.0.0.1:5432:5432`, and why `start.sh` publishes Clef on `127.0.0.1:30000`.
- Keep Ollama on `127.0.0.1` (`11434` for the service, `11436` for the private one). Never set `OLLAMA_HOST=0.0.0.0`.
- The database password `utica` is fine for mock data on localhost only. Change it before any real data is used.
- Only mock students (MOCK0001-MOCK0010) are loaded. Real student records must never be put on the instance.

## 6. Check that the router helps

```bash
source .venv/bin/activate
python -m ai_agent.eval.compare_routing            # Qwen alone vs Qwen + Clef, 40 labeled questions
python -m ai_agent.eval.compare_routing --clef-only  # router only, a few seconds
```

Results go to `ai_agent/eval/results/<timestamp>/`. Compare `accuracy` and `median_ms`. If Clef does
worse on some question types, adjust the option descriptions in `ai_agent/clef_router.py` or raise
`CLEF_MIN_CONFIDENCE`.
