# UAIR Qwen3 PostgreSQL agent

This folder plugs into the existing database team's `database/tools.py`. It never writes SQL and never takes a Banner ID from a model tool call.

## Windows PowerShell setup (from repository root)

1. Install Docker Desktop, Python 3 and Ollama; make sure Docker and Ollama are running.
2. `docker compose -f database/docker-compose.yml up -d`
3. `py -m venv .venv`
4. `.\.venv\Scripts\Activate.ps1`
5. `python -m pip install -r agent/requirements.txt`
6. Configure connection for *this PowerShell session*:

   ```powershell
   $env:PGHOST="127.0.0.1"
   $env:PGPORT="5433"
   $env:PGUSER="postgres"
   $env:PGPASSWORD="utica"
   $env:PGDATABASE="utica"
   $env:OLLAMA_MODEL="qwen3:4b"
   ```

7. From repository root, run `& .\agent\setup_db_windows.ps1` **ONLY for your throwaway local mock database**. It explicitly warns and asks before rebuilding the schema (existing local database contents can be erased). Alternatively follow `database/setup.sh` using Git Bash. Confirm `ALL CHECKS PASSED`. Do not just run `load.py --mock` on an empty DB: schema and views must be created.
8. `ollama pull qwen3:4b`
9. In repository root: `cd database; python demo_tools.py; cd ..`
10. Public test: `python -m agent.agent`
11. Mock-student test: `python -m agent.agent --banner-id MOCK0003`
12. Test package: `python -m unittest discover -s agent/tests -v`

All these commands are local. Never commit credentials or real student records. The default Docker Compose password in this school demo is publicly documented and is **not suitable for a real deployment**.

## Streamlit integration contract

```python
from agent.agent import ask
result = ask("What are my completed courses?", "MOCK0003")
print(result["answer"])
print(result["courses"])
print(result["tools_used"])
print(result["data_note"])
```

Shaurav should use only a server-validated, authenticated student identity. The `banner_id` argument exists for mock testing and is **not authentication**. Do not expose raw `banner_id` as a user-editable parameter or accept other students' IDs from conversation messages.

## Other notes

- One public function: `ask(question, banner_id=None)` returns `answer`, `courses`, `tools_used`, `data_note`.
- Public questions work with `general_tools()`. Logged-in mock students use `login()` to receive student-bound tools.
- The tool definitions match the 11 documented database tools. Ollama's `/api/chat` tool calling selects calls; Python validates the name and arguments and executes the selected DB tool.
- Course lists and answer text depend on database content. Do not trust a model's answer without comparing with its `tools_used` and actual data. The system prompt helps reduce hallucinations but does not mathematically guarantee truth.
- For date lookups, supply `term`, `calendar`, and `part_of_term` (default ground full term is `1`), consistent with TOOLS.md.
- This implementation caps tool rounds and truncates very large tool outputs; for long transcripts/program requirements, consider deterministic formatting for full coverage.
- Runtime scores from the old CSV question-classification benchmark do **not** measure end-to-end correctness of this new tool-calling agent. Re-run tests against the PostgreSQL mock data before reporting new accuracy.

## Clean-response update (Emmanuel and Suman)

The updated `agent.py` keeps the same public `ask(question, banner_id=None)`
response contract with **exactly** `answer`, `courses`, `tools_used`, and
`data_note`. It is a drop-in replacement for the earlier UAIR agent.

- Ollama requests set `think: false`; the response handler also rejects
  reasoning-style final content, including `<think>` sections. A deterministic
  evidence fallback is used rather than displaying internal deliberation.
- `get_my_courses` responses are now formatted directly from returned rows,
  not from a free-form LLM explanation. The returned `courses` field contains
  only codes for the requested status. When students ask for completed courses,
  in-progress records are excluded even if the tool returns mixed statuses.
- For a completed/in-progress transcript question, the status argument is
  enforced server-side on `get_my_courses`. If Qwen produces no tool call,
  a student-bound transcript lookup is used (mock student context required).
- Credit values in transcript responses are labelled as *credits listed for
  these records*, not verified earned credits or graduation eligibility.
- No PostgreSQL database files are changed.

### Existing Windows installation (port 5433)

You already deployed the team's Docker database and completed the checks.
Do **not** rebuild or wipe your database to install this update.

From the repository root (PowerShell), with the existing virtual environment:

```powershell
$env:PGHOST="127.0.0.1"
$env:PGPORT="5433"
$env:PGUSER="postgres"
$env:PGPASSWORD="utica"
$env:PGDATABASE="utica"
$env:OLLAMA_MODEL="qwen3:4b"
python -m unittest discover -s agent/tests -v
python -m agent.agent --banner-id MOCK0003
```

At `Student>` ask `What courses have I completed?` and check that only
`status=completed` courses appear and there is no reasoning preamble. Then
try `What courses am I currently taking?` and a general course question.

**Security**: the MOCK login is not real authentication. Before production,
the frontend must supply an identity verified server-side, and authorization,
secrets handling, student privacy, data auditing, and a full end-to-end test
suite must be completed. These improvements are production-oriented, not a
claim of production security or independent factual validation.


# Ai Agent — UAIR Academic Assistant

This component connects the existing UAIR PostgreSQL database to a local Qwen3:4b model through Ollama. The Streamlit frontend calls `ask()`; the agent selects approved tools from `database/tools.py` and returns a grounded response. No database or UI files are replaced.

## 1. Repository layout

```text
UAIR-A-Conversational-Framework/
├── database/          # Existing database and tools.py
├── docs/
├── ui/                # Existing Streamlit frontend
└── ai_agent/
    ├── agent.py
    ├── __init__.py
    ├── system_prompt.txt
    ├── requirements.txt
    ├── .gitignore
    └── README.md
```

Keep `ai_agent` next to `database`, not inside it. All commands below start in the repository root unless stated otherwise.

## 2. Install prerequisites (Windows PowerShell)

Install Python 3.10 or newer, Ollama (https://ollama.com/download), and Docker Desktop if using the team's local Docker database. Start Docker Desktop and Ollama. If using a shared PostgreSQL server, Docker is not needed locally.

Create a virtual environment and install the Python dependency:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r "ai_agent/requirements.txt"
```

The requirements file installs `psycopg2-binary`, the PostgreSQL driver. The agent uses Python's standard library to call Ollama, so no Ollama Python package or API key is needed. Install the UI team's own requirements separately in the same environment; if Streamlit is not already installed, run `python -m pip install streamlit`.

Download and verify the model:

```powershell
ollama pull qwen3:4b
ollama list
```

If Ollama is not already running, run `ollama serve` in a separate terminal. Leave it running. Do not start a second server if Ollama is already listening on port 11434.

## 3. Connect to the existing database

The agent locates `database/tools.py` relative to its own file. That module opens PostgreSQL connections using the environment variables below. GitHub stores code, not a running database.

For the original team's local Docker configuration, set these variables in the PowerShell session that will launch the agent or UI:

```powershell
$env:PGHOST="127.0.0.1"
$env:PGPORT="5432"
$env:PGUSER="postgres"
$env:PGPASSWORD="utica"
$env:PGDATABASE="utica"
$env:OLLAMA_MODEL="qwen3:4b"
$env:OLLAMA_URL="http://127.0.0.1:11434/api/chat"
```

The password above is the team's documented local demo password only. Never commit real credentials. If your local database uses host port 5433, change PGPORT to 5433. For a shared database, obtain the correct host, port and authorized credentials from the database maintainer.

If your existing local database is stopped, start it:

```powershell
docker compose -f database/docker-compose.yml up -d
docker compose -f database/docker-compose.yml ps
```

Starting Docker alone does not populate a new database. For a **brand-new disposable local database only**, follow `database/README.md` and the team's `database/setup.sh` using Git Bash with Python and psycopg2 available. The setup script rebuilds the schema, loads CSV and mock student data, creates views and runs checks. **Never run it against an existing database you want to preserve.** Ask the database maintainer if uncertain.

Verify the existing database:

```powershell
python -c "import sys; sys.path.insert(0, 'database'); from tools import connect; c=connect(); print('PostgreSQL connected'); c.close()"
python database/demo_tools.py
```

## 4. Run the agent independently

```powershell
python "ai_agent/agent.py"
```

At the `Student>` prompt, try `What are the prerequisites for CSC 322?` and check the answer against the database. Type `quit` to exit.

For mock student testing (requires mock data loaded):

```powershell
python "ai_agent/agent.py" --banner-id MOCK0003
```

Try `What courses have I completed?` and `What courses am I currently taking?`. Verify the returned records against the database.

## 5. Connect the Streamlit UI

Because the folder name contains a space, `from ai_agent.agent import ask` is not valid Python. Use a path-based import instead. Add the following to the existing Streamlit script (assuming it is directly inside `ui/`, or a subfolder of the repository):

```python
from pathlib import Path
import importlib.util

# Locate the repository root even if the working directory changes.
ROOT = next(p for p in Path(__file__).resolve().parents
            if (p / "ai_agent" / "agent.py").is_file()
            and (p / "database" / "tools.py").is_file())

spec = importlib.util.spec_from_file_location(
    "uair_ai_agent", ROOT / "ai_agent" / "agent.py"
)
uair_agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uair_agent)
ask = uair_agent.ask
```

Configure the database and Ollama environment variables **before** launching the UI; the model settings are read when the module loads. The UI can then call:

```python
result = ask("What are the prerequisites for CSC 322?")
print(result["answer"])
```

Example minimal Streamlit chat handler (integrate into the existing UI rather than replacing it):

```python
import streamlit as st

if "messages" not in st.session_state:
    st.session_state.messages = []
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

question = st.chat_input("Ask an academic question")
if question:
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Retrieving academic information..."):
            result = ask(question)
        st.markdown(result["answer"])
    st.session_state.messages.append({"role": "assistant", "content": result["answer"]})
```

For personalized queries, call `ask(question, banner_id=verified_banner_id)` only after the server has authenticated and authorized that student. For local mock demonstrations, `ask(question, banner_id="MOCK0003")` is supported. A mock ID is not authentication. Never accept a Banner ID from chat or an unverified input field for real student records. Clear chat history on identity changes. Do not send real student records without university authorization.

### Agent interface

`ask(question, banner_id=None)` returns a dictionary:

| Key | Meaning |
| --- | --- |
| `answer` | User-facing answer |
| `courses` | Relevant course codes |
| `tools_used` | Database tools called |
| `data_note` | Additional data notes |
| `details` | Only when the answer was reworded: the exact database result (template) it was checked against |

The UI should render `answer` and can optionally display the other fields. The agent does not require the frontend to execute SQL. The example stores chat history for display; each `ask` call receives only the current question, not the entire conversation.

Launch the existing UI from the same configured PowerShell session. For example, if the entry point is `ui/app.py`:

```powershell
python -m streamlit run ui/app.py
```

Use the actual entry-point filename documented by the UI teammate if different.

## 6. Troubleshooting

| Problem | Check |
| --- | --- |
| `No module named psycopg2` | Activate the virtual environment and reinstall requirements. |
| Connection refused to PostgreSQL | Check the database is running and PGHOST/PGPORT match the server. |
| Password authentication failed | Check credentials with the database maintainer. |
| Missing tables or mock student | Verify the schema and data are loaded; do not rebuild an existing database blindly. |
| Ollama connection refused | Start Ollama and check OLLAMA_URL. |
| Model not found | Run `ollama pull qwen3:4b`. |
| Cannot import agent | Use the path-based import above and keep the repository layout intact. |

## 7. GitHub contribution

Create your own branch from the latest main branch and copy only the `ai_agent` directory into it. Stage and inspect your changes:

```powershell
git add -- "ai_agent/"
git diff --cached --stat
git commit -m "Add ai_agent and integration documentation"
git push -u origin ai-agent
```

Use your actual branch name if different. Open a pull request targeting `main`. Do not commit `.venv`, `.env`, credentials, database copies or private student records. Tests and the separate Windows database rebuild script are intentionally excluded from this minimal package.

## Verification status

The folder layout and Python syntax were checked during packaging. The agent's retrieval logic is unchanged. A live PostgreSQL/Ollama integration run and the existing team's Streamlit integration still need to be verified on a configured machine. Compare retrieved answers with database records before reporting accuracy.

## Natural answers, greetings and off-topic questions

- **Greetings, thanks, "what can you do":** Python answers these directly (`_small_talk`). There's no
  database or Qwen call, so "hi" never opens a student's record.
- **Off-topic questions** (pizza, weather, jokes): Qwen is offered one extra option, `not_about_academics`.
  Choosing it returns a short "outside what I can help with" reply, with no database lookup.
- **Natural answers:**
  - Python still formats every tool result into a verified template.
  - A second, non-thinking model (`UAIR_NATURAL_MODEL`, default `qwen3:4b-instruct`, Apache-2.0) rewords
    that template into a short, friendly reply.
  - Python then checks the reply: every course code, number, email, month, weekday and "Professor X" in it
    must be in the template. Otherwise, or if the reply shows reasoning, the template is shown instead.
  - Before rewording, ISO dates are spelled out in words (e.g. 2026-11-02 becomes Monday, November 2, 2026).
  - The template is returned as `details`, and the UI shows it under Sources.
  - Degree audits (`get_my_requirements`) are not reworded: their mix of all-required, choose-one and
    concentration rules is easy for a 4B model to misstate.
  - Policy answers get their catalog source added by Python.
- **Why a second model:** `qwen3:4b` is the thinking-only 2507 release. It writes its reasoning before
  every answer and ignores `think:false`, so it can't give a short reply quickly.
- **Setup:** pull the second model once with `ollama pull qwen3:4b-instruct`. To turn rewording off, set
  `UAIR_NATURAL=0`. If the model is missing, answers fall back to the template.
- Tests: `ai_agent/tests/test_natural.py`.

## Optional: Clef-flash router (UAIR_ROUTER=clef)

`ai_agent/clef_router.py` asks Cloudflare's open-source Clef-flash decision model (Apache-2.0, served with
SGLang) which tool answers the question before Qwen3 runs. The router is off unless `UAIR_ROUTER=clef`.
- confident out of scope: polite reply, no database or Qwen call
- confident personal question with nobody signed in: ask the student to log in
- confident tool: Qwen3 sees only that tool and fills in its arguments (tools with no arguments run directly)
- unsure (below `CLEF_MIN_CONFIDENCE`, default 0.6), unreachable or off: unchanged, Qwen3 chooses among all tools

`ask()` still returns the same four keys. `data_note` gains a line saying what the router did.
Tests: `ai_agent/tests/test_clef_router.py`. Accuracy comparison: `python -m ai_agent.eval.compare_routing`.
Hosting on Jetstream2: `deploy/jetstream2/README.md`.
