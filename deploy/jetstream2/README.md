# Running UAIR on Jetstream2

This moves the chatbot from our laptops to one Jetstream2 GPU instance:

| Part | Where it runs | Port |
|---|---|---|
| PostgreSQL + pgvector | Docker container `utica_db` | 127.0.0.1:5432 |
| Clef router (`clef:latest`, 27B) | Ollama, same server as Qwen (`/v1/systemone`). Optional: Clef-flash in an SGLang container (`CLEF_SERVER=sglang`) | 127.0.0.1:11434 (SGLang: 30000) |
| Qwen3 8B (tool arguments and answer wording) | Ollama system service (a private Ollama on 11436 only if the service can't use the GPU, see `ollama.sh`) | 127.0.0.1:11434 |
| Streamlit chat | Python virtual environment | 127.0.0.1:8501 |

Every service listens on 127.0.0.1 only. Nothing is reachable from the internet. You open the chat
through an SSH tunnel.

## 1. Pick the instance

- **Flavor: a full A100 with 40 GB** (g3.xl, or g3.lx on the course allocation). Clef (27B, 4-bit) takes
  about 23 GB and Qwen3 8B about 6 GB with an 8k context, so both stay loaded together.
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

The script checks the GPU and that Docker can see it, pulls `qwen3:8b`, checks that Ollama has the
`clef` model, creates `.venv` and copies `env.example` to `.env`. It stops and tells you what is missing: Docker group
membership, the NVIDIA container toolkit or Ollama. Install Ollama from https://ollama.com/download/linux.

## 3. Start and stop

```bash
bash deploy/jetstream2/start.sh     # database -> Clef -> Ollama -> Streamlit
bash deploy/jetstream2/stop.sh      # then shelve the instance
```

On the first run, `start.sh` builds the database with `database/setup.sh` (mock students only).
By default Ollama serves both Clef and Qwen, and `start.sh` points the chat's `CLEF_URL` at the same
Ollama server. The first Clef request after a restart takes about a minute while the model loads;
`ollama.sh start` makes that request for you. With `CLEF_SERVER=sglang`, Clef-flash runs in its own
container instead and starts before Ollama so SGLang can reserve its share of GPU memory
(`SGLANG_MEM_FRACTION`). Logs are in `deploy/jetstream2/logs/`.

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
| `CLEF_SERVER` | `ollama` | `ollama` = Ollama serves `CLEF_MODEL` (`clef:latest`). `sglang` = Clef-flash container on port 30000. |
| `SGLANG_MEM_FRACTION` | `0.6` | `CLEF_SERVER=sglang` only: share of GPU memory SGLang reserves. |
| `OLLAMA_MODEL` | `qwen3:8b` | Any Ollama model with tool calling. |
| `UAIR_NATURAL_MODEL` | `qwen3:8b` | Model that rewords answers. Must answer without showing reasoning. |
| `OLLAMA_PRIVATE` | `auto` | `auto` = private GPU Ollama only when the service can't use the GPU. `1` = always. `0` = never. |

Never commit `.env`. It is in `.gitignore`.

### Qwen must run on the GPU

On the course instance the system Ollama service now uses the GPU (its `ollama` user was added to
`vglusers`). It keeps up to two models loaded for good (`OLLAMA_KEEP_ALIVE=-1`,
`OLLAMA_MAX_LOADED_MODELS=2`), so qwen3:8b and Clef stay on the GPU (about 34.5 GB of 40 GB) and
answer without a load delay. `ollama.sh start` only preloads them there, and `ollama.sh stop` leaves
them loaded. Don't load a third model on the service: it would push one of them out.

On other instances the service can run on the CPU without any error when its `ollama` user is not in
the group that owns `/dev/nvidia0`. That made Qwen about 11 times slower (13.5 vs 148 tokens per second).
`start.sh` checks this through `ollama.sh`. If the service can't use the GPU, it starts a private
Ollama as your own user on `127.0.0.1:11436`. It reads the same downloaded models and points the chat
at it. `start.sh` prints where Qwen loaded. Check it any time with:

```bash
bash deploy/jetstream2/ollama.sh status
```

The real fix needs sudo: `sudo usermod -aG vglusers ollama && sudo systemctl restart ollama`
(already done on the course instance).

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

Results on the course instance (A100 40 GB, December 5, 2026, 40 labeled questions):

| Setup | Right tool | Median answer time | Slowest |
|---|---|---|---|
| Clef alone (tool choice only) | 40/40 picked; 38/40 above the 0.6 cutoff | 0.7 s | 1.2 s |
| Clef + `qwen3:8b` (default) | 40/40 | 1.7 s | 6 s |
| Clef + `qwen3:4b` / `qwen3:4b-instruct` | 40/40 | 2.4 s | 17 s |
| `qwen3:8b` alone (`UAIR_ROUTER=qwen`) | 38/40 | 1.4 s | 2.4 s |
| `qwen3:4b` alone | 40/40 | 3.7 s | 20 s |

With Clef, `qwen3:8b` also had its reworded answer accepted by the grounding check for 32 of 33 answers
that went to rewording (the 4B setup: 31 of 32), so it replaces both 4B models.

Results go to `ai_agent/eval/results/<timestamp>/`. Compare `accuracy` and `median_ms`. If Clef does
worse on some question types, adjust the option descriptions in `ai_agent/clef_router.py` or raise
`CLEF_MIN_CONFIDENCE`.
