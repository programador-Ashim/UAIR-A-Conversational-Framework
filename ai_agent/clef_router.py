"""Optional Clef-flash router: picks the database tool BEFORE Qwen3 runs.

Why: Qwen3 sometimes calls the wrong tool (for example get_prerequisites when the student asked
"can I take CSC 322?", which needs check_eligibility) or no tool at all. Clef-flash is an open-source
(Apache-2.0) decision model: it reads the question once and returns a probability for every allowed
tool in about 40-120 ms, so the agent can act only when the router is confident.

How the agent uses it (ai_agent/agent.py):
  * router confident it is out of scope    -> polite reply, no database or Qwen call
  * router confident it is a personal question but nobody is signed in -> ask the student to sign in
  * router confident about a tool          -> Qwen3 sees ONLY that tool and just fills in its arguments;
                                              tools without arguments run directly, with no Qwen call
  * router unsure, unreachable or off       -> unchanged behavior: Qwen3 chooses among all tools

Turn it on with environment variables (it is OFF unless UAIR_ROUTER=clef):
  UAIR_ROUTER=clef
  CLEF_URL=http://127.0.0.1:30000/v1/systemone   (SGLang serving Cloudflare/clef-flash; Jev-compatible API)
  CLEF_MODEL=Cloudflare/clef-flash
  CLEF_MIN_CONFIDENCE=0.6                         (below this the router's choice is ignored)
  CLEF_TIMEOUT=5                                  (seconds)

Uses only the Python standard library.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

OUT_OF_SCOPE = "out_of_scope"
NEEDS_LOGIN = "needs_login"

# One description per option. Clef scores the question against these texts, so they say what each
# tool is for AND what it is not for, with an example. Keep them in sync with database/TOOLS.md.
GENERAL_ROUTES = {
    "get_course": "Facts about one specific named course: what it covers, its title, credits, level or "
                  "description. Example: 'What is CSC 322 about?'",
    "get_prerequisites": "The catalog prerequisites or corequisites of a specific course in general, NOT whether "
                         "this student has met them. Example: 'What are the prerequisites for CSC 433?'",
    "search_courses": "Finding courses by topic or keyword when no course code is given. Example: 'Is there a "
                      "machine learning course?'",
    "find_sections": "The class schedule: sections, meeting days and times, rooms, instructors, online or in-person "
                     "delivery in Fall 2026 or Spring 2027. Example: 'Who teaches CSC 101 in the spring?'",
    "get_calendar_dates": "Academic calendar dates and deadlines: first or last day of classes, add/drop, withdrawal, "
                          "pass/fail deadline, breaks, final exams, registration dates.",
    "search_policy": "University academic policies and rules: pass/fail, repeating a course, incompletes, transfer "
                     "credit, probation, grading, credit overload, academic honesty.",
    "get_program_requirements": "What a degree program, concentration or track requires in general (Computer Science "
                                "B.S. or M.S., General Education), not this student's own progress.",
}
STUDENT_ROUTES = {
    "get_my_profile": "The signed-in student's own profile: class standing, credits earned, in progress or still "
                      "needed, program, level, status.",
    "get_my_courses": "The signed-in student's own transcript: courses they completed, are taking now, failed, "
                      "withdrew from or transferred, and their grades.",
    "check_eligibility": "Whether THIS student can take a specific course or has met its prerequisites. Example: "
                         "'Can I take CSC 322?', 'Am I eligible for CSC 433?'",
    "get_my_requirements": "The signed-in student's own degree progress: what they still need to graduate, which "
                           "requirements are done or remaining.",
}
OTHER_ROUTES = {
    OUT_OF_SCOPE: "Not about Utica University courses, class schedules, academic deadlines, policies, degree "
                  "requirements or the student's academic record. Examples: restaurants, weather, homework or "
                  "essay writing, general chit-chat.",
}
LOGIN_ROUTE = {
    NEEDS_LOGIN: "The student asks about their OWN record (their courses, grades, credits, class standing, "
                 "eligibility or degree progress), which requires signing in first.",
}


def enabled() -> bool:
    return os.getenv("UAIR_ROUTER", "qwen").strip().lower() == "clef"


def min_confidence() -> float:
    try:
        return float(os.getenv("CLEF_MIN_CONFIDENCE", "0.6"))
    except ValueError:
        return 0.6


def options(authenticated: bool) -> dict[str, str]:
    """The choices offered to Clef. Student tools appear only when a student is signed in."""
    return {**GENERAL_ROUTES, **(STUDENT_ROUTES if authenticated else LOGIN_ROUTE), **OTHER_ROUTES}


def build_request(question: str, authenticated: bool) -> dict:
    return {
        "model": os.getenv("CLEF_MODEL", "Cloudflare/clef-flash"),
        "state": {"student_question": question, "student_signed_in": authenticated,
                  "assistant": "Utica University course registration assistant for Computer Science students"},
        "questions": {
            "tool": {
                "type": "choice",
                "instructions": "Which single database tool should answer the student's question?",
                "criteria": options(authenticated),
            },
        },
    }


def _post(body: dict) -> dict:
    url = os.getenv("CLEF_URL", "http://127.0.0.1:30000/v1/systemone")
    headers = {"Content-Type": "application/json"}
    if os.getenv("CLEF_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['CLEF_API_KEY']}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=float(os.getenv("CLEF_TIMEOUT", "5"))) as resp:
        return json.load(resp)


def _probabilities(answer: dict) -> dict[str, float]:
    probs = answer.get("probabilities")
    if isinstance(probs, dict):
        return {str(k): float(v) for k, v in probs.items()}
    if isinstance(probs, list):  # tolerate [{"option": ..., "probability": ...}]
        out = {}
        for item in probs:
            if isinstance(item, dict):
                key = item.get("option") or item.get("choice") or item.get("id")
                if key is not None:
                    out[str(key)] = float(item.get("probability", item.get("p", 0.0)))
        return out
    return {}


def route(question: str, authenticated: bool) -> dict:
    """Ask Clef which tool answers the question.

    Returns {"route": str | None, "confidence": float, "probabilities": dict, "latency_ms": int, "error": str | None}.
    "route" is None when the router failed; the caller must then fall back to Qwen3 choosing the tool.
    """
    start = time.perf_counter()
    allowed = options(authenticated)
    try:
        resp = _post(build_request(question, authenticated))
        answer = (resp.get("answers") or {}).get("tool") or {}
        probs = _probabilities(answer)
        choice = answer.get("choice") or (max(probs, key=probs.get) if probs else None)
        if choice not in allowed:
            raise ValueError(f"router returned an option that was not offered: {choice!r}")
        conf = answer.get("confidence")
        conf = float(conf) if isinstance(conf, (int, float)) else float(probs.get(choice, 0.0))
        return {"route": choice, "confidence": conf, "probabilities": probs,
                "latency_ms": round((time.perf_counter() - start) * 1000), "error": None}
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return {"route": None, "confidence": 0.0, "probabilities": {},
                "latency_ms": round((time.perf_counter() - start) * 1000), "error": f"{type(exc).__name__}: {exc}"}


def describe(decision: dict | None) -> str:
    """One short line for the answer's data_note, so the UI and logs show what the router did."""
    if not decision:
        return ""
    if decision.get("error"):
        return f"[Router: Clef unavailable ({decision['error'][:80]}); Qwen3 chose the tool.]"
    used = decision["confidence"] >= min_confidence()
    return (f"[Router: Clef chose {decision['route']} at {decision['confidence']:.2f} confidence in "
            f"{decision['latency_ms']} ms; {'used' if used else 'below threshold, Qwen3 chose the tool'}.]")
