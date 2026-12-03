"""Connects the chat screen to the answer engines.

Main engine:   Qwen3 agent by Emmanuel and Suman  (ai_agent/agent.py -> ask(question, banner_id))
Backup engine: rule-based engine                  (ui/rules_engine.py)

The chat calls one function:  get_answer(question, history, t) -> dict
  t = database.tools.AdvisorTools bound to the signed-in student (t.banner_id is the identity passed to the agent).
Returned dict: text, sources, confidence, needs_advisor, advisor_note, follow_ups, tools_used, engine, data_note,
details (the exact database result when the agent reworded it into a natural reply, else "").

Choose the engine with the environment variable UAIR_ENGINE:
  auto   (default) Qwen3 agent when Ollama is running and the model is pulled, otherwise the backup engine
  agent  always the Qwen3 agent (shows the agent's own error if Ollama is down)
  rules  always the backup engine (no Ollama needed)
The agent reads OLLAMA_URL and OLLAMA_MODEL (defaults http://127.0.0.1:11434/api/chat and qwen3:4b).
UAIR_AGENT_TIMEOUT (seconds, default 90): if Qwen3 has not answered by then, the backup engine answers instead
(in auto mode), so the chat never hangs on a slow laptop.
"""
import concurrent.futures
import importlib.util
import json
import os
import re
import time
import urllib.request
from pathlib import Path

import rules_engine

ROOT = Path(__file__).resolve().parent.parent
AGENT_FILE = ROOT / "ai_agent" / "agent.py"
ENGINE = os.getenv("UAIR_ENGINE", "auto").strip().lower()
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
try:
    AGENT_TIMEOUT = max(5, int(os.getenv("UAIR_AGENT_TIMEOUT", "90")))
except ValueError:
    AGENT_TIMEOUT = 90
_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="uair-agent")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
AGENT_NAME = f"Qwen3 agent ({MODEL})"
BACKUP_NAME = "Rule-based backup"

CODE_RE = re.compile(r"\b([A-Za-z]{2,4})\s*-?\s*(\d{3}[A-Za-z]?)\b")
STUDENT_TOOLS = {"get_my_profile", "get_my_courses", "check_eligibility", "get_my_requirements"}
SOURCE = {
    "get_my_profile": ("Your academic record (mock student)", "record"),
    "get_my_courses": ("Your academic record (mock student)", "record"),
    "check_eligibility": ("Your academic record + course prerequisites (team database)", "record"),
    "get_my_requirements": ("Your program requirements and record (team database)", "program"),
    "get_course": ("Course catalog (team database)", "catalog"),
    "get_prerequisites": ("Course prerequisites (team database)", "catalog"),
    "search_courses": ("Course catalog search (team database)", "catalog"),
    "find_sections": ("Class schedule Fall 2026 / Spring 2027 (team database)", "schedule"),
    "get_calendar_dates": ("Academic calendar (team database)", "calendar"),
    "search_policy": ("University policy passages (team database)", "policy"),
    "get_program_requirements": ("Program requirements (team database)", "program"),
}
FOLLOW = {
    "get_my_courses": ["What do I still need to graduate?", "What is my class standing?"],
    "get_my_profile": ["What courses have I completed?", "What do I still need to graduate?"],
    "check_eligibility": ["What are the prerequisites for CSC 425?", "What courses am I currently taking?"],
    "get_prerequisites": ["Am I eligible for CSC 343?", "Who teaches CSC 101?"],
    "get_my_requirements": ["What courses am I currently taking?", "What is my class standing?"],
    "get_calendar_dates": ["When is the last day to withdraw in Fall 2026?", "When are final exams for Fall 2026?"],
    "search_policy": ["When is the last day to withdraw in Fall 2026?", "What do I still need to graduate?"],
}
ADVISOR = {
    "get_my_requirements": "Requirement lists show course statuses; confirm what is still required with your adviser.",
    "search_policy": "Policies can have exceptions - confirm your case with your adviser or the Registrar.",
}

# ------------------------------------------------------------------ load the team agent once
_agent, _load_error = None, None
if AGENT_FILE.is_file():
    try:   # path-based import (folder name is ai_agent; see ai_agent/README.md section 5)
        _spec = importlib.util.spec_from_file_location("uair_ai_agent", AGENT_FILE)
        _agent = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_agent)
    except Exception as e:  # keep the UI usable with the backup engine
        _agent, _load_error = None, f"{type(e).__name__}: {e}"
else:
    _load_error = "ai_agent/agent.py not found next to ui/"

_status_cache = {"t": 0.0, "value": None}


def agent_status():
    """(ready, message). Cached for 20 s so the chat does not ping Ollama on every rerun."""
    if ENGINE == "rules":
        return False, "Backup engine selected (UAIR_ENGINE=rules)"
    if _agent is None:
        return False, f"Agent not loaded: {_load_error}"
    now = time.time()
    if _status_cache["value"] and now - _status_cache["t"] < 20:
        return _status_cache["value"]
    tags = OLLAMA_URL.split("/api/")[0] + "/api/tags"
    try:
        with urllib.request.urlopen(tags, timeout=2) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
        base = MODEL.split(":")[0]
        if MODEL in names or (":" not in MODEL and any(n.startswith(base + ":") for n in names)):
            value = (True, f"Ollama running, {MODEL} ready")
        else:
            value = (False, f"Ollama running but {MODEL} is not pulled (run: ollama pull {MODEL})")
    except Exception:
        value = (False, "Ollama is not running (start the Ollama app or run: ollama serve)")
    _status_cache.update(t=now, value=value)
    return value


def engine_label():
    ready, msg = agent_status()
    if ENGINE == "agent":
        return AGENT_NAME, msg
    return (AGENT_NAME if ready else BACKUP_NAME), msg


# ------------------------------------------------------------------ helpers
def _resolve_follow_up(question, history):
    """'What about CSC 425?' after 'Am I eligible for CSC 343?' -> 'Am I eligible for CSC 425?'.
    The agent sees one question at a time, so the UI rewrites short follow-ups using the previous question."""
    q = question.strip()
    codes = CODE_RE.findall(q)
    if not codes or not re.match(r"^\s*((what|how) about|and)\b|^\s*[a-z]{2,4}\s*-?\s*\d{3}[a-z]?\s*\??\s*$", q, re.I):
        return q
    prev = next((m["text"] for m in reversed(history or []) if m.get("role") == "user"), "")
    if not CODE_RE.search(prev):
        return q
    new_code = f"{codes[0][0].upper()} {codes[0][1].upper()}"
    return CODE_RE.sub(new_code, prev, count=1)


def _markdown(text):
    """Agent answers are plain text with '- ' lists; keep their line breaks in markdown."""
    out = []
    for line in str(text).splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("- ", "* ")) or not stripped:
            out.append(line)
        else:
            if out and out[-1].lstrip().startswith(("- ", "* ")) and not line.startswith(" "):
                out.append("")          # end a list before a normal line
            out.append(line + "  ")
    return "\n".join(out)


def _from_agent(result, asked):
    tools = [t for t in result.get("tools_used", []) if t]
    note = result.get("data_note", "")
    sources, seen = [], set()
    for t in tools:
        title, kind = SOURCE.get(t, (f"{t} (team database)", "catalog"))
        if title not in seen:
            seen.add(title)
            sources.append({"title": title, "kind": kind})
    if not tools and re.search(r"other student|authentication required|only mock student|no lookup needed", note, re.I):
        conf = "high"                  # a privacy refusal, greeting or off-topic reply, not an uncertain answer
    elif not tools:
        conf = "low"
    elif "fallback" in note.lower() or "limit reached" in note.lower():
        conf = "medium"
    else:
        conf = "high"
    text = result.get("answer", "")
    details = result.get("details", "")          # the verified template answer when Qwen reworded it
    checked = f"{text}\n{details}"
    advisor = next((ADVISOR[t] for t in tools if t in ADVISOR), None)
    if "cannot_verify" in checked or "cannot be verified" in checked.lower():
        advisor = "A placement test, permission or standing decides this - check with your adviser or the department."
    follow = next((FOLLOW[t] for t in tools if t in FOLLOW), ["What do I still need to graduate?", "What courses have I completed?"])
    rewritten = f"_Understood as: \"{asked}\"_\n\n" if asked else ""
    return {"text": rewritten + _markdown(text), "sources": sources, "confidence": conf,
            "needs_advisor": bool(advisor), "advisor_note": advisor or "", "follow_ups": follow[:3],
            "tools_used": tools, "engine": AGENT_NAME, "data_note": note,
            "details": _markdown(details) if details else ""}


def _backup(question, history, t, reason):
    ans = rules_engine.get_answer(question, history, t)
    ans["engine"] = BACKUP_NAME
    ans["data_note"] = reason
    return ans


# ------------------------------------------------------------------ main entry
def get_answer(question, history, t):
    ready, status = agent_status()
    if ENGINE == "rules" or (ENGINE == "auto" and not ready):
        return _backup(question, history, t, f"Answered by the backup engine: {status}.")

    asked = _resolve_follow_up(question, history)
    # identity comes from the signed-in session (t.banner_id), never from the chat text
    future = _pool.submit(_agent.ask, asked, t.banner_id)
    try:
        result = future.result(timeout=AGENT_TIMEOUT if ENGINE == "auto" else None)
    except concurrent.futures.TimeoutError:
        return _backup(question, history, t, f"The Qwen3 agent took longer than {AGENT_TIMEOUT} s on this computer; answered by "
                                              "the backup engine. (Set UAIR_AGENT_TIMEOUT to wait longer.)")
    except Exception as e:
        if ENGINE == "agent":
            return {"text": "The agent failed to answer. Please try again.", "sources": [], "confidence": "low", "needs_advisor": False,
                    "advisor_note": "", "follow_ups": [], "tools_used": [], "engine": AGENT_NAME, "data_note": f"{type(e).__name__}: {e}"}
        return _backup(question, history, t, f"Qwen3 agent error ({type(e).__name__}); answered by the backup engine.")

    no_lookup = not result.get("tools_used")
    note = result.get("data_note", "")
    technical = "technical error" in note.lower() or "unable to connect" in result.get("answer", "").lower()
    no_tool = no_lookup and ("could not complete" in result.get("answer", "").lower()
                             or "no verified database lookup" in result.get("answer", "").lower())
    if ENGINE == "auto" and (technical or no_tool):     # technical errors fall back even if a tool already ran
        if technical:
            _status_cache["value"] = None
        slow = "timed out" in note.lower() or "timeout" in note.lower()
        why = ("timed out waiting for Ollama (the model is slow on this computer)" if slow else
               "could not reach Ollama or PostgreSQL" if technical else "did not find a database tool for this question")
        return _backup(question, history, t, f"The Qwen3 agent {why}; answered by the backup engine. Agent note: {result.get('data_note', '')}")
    return _from_agent(result, asked if asked != question.strip() else None)
