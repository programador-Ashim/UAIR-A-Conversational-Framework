# Utica CS Course Chatbot: User Interface

Student chat and admin dashboard (Streamlit), built on the team database in `../database`.
Owner: Shaurav Parajuli (UI development and case studies).

## Run it
1. Start the database first (once): see `database/README.md`, or from the repo root `bash database/setup.sh`
2. Install and start the UI:

```
cd ui
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows, if `python` is not found, use `py` instead. Run from inside `ui/` so the Utica theme in `ui/.streamlit/` is used.

| Page | URL | Sign in |
|---|---|---|
| Student chat | http://localhost:8501 | any mock Banner ID, e.g. `MOCK0003` (list on the sign-in page) |
| Admin dashboard | http://localhost:8501/admin | `admin` / `admin` (prototype; change in `.streamlit/secrets.toml`) |

Database connection defaults match `database/docker-compose.yml` (localhost:5432, postgres / utica, database utica).
To change them, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (this file is git-ignored).

## Privacy rules (built in)
- Chats live only in the browser session (`st.session_state`). They are never written to a file or the database.
- Sign-out deletes the whole conversation; signing back in starts empty.
- The admin dashboard is not linked from student pages, is behind its own login, and cannot see chats (they are not stored).
- Student tools are bound to the signed-in Banner ID (`tools.login()`), so the chat cannot read another student's record.
- Prototype sign-in uses the Banner ID only (mock students). A real version needs university single sign-on.

## How the parts connect

```
views/chat.py  ->  agent_bridge.get_answer(question, history, t)  ->  database/tools.py  ->  PostgreSQL
                    (t = tools.login(banner_id), already bound to the student)
```

| File | What it does |
|---|---|
| `app.py` | routes: `/` sign-in or chat, `/admin` dashboard (hidden navigation) |
| `views/login.py` | Banner ID sign-in, mock student list |
| `views/chat.py` | chat, student card (credits, standing, program), sources, confidence, adviser notices, follow-ups |
| `views/admin.py` | admin sign-in, read-only dashboard: counts, charts, course and section browser, data checks |
| `agent_bridge.py` | **the one function the agent team replaces** (`get_answer`); for now a rule-based stand-in that calls the database tools |
| `db.py` | the only file that connects to PostgreSQL; imports `database/tools.py` |
| `theme.py`, `.streamlit/config.toml` | Utica look: orange #E55200, Roboto Slab headings, top bar |

## For the LLM / agent team
Replace the body of `get_answer()` in `agent_bridge.py`. Keep the inputs (`question`, `history`, `t`) and return the same dict:
`text`, `sources` (title, kind), `confidence` (high / medium / low), `needs_advisor`, `advisor_note`, `follow_ups`, `tools_used`.
The chat screen shows every field, so nothing else in the UI needs to change. Rules from `database/TOOLS.md` still apply
(facts only, policy quotes only from `search_policy`, "no section listed" is not "not offered").

## Logo
Optional: save the official logo as `ui/assets/utica-logo.svg` (see `assets/README.md`); otherwise a text wordmark is shown.
