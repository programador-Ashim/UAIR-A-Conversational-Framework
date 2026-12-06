# UAIR Academic Assistant: User Interface

Student chat and admin dashboard (Streamlit). Answers come from the Qwen3 agent in `../ai_agent` (Emmanuel and Suman),
which uses the team database tools in `../database` (Ashim and Aryan).
Owner: Shaurav Parajuli (UI development and case studies).

## Run it
1. **Database** running and loaded (once): see `database/README.md`, or `bash database/setup.sh`
   (Windows without Docker: install PostgreSQL 16 with password `utica`, then run `01_schema.sql`, `load.py --mock`, `02_views.sql`, `checks.py`).
2. **Ollama** running with the models: `ollama pull qwen3:4b` and `ollama pull qwen3:4b-instruct` (once; the
   second one rewords answers naturally), then keep the Ollama app open.
   Skip this to use the rule-based backup engine only.
3. **UI**:

```
cd ui
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows, if `python` is not found, use `py` instead. Run from inside `ui/` so the Utica theme in `ui/.streamlit/` is used.

| Page | URL | Sign in |
|---|---|---|
| Student chat | http://localhost:8501 | a Banner ID from the `students` table (the loaded data set has `MOCK0001` to `MOCK0010`) |
| Admin dashboard | http://localhost:8501/admin | username and password from `.streamlit/secrets.toml` (`admin` / `admin` if no file is set) |

Database connection defaults match `database/docker-compose.yml` (localhost:5432, postgres / utica, database utica).
If your database uses another port (e.g. Docker on 5433), set it before starting: `$env:PGPORT="5433"` (PowerShell).

## Answer engines

| Engine | When it answers | Needs |
|---|---|---|
| **Qwen3 agent** (`ai_agent/agent.py`, `ask()`) | default, when Ollama is running and the model is pulled | Ollama + `qwen3:4b` |
| **Rule-based backup** (`ui/rules_engine.py`) | Ollama not running, or the agent could not find a database tool for the question | nothing extra |

Every answer shows which engine produced it, the database tools used and the agent's data note.
Choose the engine with `UAIR_ENGINE` before starting the UI: `auto` (default), `agent` (Qwen3 only) or `rules` (backup only).
Example (PowerShell): `$env:UAIR_ENGINE="rules"`. The model and Ollama address come from `OLLAMA_MODEL` and `OLLAMA_URL`.
The admin dashboard (Data checks tab) shows which engine is active.

## Degree progress and highlighting
- **Degree progress** (top of the chat and sidebar): one bar split into earned, in-progress and remaining credits, then a
  progress bar per requirement group (major, concentration or track, electives) with each course shown as a coloured chip.
  General Education is left out of the percentages because the database lists only the Gen Ed courses already taken.
- **Highlighting in answers:** course codes are coloured by the student's own status and status words are coloured the same way:
  green = completed, orange = in progress, red = not passed, gray = not taken.
- **Summary line:** when an answer mentions two or more courses, a line under it counts them by status.

## Privacy rules (built in)
- Chats live only in the browser session (`st.session_state`). They are never written to a file or the database.
- Sign-out deletes the whole conversation; signing back in starts empty.
- The admin dashboard is not linked from student pages, is behind its own login, and cannot see chats (they are not stored).
- Student tools are bound to the signed-in Banner ID (`tools.login()`), so the chat cannot read another student's record.
- Sign-in uses the Banner ID only. Connecting university single sign-on is the next step before real student data is used.

## How the parts connect

```
views/chat.py -> agent_bridge.get_answer(question, history, t)
                   |-> ai_agent/agent.py  ask(question, banner_id)  -> Qwen3 (Ollama) picks a tool -> database/tools.py -> PostgreSQL
                   |-> ui/rules_engine.py (backup)                   ----------------------------> database/tools.py -> PostgreSQL
```

The Banner ID passed to the agent is the signed-in session's ID (`t.banner_id`), never text typed in the chat.
The agent answers one question at a time, so the bridge rewrites short follow-ups ("what about CSC 425?") using the previous question.

| File | What it does |
|---|---|
| `app.py` | routes: `/` sign-in or chat, `/admin` dashboard (hidden navigation) |
| `views/login.py` | Banner ID sign-in |
| `views/chat.py` | chat, student card, degree progress panel, highlighted answers with a summary line, engine badge, sources, confidence, adviser notices, follow-ups |
| `views/admin.py` | admin sign-in, read-only dashboard: counts, charts, course and section browser, data quality, engine status |
| `agent_bridge.py` | loads `ai_agent/agent.py`, picks the engine, converts the agent result for the chat screen |
| `rules_engine.py` | rule-based backup engine that calls the database tools directly |
| `progress.py` | degree progress bar, requirement progress with course chips, answer highlighting and summary line |
| `db.py` | the only UI file that connects to PostgreSQL; imports `database/tools.py` |
| `theme.py`, `.streamlit/config.toml` | Utica look: orange #E55200, Roboto Slab headings, top bar |

## Logo
Optional: save the official logo as `ui/assets/utica-logo.svg` (see `assets/README.md`); otherwise a text wordmark is shown.
