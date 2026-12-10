"""UAIR academic assistant: Qwen3 chooses tools; Python executes approved DB tools.

Run from repository root: python -m ai_agent.agent --banner-id MOCK0003
Mock student IDs are for demonstrations ONLY, not real authentication.
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "database"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
# Model that rewords verified results into natural replies. qwen3:4b is the thinking-only 2507 release and
# always writes its reasoning first, so a non-thinking model of the same size is used for this step.
NATURAL_MODEL = os.getenv("UAIR_NATURAL_MODEL", "qwen3:4b-instruct")
PROMPT_PATH = Path(__file__).with_name("system_prompt.txt")
PROMPT = PROMPT_PATH.read_text(encoding="utf-8") if PROMPT_PATH.exists() else ""

# Optional Clef-flash router (off unless UAIR_ROUTER=clef). The UI loads this file by path, not as a
# package, so fall back to importing the router from this file's folder.
try:
    from . import clef_router
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import clef_router

OUT_OF_SCOPE_ANSWER = ("Sorry, that's outside what I can help with. I'm the Utica University course advisor helper, so I "
                       "can answer questions about Computer Science courses, class schedules, academic deadlines, "
                       "policies, degree requirements and your academic record.")
LOGIN_ANSWER = "Please log in to access your personal academic transcript, grades, and completed courses."

# ------------------------------------------------------------------ greetings and off-topic questions
# Greetings, thanks and "what can you do" are answered here, before any database or Qwen call, so "hi"
# never opens a student's record. Off-topic questions are caught by Qwen through the NOT_ACADEMIC tool.
HELP_TOPICS = ("Computer Science courses and prerequisites, class sections and instructors, academic calendar "
               "dates and deadlines, university policies and degree requirements")
_SMALL_TALK = [
    (re.compile(r"(?:(?:hi|hello|hey|hiya|howdy|greetings|good (?:morning|afternoon|evening))(?: there)?"
                r"(?: how are you(?: doing)?(?: today)?)?|how are you(?: doing)?(?: today)?|what's up|whats up)"),
     "Hi! I'm doing well, thanks for asking. I can help with {topics}{personal}. What would you like to know?"),
    (re.compile(r"(?:ok(?:ay)? |great |cool |perfect |awesome )?(?:thanks|thank you|thx|ty)(?: (?:so|very) much)?"
                r"(?: for (?:the|your) help)?"),
     "You're welcome! Ask me anytime about courses, schedules, deadlines or requirements."),
    (re.compile(r"(?:ok(?:ay)? )?(?:bye|goodbye|see you|see ya)(?: later)?"),
     "Goodbye, and good luck with your semester!"),
    (re.compile(r"(?:help|what can you do|what can you help(?: me)? with|who are you|what are you|"
                r"what do you do|how do(?:es)? (?:this|you) work)"),
     "I'm the Utica University course advisor helper. I can help with {topics}{personal}. Try asking "
     "\"What are the prerequisites for CSC 322?\" or \"When is the last day to withdraw this semester?\""),
]
NOT_ACADEMIC = "not_about_academics"
NOT_ACADEMIC_SPEC = {"type": "function", "function": {
    "name": NOT_ACADEMIC,
    "description": ("Call this ONLY when the question has nothing to do with Utica University academics, for "
                    "example food, weather, sports, movies, jokes, homework or coding help, or general knowledge. "
                    "Never call it for questions about courses, prerequisites, class schedules, instructors, "
                    "calendar dates, deadlines, policies, degree requirements or the student's own record."),
    "parameters": {"type": "object", "properties": {}, "required": []}}}


def _small_talk(question: str, signed_in: bool) -> str | None:
    q = " ".join(re.sub(r"[^\w\s']", " ", question.casefold()).split())
    for pattern, reply in _SMALL_TALK:
        if pattern.fullmatch(q):
            personal = ", plus your own credits, courses and eligibility" if signed_in else ""
            return reply.format(topics=HELP_TOPICS, personal=personal)
    return None



def _spec(name: str, description: str, properties: dict, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": list(required), "additionalProperties": False}}}


def S(description: str):
    return {"type": "string", "description": description}


def I(description: str):
    return {"type": "integer", "description": description}


TOOLS_GENERAL = [
    _spec("get_course", "Get facts, title and credits for a known course code.",
          {"course_code": S("e.g. CSC 322")}, ["course_code"]),
    _spec("get_prerequisites", "Get prerequisite options and corequisite rules for a course.",
          {"course_code": S("Course code")}, ["course_code"]),
    _spec("search_courses", "Search the catalog by TOPIC, keyword or title, e.g. machine learning.",
          {"query": S("Topic, e.g. machine learning"), "level": S("undergraduate or graduate"),
           "limit": I("Maximum results")}, ["query"]),
    _spec("find_sections", "Find scheduled sections, instructor and meeting days/times; no seat counts.",
          {"course_code": S("Optional course code"), "term": S("e.g. Fall 2026"),
           "day": S("e.g. Tuesday"), "instructor": S("Name"),
           "delivery": S("online or in person"), "gen_ed_attribute": S("Attribute"),
           "limit": I("Maximum sections")}),
    _spec("get_calendar_dates", "Find academic deadlines. Withdrawal question: keyword=withdraw; supply term, calendar and part_of_term.",
          {"term": S("e.g. Fall 2026"), "calendar": S("ground or online"),
           "part_of_term": S("1 for ground full-term; do not guess online part"),
           "keyword": S("withdraw for withdrawal questions"),
           "on_or_after": S("YYYY-MM-DD"), "limit": I("Maximum events")},
          ["term", "calendar", "part_of_term"]),
    _spec("search_policy", "Retrieve actual policy passages. Never invent policies.",
          {"query": S("Policy topic"), "audience": S("undergraduate or graduate"),
           "limit": I("Maximum results")}, ["query"]),
    _spec("get_program_requirements", "Get general degree requirements and non-course rules.",
          {"program": S("e.g. Computer Science (B.S.)"), "group": S("Optional group")}, ["program"]),
]
TOOLS_STUDENT = [
    _spec("get_my_profile", "Get authenticated mock student's profile and credit progress.", {}),
    _spec("get_my_courses", "Get authenticated mock student's courses and transcript statuses.",
          {"status": S("completed, in_progress, failed, withdrawn, transfer"),
           "term": S("Optional term")}),
    _spec("check_eligibility", "Check logged-in student's prerequisite eligibility.",
          {"course_code": S("Target course")}, ["course_code"]),
    _spec("get_my_requirements", "Get logged-in student's program requirements and statuses.", {}),
]
GENERAL_NAMES = {spec["function"]["name"] for spec in TOOLS_GENERAL}
STUDENT_NAMES = {spec["function"]["name"] for spec in TOOLS_STUDENT}


def _db_module():
    if not (DB_DIR / "tools.py").is_file():
        raise FileNotFoundError("Cannot find database/tools.py beside agent/")
    if str(DB_DIR) not in sys.path:
        sys.path.insert(0, str(DB_DIR))
    from tools import general_tools, login
    return general_tools, login


def _call_ollama(messages: list[dict], tool_specs: list[dict], num_predict: int = 900, model: str | None = None) -> dict:
    payload = {"model": model or MODEL, "messages": messages, "stream": False,
               "think": False, "options": {"temperature": 0, "num_predict": num_predict}}
    if tool_specs:
        payload["tools"] = tool_specs
    request = urllib.request.Request(
        OLLAMA_URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Ollama unavailable: {exc}") from exc
    if result.get("error"):
        raise RuntimeError(str(result["error"]))
    if not isinstance(result.get("message"), dict):
        raise RuntimeError("Ollama response missing message")
    return result["message"]


def _validate_args(fn, arguments: Any) -> dict:
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    allowed = set(inspect.signature(fn).parameters)
    if set(arguments) - allowed:
        raise ValueError("Unknown parameters: " + ", ".join(sorted(set(arguments) - allowed)))
    for key, value in arguments.items():
        if isinstance(value, (dict, list, bool)) or value is None:
            raise ValueError(f"Invalid value for {key}")
        if isinstance(value, str) and len(value) > 300:
            raise ValueError(f"Value too long for {key}")
    return arguments


def _extract_codes(value: Any) -> set[str]:
    codes = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("course_code", "course", "required_course") and isinstance(child, str):
                match = re.fullmatch(r"\s*([A-Z]{2,4})\s*(\d{3}[A-Z]?)\s*", child.upper())
                if match:
                    codes.add(f"{match.group(1)} {match.group(2)}")
            codes.update(_extract_codes(child))
    elif isinstance(value, list):
        for child in value:
            codes.update(_extract_codes(child))
    return codes


def _requested_course_status(question: str) -> str | None:
    q = " ".join(question.lower().split())
    if not re.search(r"\b(my|i|me|i've)\b", q):
        return None
    if not re.search(r"\b(courses?|classes?|transcript)\b", q):
        return None
    done = bool(re.search(r"\b(completed|finished|passed|taken)\b", q))
    ongoing = bool(re.search(r"in.progress|currently taking|taking now|enrolled", q))
    if done == ongoing:
        return None
    return "completed" if done else "in_progress"


def _credits(value: Any) -> str | None:
    """Credits as a short label: 3 -> "3 credits", "0,4" -> "0 or 4 credits", "3 (from MS program page)" -> "3 credits"."""
    if value is None:
        return None
    text = re.sub(r"\s*\(.*?\)", "", str(value)).strip()
    if not text:
        return None
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".")[0]
    text = re.sub(r"\s*,\s*", " or ", text)
    return f"{text} credit" + ("" if text == "1" else "s")


def _format_transcript(result: Any, status: str | None) -> tuple[str, list[str]]:
    if not isinstance(result, dict) or not isinstance(result.get("courses"), list):
        return "Student course lookup returned an unexpected format.", []
    rows = [r for r in result["courses"] if isinstance(r, dict)]
    if status:
        rows = [r for r in rows if str(r.get("status", "")).lower() == status]
    if not rows:
        return f"No {(status or 'recorded').replace('_', ' ')} courses found in these records.", []
    lines = []
    for r in rows:
        code = str(r.get("course_code") or "Unknown course")
        title = str(r.get("title") or "")
        bits = [str(r[k]) for k in ("term",) if r.get(k)]
        if _credits(r.get("credits")):
            bits.append(_credits(r["credits"]))
        if r.get("grade") is not None:
            bits.append(f"grade {r['grade']}")
        if not status and r.get("status"):
            bits.append(str(r["status"]).replace("_", " "))
        lines.append(f"- {code}: {title}" + (f" ({', '.join(bits)})" if bits else ""))
    return (f"Your record lists {len(rows)} {(status or 'recorded').replace('_',' ')} courses:\n"
            + "\n".join(lines) + "\nListed course credits are not necessarily earned credits.",
            sorted(_extract_codes(rows)))


def _clean_model_answer(content: Any) -> str:
    if not isinstance(content, str):
        return ""
    text = re.sub(r"<think>.*?</think>", "", content, flags=re.I | re.S)
    text = re.sub(r"<think>.*", "", text, flags=re.I | re.S).strip()
    markers = ("okay, let me", "let me process", "the user asked", "i need to filter",
               "let me check", "let me think", "wait, the", "first, i need to")
    if not text or len(text) > 3000 or any(m in text[:400].lower() for m in markers):
        return ""
    return text


def _normalize_event(value: str) -> str:
    """Normalize punctuation/whitespace without conflating different event names."""
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _calendar_event_target(question: str) -> str | None:
    q = _normalize_event(question)
    if "last day of classes" in q or "classes end" in q:
        return "last day of classes"
    if any(s in q for s in ("first day of classes", "classes begin", "classes start",
                             "semester begins", "semester begin", "semester starts", "semester start")):
        return "first day of classes"
    if "thanksgiving" in q:
        return "thanksgiving"
    if "add drop" in q or "add or drop" in q:
        return "add drop"
    if "final exam" in q:
        return "final exam"
    if "withdraw" in q:
        return "withdraw"
    return None


# ---------------------------------------------------------------- dates and terms
# Qwen3 does not know today's date, so "this fall" or "next semester" made it guess the term or give up.
# Python resolves these phrases and fills in the arguments it is sure of.
_TERM_YEAR_RE = re.compile(r"\b(fall|spring|summer)\s*(?:term|semester)?\s*(?:of\s*)?((?:19|20)\d{2})\b", re.I)
_CODE_RE = re.compile(r"\b([A-Za-z]{2,4})\s*-?\s*(\d{3}[A-Za-z]?)\b")
_CALENDAR_KEYWORD = {"last day of classes": "Last Day of Classes", "first day of classes": "First Day",
                     "add drop": "Add/Drop", "final exam": "Final Exam", "withdraw": "withdraw",
                     "thanksgiving": "Thanksgiving"}
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _today() -> date:
    """UAIR_TODAY=YYYY-MM-DD overrides the date (for tests and demos)."""
    try:
        return date.fromisoformat(os.getenv("UAIR_TODAY", ""))
    except ValueError:
        return date.today()


def _current_term(today: date) -> str:
    if today.month <= 5:
        return f"Spring {today.year}"
    if today.month <= 7:
        return f"Summer {today.year}"
    return f"Fall {today.year}"


def _next_term(today: date) -> str:
    season, year = _current_term(today).split()
    return f"Spring {int(year) + 1}" if season == "Fall" else f"Fall {year}"


def _resolve_term(question: str, today: date | None = None) -> str | None:
    """The term a question refers to, or None when it names none."""
    today = today or _today()
    q = question.casefold()
    m = _TERM_YEAR_RE.search(q)
    if m:                                                    # "Fall 2026", "spring semester 2027"
        return f"{m.group(1).capitalize()} {m.group(2)}"
    if re.search(r"\bnext (semester|term)\b", q):
        return _next_term(today)
    if re.search(r"\b(this|current) (semester|term)\b", q):
        return _current_term(today)
    if re.search(r"\bnext fall\b", q):
        return f"Fall {today.year + 1 if today.month >= 8 else today.year}"
    if re.search(r"\bspring\b", q):                          # the coming spring
        return f"Spring {today.year + 1 if today.month >= 6 else today.year}"
    if re.search(r"\b(fall|autumn)\b", q):                    # this year's fall, current or coming
        return f"Fall {today.year}"
    if re.search(r"\bsummer\b", q):
        return f"Summer {today.year + 1 if today.month >= 8 else today.year}"
    return None


# Program names exactly as the programs table stores them, matched from the question (most specific first).
_PROGRAMS = (
    (re.compile(r"\bgen(eral)?[ .-]*ed(ucation)?\b"), "General Education"),
    (re.compile(r"\bmaster'?s\b|\bm\.s\.|\bgraduate (program|degree)\b"), "Computer Science (M.S.)"),
    (re.compile(r"\bbachelor'?s\b|\bb\.s\.|\bcomputer science\b|\bcs (major|degree|program)\b|\bmajor\b"),
     "Computer Science (B.S.)"),
)


def _program_named(question: str) -> str | None:
    q = question.casefold()
    return next((name for pattern, name in _PROGRAMS if pattern.search(q)), None)


def _prefill(tool: str, question: str, today: date | None = None) -> dict:
    """Arguments Python can read from the question with certainty."""
    q = question.casefold()
    out: dict = {}
    term = _resolve_term(question, today)
    if tool == "get_calendar_dates":
        out["term"] = term or _current_term(today or _today())
        online = bool(re.search(r"\bonline\b", q))
        out["calendar"] = "online" if online else "ground"
        if not online:
            out["part_of_term"] = "1"   # full ground term; online parts are not guessed
        target = _calendar_event_target(question)
        if target in _CALENDAR_KEYWORD:
            out["keyword"] = _CALENDAR_KEYWORD[target]
    elif tool == "find_sections":
        m = _CODE_RE.search(question)
        if m:
            out["course_code"] = f"{m.group(1).upper()} {m.group(2).upper()}"
        if term:
            out["term"] = term
        if re.search(r"\bonline\b", q):
            out["delivery"] = "online"
        elif re.search(r"\bin[- ]person\b|\bon campus\b", q):
            out["delivery"] = "in person"
        day = next((d for d in _DAYS if d in q), None)
        if day:
            out["day"] = day.capitalize()
    elif tool == "get_program_requirements":
        program = _program_named(question)
        if program:
            out["program"] = program
    return out


def _prefill_complete(tool: str, args: dict) -> bool:
    """True when the prefilled arguments are enough to run the tool without Qwen."""
    if tool == "get_calendar_dates":
        return all(args.get(k) for k in ("term", "calendar", "part_of_term", "keyword"))
    if tool == "find_sections":
        return bool(args.get("course_code"))
    if tool == "get_program_requirements":
        return bool(args.get("program"))
    return False


def _merge_prefill(tool: str, args: dict, question: str) -> dict:
    """Fill arguments Qwen left out. A term resolved from the question replaces Qwen's guess."""
    pre = _prefill(tool, question)
    merged = dict(args)
    explicit_term = _resolve_term(question)
    for key, value in pre.items():
        if key == "term" and explicit_term:
            merged["term"] = explicit_term
        elif key == "keyword":
            merged["keyword"] = value      # Python's keyword matches the real event names in the calendar
        elif not merged.get(key):
            merged[key] = value
    # A transcript is filtered by term only when the student names one; Qwen tends to add the current term.
    if tool == "get_my_courses":
        if explicit_term:
            merged["term"] = explicit_term
        else:
            merged.pop("term", None)
    return merged


def _date_schedule_fallback(question: str) -> tuple[str, dict] | None:
    """Used only after Qwen made no tool call: public calendar, schedule or program-requirement questions
    Python fully understands."""
    if _calendar_event_target(question) in _CALENDAR_KEYWORD:
        pre = _prefill("get_calendar_dates", question)
        if _prefill_complete("get_calendar_dates", pre):
            return "get_calendar_dates", pre
    if re.search(r"\b(teach(es|ing)?|instructor|professor|meets?|meeting|room|sections?|offered|schedule)\b",
                 question.casefold()):
        pre = _prefill("find_sections", question)
        if _prefill_complete("find_sections", pre):
            return "find_sections", pre
    q = question.casefold()
    if re.search(r"\brequire(s|d|ments?)?\b", q) and not re.search(r"\b(my|i|me|am)\b", q):
        pre = _prefill("get_program_requirements", question)
        if _prefill_complete("get_program_requirements", pre):
            return "get_program_requirements", pre
    return None


def _format_calendar(result: Any, question: str, args: dict) -> str:
    if not isinstance(result, dict) or not isinstance(result.get("events"), list):
        return "Calendar tool returned an unexpected response."
    events = [e for e in result["events"] if isinstance(e, dict)]
    target = _calendar_event_target(question)
    if target == "withdraw" and "withdraw" not in str(args.get("keyword", "")).casefold():
        return "The withdrawal filter was not applied; the requested deadline is not verified."

    if target:
        if target in ("last day of classes", "first day of classes"):
            # Strict equality ensures "Last Day to Place Class on Pass/Fail" is excluded.
            matching = [e for e in events if _normalize_event(str(e.get("event") or "")) == target]
        elif target == "add drop":
            matching = [e for e in events if "add drop" in _normalize_event(str(e.get("event") or ""))]
        elif target == "final exam":
            matching = [e for e in events if "final exam" in _normalize_event(str(e.get("event") or ""))]
        else:
            matching = [e for e in events if target in _normalize_event(str(e.get("event") or ""))]
        if not matching:
            return ("No matching event was found in the retrieved calendar records. "
                    "This does not prove the event is absent from the full calendar.")
        events = matching
    if not events:
        return "No matching calendar events were returned for the requested term and part of term."
    lines = []
    for event in events[:12]:
        start, end = event.get("start_date"), event.get("end_date")
        date = f"{start} to {end}" if start and end and start != end else str(start or end or "Date unavailable")
        lines.append(f"- {event.get('event') or 'Calendar event'}: {date}")
    return "Academic calendar records matching your question:\n" + "\n".join(lines)


def _format_search_courses(result: Any, args: dict) -> str:
    """Format only the rows search_courses actually returned (no invented results)."""
    if not isinstance(result, dict) or not isinstance(result.get("courses"), list):
        return "Course search returned an unexpected response."
    rows = [r for r in result["courses"] if isinstance(r, dict)]
    query = str(result.get("query") or args.get("query") or "your search")
    if not rows:
        return f"No catalog matches found for '{query}' in the available database."
    lines = [f"Catalog search for '{query}' returned {len(rows)} course(s):"]
    for r in rows[:25]:
        code = r.get("course_code") or "Unknown code"
        title = r.get("title") or "Title unavailable"
        details = []
        if _credits(r.get("credits")):
            details.append(_credits(r["credits"]))
        if r.get("level"):
            details.append(str(r["level"]))
        lines.append(f"- {code}: {title}" + (f" ({', '.join(details)})" if details else ""))
    lines.append("Results are keyword matches; a match does not guarantee the course focuses on this topic.")
    return "\n".join(lines)


def _format_sections(result: Any, args: dict) -> str:
    """Format actual sections and nested meeting records from database/tools.py."""
    if not isinstance(result, dict) or not isinstance(result.get("sections"), list):
        return "Section lookup returned an unexpected response."
    sections = [r for r in result["sections"] if isinstance(r, dict)]
    if not sections:
        code = str(args.get("course_code") or "the requested course")
        term = str(args.get("term") or "the requested term")
        return (f"No sections of {code} are listed for {term} in these records. "
                "This does not mean the course is never offered. "
                "Live seat availability is not stored here.")
    lines = [f"Found {len(sections)} scheduled section(s):"]
    for sec in sections[:25]:
        code = sec.get("course_code") or "Unknown course"
        title = sec.get("course_title") or ""
        crn = sec.get("crn") or "not listed"
        term = sec.get("term") or "Term unavailable"
        cr = _credits(sec.get("credits"))
        lines.append(f"- {code} {title} | {term} | CRN {crn}" + (f" | {cr}" if cr else ""))
        if sec.get("instructor"):
            lines.append(f"  Instructor: {sec['instructor']}")
        if sec.get("delivery"):
            lines.append(f"  Delivery: {sec['delivery']}")
        meetings = sec.get("meetings") or []
        if meetings:
            for m in meetings:
                if not isinstance(m, dict):
                    continue
                days = m.get("days_full") or m.get("days") or "Days unlisted"
                start = m.get("start_time") or "?"
                end = m.get("end_time") or "?"
                location = ", ".join(str(x) for x in (m.get("building"), m.get("room")) if x)
                lines.append(f"  Meeting: {days}, {start}–{end}" + (f"; {location}" if location else ""))
        else:
            lines.append(f"  {sec.get('meeting_note') or 'No meeting times are listed.'}")
    lines.append("Seat availability is not stored here; check the live schedule.")
    return "\n".join(lines)



# ============================================================
# DETERMINISTIC, DATABASE-GROUNDED FORMATTERS FOR ALL 11 TOOLS
# Qwen chooses tool + arguments; Python displays returned facts.
# ============================================================

def _label(value: Any, default: str = "Not listed") -> str:
    return default if value is None or value == "" else str(value)


def _policy_terms(query: str) -> set[str]:
    """Use meaningful concepts; avoid generic words that match unrelated policy sections."""
    ignored = {"about", "university", "academic", "policy", "college", "colleges",
               "another", "undergraduate", "students", "student", "course", "courses",
               "credit", "credits", "what", "does", "say", "from"}
    words = {w for w in re.findall(r"[a-z]{4,}", query.casefold()) if w not in ignored}
    # Normalize transfer variants into one distinct concept.
    if any(w.startswith("transferr") or w.startswith("transfer") for w in words):
        words = {w for w in words if not w.startswith("transferr") and not w.startswith("transfer")}
        words.add("transfer")
    if any(w.startswith("repeat") or w.startswith("repea") for w in words):
        words = {w for w in words if not w.startswith("repea")}
        words.add("repeat")
    return words


def _policy_relevance(row: dict, terms: set[str]) -> int:
    if not terms:
        return 0
    section = str(row.get("section") or "").casefold()
    body = str(row.get("text") or "").casefold()
    return sum(5 for t in terms if t in section) + sum(1 for t in terms if t in body)


def _policy_excerpt(text: str, query: str, max_chars: int = 560) -> str:
    """Extract only source text directly relevant to the query."""
    clean = " ".join(text.split())
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", clean)
    terms = _policy_terms(query)
    matching = [sentence for sentence in sentences if any(term in sentence.casefold() for term in terms)]
    if not matching:
        return ""
    selected = []
    used = 0
    for sentence in matching:
        if len(sentence) + used + 1 > max_chars:
            if not selected:
                selected.append(sentence[:max_chars].rstrip() + "…")
            break
        selected.append(sentence)
        used += len(sentence) + 1
        if len(selected) >= 2:
            break
    return " ".join(selected).strip()


def _format_policy(data: Any, args: dict, question: str) -> str: 
    if not isinstance(data, dict) or not isinstance(data.get("passages"), list):
        return "Policy search returned an unexpected result."
    rows = [x for x in data["passages"] if isinstance(x, dict) and str(x.get("text") or "").strip()]
    if not rows:
        return "No matching policy passage was retrieved. Consult the official university catalog."
    query = question.strip()
    terms = _policy_terms(query)
    if not terms:
        return "The policy search was too broad to verify a specific rule. Please specify a policy topic."
    ranked = sorted(enumerate(rows), key=lambda x: (-_policy_relevance(x[1], terms), x[0]))
    chosen = [row for _, row in ranked if _policy_relevance(row, terms) > 0][:2]
    lines = []
    for row in chosen:
        excerpt = _policy_excerpt(str(row.get("text") or ""), query)
        if not excerpt:
            continue
        source = _label(row.get("source"), "Unspecified source")
        section = _label(row.get("section"), "Unspecified section")
        lines.append(f"- {excerpt}\n  Source: {source}; Section: {section}; Passage {_label(row.get('passage_no'))}")
    if not lines:
        return ("The retrieved policy passages did not directly address the requested topic. "
                "Please verify with the official catalog; no policy rule is inferred.")
    return (f"Policy excerpts relevant to '{query}':\n" + "\n".join(lines)
            + "\nThese are database excerpts, not verification of the current official policy.")


def _format_program_requirements(data: Any, args: dict) -> str:
    if not isinstance(data, dict):
        return "Program requirement lookup returned an unexpected result."
    if data.get("found") is False:
        return str(data.get("message") or "That program is not listed in the database.")
    if not isinstance(data.get("groups"), list):
        return "Program groups were not available in the database response."
    lines = [f"Program requirements for {_label(data.get('program'))}:"]
    for group in data["groups"][:50]:
        if not isinstance(group, dict):
            continue
        heading = _label(group.get("group"), "Requirement group")
        if group.get("sub_group"):
            heading += f" / {group['sub_group']}"
        lines.append(f"\n{heading}")
        if group.get("rule"):
            lines.append(f"  Rule: {group['rule']}")
        if group.get("group_credits") is not None:
            lines.append(f"  Group credits: {group['group_credits']}")
        for course in (group.get("courses") or [])[:80]:
            if not isinstance(course, dict):
                continue
            code = _label(course.get("course_code"), "Unspecified")
            title = _label(course.get("title"), "")
            extra = []
            if _credits(course.get("credits")):
                extra.append(_credits(course["credits"]))
            if course.get("alternative_set") is not None:
                extra.append(f"alternative set: {course['alternative_set']}")
            lines.append("  - " + f"{code}: {title}".strip() +
                         (" (" + "; ".join(extra) + ")" if extra else ""))
    for rule in (data.get("rules") or [])[:30]:
        if isinstance(rule, dict):
            lines.append(f"Non-course rule — {_label(rule.get('topic'))}: {_label(rule.get('rule_text'))}")
    lines.append("Follow each group's choice/alternative rules; not every listed course is individually mandatory.")
    return "\n".join(lines)


def _format_profile(data: Any) -> str:
    if not isinstance(data, dict) or data.get("found") is False:
        return "No student profile was found in the authorized mock records."
    fullname = " ".join(str(data.get(k) or "").strip() for k in ("first_name", "last_name")).strip()
    lines = [f"Academic profile: {fullname or 'Name not listed'}"]
    fields = (
        ("level", "Level"), ("status", "Academic status"),
        ("entry_term", "Entry term"), ("class_standing", "Class standing"),
        ("credits_earned", "Credits earned"),
        ("credits_in_progress", "Credits in progress"),
        ("credits_required", "Credits required"),
        ("credits_remaining", "Credits remaining (credit-count estimate)")
    )
    for key, title in fields:
        if data.get(key) is not None:
            lines.append(f"- {title}: {data[key]}")
    for program in data.get("programs") or []:
        if not isinstance(program, dict):
            continue
        designation = _label(program.get("program_type"), "program")
        name = _label(program.get("program"), "Unnamed program")
        detail = f" ({program['program_detail']})" if program.get("program_detail") else ""
        lines.append(f"- {designation}: {name}{detail}")
    for key in ("semesters_note", "minor_note", "note"):
        if data.get(key):
            lines.append(str(data[key]))
    lines.append("Credit totals alone do not establish graduation eligibility.")
    return "\n".join(lines)


def _format_eligibility(data: Any) -> str:
    if not isinstance(data, dict):
        return "Eligibility lookup returned an unexpected result."
    code = _label(data.get("course_code"), "This course")
    if data.get("found") is False:
        return f"{code} was not found in the available course catalog."
    status = _label(data.get("prerequisite_status"), "cannot_verify")
    descriptions = {
        "met": "The listed prerequisite options are met by completed or transfer records.",
        "not_met": "The stored prerequisites are not yet met.",
        "no_prerequisites": "The catalog lists no prerequisites.",
        "met_if_taken_concurrently": "An option may be met by taking an allowed course concurrently; verify registration rules.",
        "cannot_verify": "Eligibility cannot be confirmed from transcript data alone (e.g., permission, placement, or standing).",
    }
    lines = [f"Prerequisite check for {code}: {status}.", descriptions.get(status, "Check the catalog conditions.")]
    for option in (data.get("options") or [])[:30]:
        if not isinstance(option, dict):
            continue
        pieces = []
        for req in option.get("all_of") or []:
            if not isinstance(req, dict):
                continue
            label = _label(req.get("course") or req.get("condition"), "Condition")
            st = _label(req.get("student_status"), "not verified")
            met = req.get("met")
            state = "met" if met is True else ("not met" if met is False else "requires verification")
            conc = "; concurrent allowed" if req.get("may_be_taken_concurrently") else ""
            pieces.append(f"{label} [{state}; student status: {st}{conc}]")
        lines.append("- Option " + str(option.get("option", "?")) + ": " + (" AND ".join(pieces) if pieces else "No items listed"))
    if data.get("corequisites"):
        lines.append("Corequisite entries: " + "; ".join(
            f"{_label(x.get('course'))} ({_label(x.get('student_status'))})"
            for x in data["corequisites"] if isinstance(x, dict)
        ))
    if data.get("already_passed"):
        lines.append("The student has an existing completed or transfer record for the target course.")
    lines.append("This checks recorded prerequisites, not registration clearance or seat availability.")
    return "\n".join(lines)


def _requirement_filter(question: str) -> set[str] | None:
    q = question.casefold()
    if re.search(r"\b(not taken|haven't taken|have not taken|never taken)\b", q):
        return {"not_taken"}
    if re.search(r"\b(in progress|currently taking)\b", q):
        return {"in_progress"}
    if re.search(r"\b(not completed|remaining|outstanding|still need|left to complete)\b", q):
        return {"not_taken", "not_passed", "in_progress"}
    return None


def _format_my_requirements(data: Any, question: str) -> tuple[str, list[str]]:
    if not isinstance(data, dict) or not isinstance(data.get("programs"), list):
        return "Student degree requirements returned an unexpected result.", []
    statuses = _requirement_filter(question)
    heading = ("Degree requirement groups with matching course statuses:" if statuses else
               "Degree requirement records from the authorized mock student profile:")
    lines = [heading]
    shown_codes: set[str] = set()
    group_count = 0
    for program in data["programs"]:
        if not isinstance(program, dict):
            continue
        program_lines = []
        for group in program.get("groups") or []:
            if not isinstance(group, dict):
                continue
            rows = [c for c in group.get("courses") or [] if isinstance(c, dict)]
            if statuses is not None:
                rows = [c for c in rows if str(c.get("status") or "not_taken") in statuses]
            if not rows:
                continue
            group_count += 1
            title = _label(group.get("group"), "Requirement group")
            if group.get("sub_group"):
                title += " / " + str(group["sub_group"])
            program_lines.append(f"- {title} ({len(rows)} matching course record(s))")
            if group.get("rule"):
                program_lines.append(f"  Rule: {group['rule']}")
            # Cap the displayed entries, but use all matching records for course codes.
            for course in rows:
                shown_codes.update(_extract_codes({"course_code": course.get("course_code")}))
            for course in rows[:12]:
                code = _label(course.get("course_code"), "Unknown")
                state = _label(course.get("status"), "not_taken")
                state = {"not_taken": "not taken yet", "in_progress": "in progress"}.get(state, state.replace("_", " "))
                alt = f"; alternative set: {course['alternative_set']}" if course.get("alternative_set") else ""
                cr = _credits(course.get("credits"))
                cr = f" ({cr})" if cr else ""
                program_lines.append(f"  - {code}: {_label(course.get('title'), '')}{cr} — {state}{alt}")
            if len(rows) > 12:
                program_lines.append(f"  ... and {len(rows) - 12} more matching entries")
        if program_lines:
            lines.append(f"\nProgram: {_label(program.get('program'))}")
            lines.extend(program_lines)
    if not group_count:
        lines.append("No matching course rows are listed in the returned requirement groups.")
    lines.append("Course-record statuses do not certify outstanding degree requirements: alternatives and choose-one rules may apply.")
    if any(str(p.get("program", "")).startswith("General Education") for p in data["programs"] if isinstance(p, dict)):
        lines.append("General Education results include only courses already taken; absent rows do not prove requirements are satisfied.")
    return "\n".join(lines), sorted(shown_codes)


def _format_prerequisites(item: dict) -> str:
    code = _label(item.get("course_code"), "Course")
    groups = []
    for option in item.get("prerequisites") or []:
        if not isinstance(option, dict):
            continue
        entries = []
        for req in option.get("all_of") or []:
            if isinstance(req, dict):
                name = req.get("course") or req.get("condition")
                if name:
                    entries.append(str(name) + (" (may be concurrent)" if req.get("may_be_taken_concurrently") else ""))
        if entries:
            groups.append(" AND ".join(entries))
    lines = [f"Prerequisites for {code}: " + (" OR ".join(groups) if groups else "none listed")]
    for key, label in (("corequisites", "Corequisites"), ("pre_or_corequisites", "Pre-or-corequisites")):
        opts = []
        for option in item.get(key) or []:
            if isinstance(option, dict):
                entries = [str(req.get("course") or req.get("condition")) for req in option.get("all_of") or [] if isinstance(req, dict) and (req.get("course") or req.get("condition"))]
                if entries:
                    opts.append(" AND ".join(entries))
        if opts:
            lines.append(f"{label}: " + " OR ".join(opts))
    lines.append("ALL items in an option are required; ANY one option may satisfy a requirement type.")
    return "\n".join(lines)


def _render_result(name: str, item: Any, args: dict, question: str) -> tuple[str, list[str] | None]:
    if name == "get_calendar_dates":
        return _format_calendar(item, question, args), None
    if name == "search_courses":
        return _format_search_courses(item, args), None
    if name == "find_sections":
        return _format_sections(item, args), None
    if name == "search_policy":
        return _format_policy(item, args, question), []
    if name == "get_program_requirements":
        return _format_program_requirements(item, args), None
    if name == "get_my_profile":
        return _format_profile(item), []
    if name == "check_eligibility":
        return _format_eligibility(item), None
    if name == "get_my_requirements":
        return _format_my_requirements(item, question)
    if name == "get_my_courses":
        status = _requested_course_status(question)
        return _format_transcript(item, status)
    if name == "get_prerequisites" and isinstance(item, dict):
        return _format_prerequisites(item), None
    if name == "get_course" and isinstance(item, dict):
        code = _label(item.get("course_code"), "Course")
        if item.get("found") is False:
            return f"{code} was not found in the available catalog.", []
        lines = [f"{code}: {_label(item.get('title'))}"]
        if _credits(item.get("credits")):
            lines.append(f"Credits: {_credits(item['credits']).split(' credit')[0]}")
        for key, label in (("level", "Level"), ("description", "Description")):
            if item.get(key) is not None:
                lines.append(f"{label}: {str(item[key])[:1200]}")
        return "\n".join(lines), [code]
    return "The returned database record could not be formatted safely.", []

def _evidence_fallback(evidence: list[tuple[str, Any, dict]], question: str = "") -> str:
    if not evidence:
        return "No verified database information was retrieved."
    name, item, args = evidence[-1]
    return _render_result(name, item, args, question)[0]


def _output(answer: str, codes, tools: list[str], note: str) -> dict:
    return {"answer": answer, "courses": sorted(set(codes)),
            "tools_used": tools, "data_note": note}


def _python_tool_fallback(question: str, authenticated: bool) -> tuple[str, dict] | None:
    """Conservative tool selector, used ONLY after Qwen's tool-call retries fail.

    Match entire, approved question templates instead of matching isolated words.
    Unsupported, compound, date-filtered, and ambiguous requests fail closed.
    This function only proposes an authorized tool; it does not access records.
    """
    if not authenticated or not isinstance(question, str):
        return None

    # Normalize harmless punctuation and spacing. Do not discard meaningful
    # words: a request with extra conditions must NOT match a simple template.
    q = question.casefold().strip()
    q = re.sub(r"[?!.]+$", "", q).strip()
    q = " ".join(q.split())

    # Explicit guardrails even if new templates are added in the future.
    if re.search(
        r"\b(prerequisites?|corequisites?|eligible|eligibility|requirements?|"
        r"graduat(?:e|ion|ing)|degree|program|gpa|grades?|credits?|"
        r"transfer|withdraw|calendar|schedule|sections?|"
        r"fall|spring|summer|winter|semester|term|"
        r"before|after|since|during|between|"
        r"another|other student|someone else|"
        r"and|also|plus|as well as)\b|\b(?:19|20)\d{2}\b",
        q,
    ):
        return None

    # The complete question must match, so phrases such as
    # "completed courses for CSC 343 prerequisites" cannot trigger fallback.
    completed_templates = (
        r"what courses have i (?:completed|finished|passed|taken)",
        r"which courses have i (?:completed|finished|passed|taken)",
        r"(?:show|list)(?: me)? my completed courses",
        r"(?:show|list)(?: me)? the courses i have (?:completed|finished|passed)",
    )
    if any(re.fullmatch(pattern, q) for pattern in completed_templates):
        return "get_my_courses", {"status": "completed"}

    ongoing_templates = (
        r"(?:what|which) courses am i currently taking",
        r"(?:what|which) courses am i taking now",
        r"(?:what|which) courses am i enrolled in",
        r"(?:show|list)(?: me)? my in.progress courses",
        r"(?:show|list)(?: me)? the courses i am currently taking",
    )
    if any(re.fullmatch(pattern, q) for pattern in ongoing_templates):
        return "get_my_courses", {"status": "in_progress"}

    profile_templates = (
        r"(?:what is|what's|show(?: me)?|display) my (?:academic|student) profile",
        r"(?:what is|what's) my class standing",
        r"(?:what is|what's) my academic status",
    )
    if any(re.fullmatch(pattern, q) for pattern in profile_templates):
        return "get_my_profile", {}

    return None


# ------------------------------------------------------------------ natural answers
# Python's templates give verified but robotic answers. Qwen rewrites them as a short, friendly reply, and
# Python checks that every course code, number, email, month and weekday in the reply is in the template.
# If anything is new or the reply looks wrong, the template is used. UAIR_NATURAL=0 turns this off.
NATURAL_PROMPT = """You write the reply of the Utica University course advisor helper, a friendly chatbot that helps students.
You get the student's question and the FACTS from the university database.
Rules:
- Answer exactly what was asked, directly, in your first sentence. Talk to the student as "you".
- Use ONLY the FACTS. Never add a course code, date, time, number, name, email or rule that is not in the FACTS.
- Copy course codes, dates, times and numbers exactly as written in the FACTS.
- AND means every listed course is needed. OR means any one of them is enough. Never change one into the other.
- "(may be concurrent)" applies only to the course right before it: that course can be taken in the same
  semester as the course asked about.
- For policy passages, say only what the passage says. Do not turn it into advice it does not give.
- Leave out facts that do not help answer the question, and never repeat yourself.
- Use plain words, not database field names or codes: "in progress", not "in_progress".
- For several items, use a short list with "- " bullets. Keep every item from the FACTS that answers the question.
- When you list courses, keep each course's credits from the FACTS (for example "CSC 101: Computer Science I, 3 credits").
- Keep it under 120 words. No headings. Do not mention databases, tools or the FACTS.
- Do not recommend courses. If the FACTS say nothing was found, say so kindly.
- If the FACTS say something must be confirmed with an adviser or the Registrar, keep that advice."""
_STRICT_CODE_RE = re.compile(r"\b([A-Z]{2,4})\s?-?(\d{3}[A-Z]?)\b")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_WORD_NUMBERS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                 "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12"}
_CALENDAR_WORDS = re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|"
                             r"december|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)


def _natural_enabled() -> bool:
    return os.getenv("UAIR_NATURAL", "1").strip().lower() not in ("0", "no", "false", "off")


def _numbers(text: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n.lstrip("0") or "0" for n in _NUMBER_RE.findall(text)}


_GRADE_RE = re.compile(r"\b(?:grade|got|earned|received|scored)\b[^.\n]{0,20}?\b([A-D][+-]?|F)(?![\w+-])")


def _ungrounded(reply: str, facts: str, question: str = "") -> list[str]:
    """Things in the reply that the facts do not contain (empty list = grounded).

    Course codes, numbers and dates the student typed in the question count as known: repeating
    "Spring 2027" or "CSC 101" back to them adds nothing new."""
    missing = []
    facts = f"{facts}\n{question}"
    fact_codes = {f"{a} {b}" for a, b in _STRICT_CODE_RE.findall(facts.upper())}
    missing += [f"{a} {b}" for a, b in _STRICT_CODE_RE.findall(reply) if f"{a} {b}" not in fact_codes]
    fact_numbers = _numbers(facts)
    missing += [n for n in _numbers(_STRICT_CODE_RE.sub(" ", reply)) if n not in fact_numbers]
    names = re.findall(r"\b(?:Professor|Prof\.|Dr\.|Instructor)\s+([A-Z][\w'-]+)", reply)
    missing += [n for n in names if n.lower() not in facts.lower()]
    fact_emails = {e.lower() for e in _EMAIL_RE.findall(facts)}
    missing += [e for e in _EMAIL_RE.findall(reply) if e.lower() not in fact_emails]
    # Letter grades ("you got an A", "a grade of B+") must appear in the facts as grades.
    for g in _GRADE_RE.findall(reply):
        if not re.search(rf"(?<![\w+-]){re.escape(g)}(?![\w+-])", facts):
            missing.append(g)
    fact_words = {w.lower() for w in _CALENDAR_WORDS.findall(facts)}
    missing += [w for w in _CALENDAR_WORDS.findall(reply) if w.lower() not in fact_words
                and (w.lower() != "may" or re.search(r"\bMay\s+\d", reply))]   # "may" is usually not the month
    low_facts = facts.lower()
    for word, digit in _WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b", reply, re.I) and digit not in fact_numbers and \
                not re.search(rf"\b{word}\b", low_facts):
            missing.append(word)
    return missing


_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def _spell_dates(text: str) -> str:
    """2026-11-02 -> Monday, November 2, 2026, so the reply can use normal dates and still be checked."""
    def spell(m):
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return m[0]
        return f"{d:%A}, {d:%B} {d.day}, {d.year}"
    return _ISO_DATE_RE.sub(spell, text)


def _clarify(facts: str) -> str:
    """Spell out template shorthand that a small model misreads."""
    facts = _spell_dates(facts)
    return re.sub(r"\b([A-Z]{2,4} \d{3}[A-Z]?) \(may be concurrent\)",
                  r"\1 (only \1 may also be taken in the same semester)", facts)


_CREDIT_LINE_RE = re.compile(r"\b([A-Z]{2,4} \d{3}[A-Z]?)\b[^\n]*?\b(\d+(?: (?:or|to) \d+)?) credits?\b")


def _dropped_credits(reply: str, facts: str) -> list[str]:
    """Courses the reply names without the credits the facts list for them ("CSC 343 credits")."""
    credits = {}
    for code, amount in _CREDIT_LINE_RE.findall(facts):
        credits.setdefault(code, re.findall(r"\d+", amount))
    missing = []
    found = list(_STRICT_CODE_RE.finditer(reply))
    for i, m in enumerate(found):
        code = f"{m[1]} {m[2]}"
        if code not in credits:
            continue
        end = found[i + 1].start() if i + 1 < len(found) else len(reply)
        part = reply[m.end():end].split("\n")[0]
        if not all(re.search(rf"\b{n}\b", part) for n in credits[code]):
            missing.append(f"{code} credits")
    return missing


def _naturalize(question: str, facts: str) -> tuple[str | None, str]:
    """(natural reply or None, why it was not used)."""
    facts = _clarify(facts)
    if not facts.strip() or len(facts) > 8000:
        return None, "facts empty or too long"
    messages = [{"role": "system", "content": NATURAL_PROMPT},
                {"role": "user", "content": f"Student question: {question.strip()}\n\nFACTS:\n{facts}"}]
    try:
        reply = _call_ollama(messages, [], num_predict=400, model=NATURAL_MODEL)
    except Exception as exc:
        return None, f"Qwen error ({type(exc).__name__})"
    text = _clean_model_answer(reply.get("content"))
    if not text or len(text) > 1500:
        return None, "reply empty, too long or showed reasoning"
    missing = _ungrounded(text, facts, question) + _dropped_credits(text, facts)
    if missing:
        return None, "reply had details not in the database result: " + ", ".join(sorted(set(missing))[:5])
    return text, ""


# Degree audits mix "all required", "choose one" and concentration rules that a 4B model easily misstates,
# so their verified template is shown as is.
NATURAL_SKIP = {"get_my_requirements"}
# "CSC 347 was not found in the catalog" is already plain; reworded, Qwen turned it into "you are not eligible".
_NOT_FOUND_RE = re.compile(r"\bwas not found in the available\b")


def _policy_sources(facts: str) -> str:
    """Source lines of policy excerpts, added under a reworded policy answer (catalog and section)."""
    seen = []
    for m in re.finditer(r"Source: ([^;\n]+); Section: ([^;\n]+)", facts):
        line = f"{m[1].strip()}, {m[2].strip()}"
        if line not in seen:
            seen.append(line)
    return ("\n\nSource: " + "; ".join(seen) + ". This is catalog text; confirm how it applies to you with the "
            "Registrar or your adviser.") if seen else ""


def ask(question: str, banner_id: str | None = None) -> dict:
    """For a mock student, return answer/courses/tools_used/data_note.

    Production must pass a VERIFIED student identity from university SSO.
    A mock Banner ID provided here is NOT real authentication.

    With UAIR_ROUTER=clef, Clef-flash picks the tool first (see clef_router.py); the router's
    decision is added to data_note.

    Answers are reworded by Qwen into natural language (see _naturalize). When that happens the verified
    template answer is kept under "details".
    """
    decision = None
    if clef_router.enabled() and isinstance(question, str) and question.strip() and len(question) <= 2000:
        decision = clef_router.route(question.strip(), authenticated=banner_id is not None)
    result = _ask(question, banner_id, decision)
    if (_natural_enabled() and result["tools_used"] and not NATURAL_SKIP & set(result["tools_used"])
            and "technical error" not in result["data_note"].lower()
            and not _NOT_FOUND_RE.search(result["answer"])):
        natural, why = _naturalize(question, result["answer"])
        if natural and "search_policy" in result["tools_used"]:
            natural += _policy_sources(result["answer"])
        if natural:
            result["details"] = result["answer"]
            result["answer"] = natural
            result["data_note"] += " Reply worded by Qwen and checked against the database result."
        elif why:
            result["data_note"] += f" Showing the database result as is ({why})."
    if decision:
        result["data_note"] = f"{result['data_note']} {clef_router.describe(decision)}".strip()
    return result


def _ask(question: str, banner_id: str | None = None, decision: dict | None = None) -> dict:
    if not isinstance(question, str) or not question.strip():
        return _output("Please enter a question.", [], [], "No lookup performed.")
    chat = _small_talk(question, banner_id is not None)
    if chat:
        return _output(chat, [], [], "Greeting; no lookup needed.")

    # ============================================================
    # PUBLIC SESSION PRIVACY PROTECTION
    # Block requests for personal academic records before Qwen3
    # or PostgreSQL is contacted.
    # ============================================================

    if banner_id is None:
        q = question.casefold()

        personal = bool(
            re.search(r"\b(my|mine|i|me)\b", q)
        )

        private = bool(
            re.search(
                r"\b("
                r"transcript|grades?|gpa|"
                r"academic profile|academic standing|class standing|"
                r"earned credits|completed courses|"
                r"courses i have taken|degree progress|"
                r"my requirements|am i eligible"
                r")\b",
                q
            )
        )

        # Recognize personal completed/in-progress course requests.
        # Examples:
        # "What courses have I completed?"
        # "Which courses am I currently taking?"
        course_status_request = (
            _requested_course_status(question) is not None
        )

        if (personal and private) or course_status_request:
            return _output(
                "Please log in to access your personal "
                "academic transcript, grades, and completed courses.",
                [],
                [],
                "Student authentication required. "
                "No private records accessed."
            )

    if len(question) > 2000:
        return _output("Please shorten your question.", [], [], "No lookup performed.")
    if banner_id is not None and not re.fullmatch(r"MOCK\d{4}", str(banner_id).upper().strip()):
        return _output("Only mock student IDs are allowed in this demo.", [], [], "No student record accessed.")

    # Mock login context is only for a single student; don't provide someone else's records.
    other_ids = set(re.findall(r"\bMOCK\d{4}\b", question.upper()))
    if other_ids and (not banner_id or other_ids - {str(banner_id).upper().strip()}):
        if re.search(r"\b(grades?|transcript|profile|courses? completed|student records?)\b", question.lower()):
            return _output("I can only access the currently authenticated student's records.",
                           [], [], "No other student's private data was accessed.")

    # A confident router decision can end the request before any database or Qwen call.
    routed = None
    if decision and decision.get("route") and decision["confidence"] >= clef_router.min_confidence():
        routed = decision["route"]
        if routed == clef_router.OUT_OF_SCOPE:
            return _output(OUT_OF_SCOPE_ANSWER, [], [], "Out of scope; no lookup needed.")
        if routed == clef_router.NEEDS_LOGIN:
            return _output(LOGIN_ANSWER, [], [], "Student authentication required. No private records accessed.")

    conn = None
    executed: list[str] = []
    codes: set[str] = set()
    evidence: list[tuple[str, Any, dict]] = []
    failures: list[str] = []
    status = _requested_course_status(question) if banner_id else None
    try:
        general_tools, login = _db_module()
        advisor = login(str(banner_id).upper().strip()) if banner_id else general_tools()
        if advisor is None:
            return _output("Mock student not found.", [], [], "No student record accessed.")
        conn = advisor.conn
        names = GENERAL_NAMES | (STUDENT_NAMES if banner_id else set())
        registry = {name: getattr(advisor, name) for name in names}
        specs = TOOLS_GENERAL + (TOOLS_STUDENT if banner_id else []) + [NOT_ACADEMIC_SPEC]
        system = (PROMPT + "\nAlways select a database tool for requested academic facts. "
                  "For topic searches select search_courses. For schedules select find_sections. "
                  "For personal eligibility (have I met prerequisites) use check_eligibility, "
                  "NOT get_prerequisites. For graduation status use get_my_requirements. "
                  "For policy answers use search_policy; for my profile use get_my_profile. "
                  "For withdrawal deadlines select get_calendar_dates with keyword='withdraw', "
                  "term, calendar and part_of_term. If tool arguments are rejected, correct and retry. "
                  "For last-day-of-classes questions use get_calendar_dates with term, calendar, part_of_term "
                  "and keyword='Last Day of Classes'. For first-day-of-classes questions use a relevant keyword such as first day. "
                  "and provide term, calendar, part_of_term. "
                  "For policies use a specific search phrase based on the user's topic (e.g., 'transfer credit' "
                  "for transfers from another college). Avoid generic 'credit' searches. "
                  "Only report facts found in tool results. No course recommendations. "
                  f"If the question is not about Utica University academics at all, call {NOT_ACADEMIC}.")
        today = _today()
        system += (f"\nToday is {today.isoformat()}. The current term is {_current_term(today)} and the next term is "
                   f"{_next_term(today)}. Use these for 'this semester', 'next semester', 'this fall' or 'spring'.")
        all_specs = specs
        if routed in ("get_calendar_dates", "find_sections", "get_program_requirements"):
            pre = _prefill(routed, question, today)
            if _prefill_complete(routed, pre):
                # Python read every needed argument from the question: run the tool without Qwen.
                result = registry[routed](**_validate_args(registry[routed], pre))
                if isinstance(result, dict) and result.get("error"):
                    raise RuntimeError(str(result["error"]))
                answer, rel = _render_result(routed, result, pre, question)
                return _output(answer, rel if rel is not None else sorted(_extract_codes(result)), [routed],
                               "Based on PostgreSQL tool results (mock data); arguments read from the question.")
        if routed in registry:
            spec = next(s for s in specs if s["function"]["name"] == routed)
            if not spec["function"]["parameters"]["properties"]:
                # get_my_profile / get_my_requirements take no arguments: run them without Qwen.
                result = registry[routed]()
                if isinstance(result, dict) and result.get("error"):
                    raise RuntimeError(str(result["error"]))
                answer, rel = _render_result(routed, result, {}, question)
                return _output(answer, rel if rel is not None else sorted(_extract_codes(result)), [routed],
                               "Based on PostgreSQL tool results (mock data).")
            # Qwen only fills in the arguments for the tool the router picked.
            specs = [spec]
            system += f"\nThe request router selected the tool {routed}. Call {routed} with correct arguments."
        messages = [{"role": "system", "content": system}, {"role": "user", "content": question.strip()}]
        no_tool_retries = 0
        for _ in range(7):
            reply = _call_ollama(messages, specs)
            calls = reply.get("tool_calls") or []
            if not isinstance(calls, list):
                calls = []

            if not calls:
                if not evidence and no_tool_retries < 2:
                    no_tool_retries += 1
                    messages.append({"role": "assistant", "content": str(reply.get("content") or "")})
                    messages.append({"role": "user", "content": (
                        "No verified lookup has occurred. Choose and CALL an appropriate available "
                        "database tool with correct arguments. Do not answer from model knowledge. "
                        f"If the question is not about Utica University academics, call {NOT_ACADEMIC}.")})
                    continue
                if not evidence:
                    # Qwen had two retries. Python can now use a very small,
                    # explicit fallback for unambiguous authenticated requests.
                    fallback = _python_tool_fallback(
                        question, authenticated=banner_id is not None
                    ) or _date_schedule_fallback(question)
                    if fallback is not None:
                        tool_name, proposed_args = fallback
                        # Use exactly the registry available to this session;
                        # no direct DB access and no public-to-private escalation.
                        if tool_name in registry:
                            try:
                                tool_args = _validate_args(
                                    registry[tool_name], proposed_args
                                )
                                db_result = registry[tool_name](**tool_args)
                                if isinstance(db_result, dict) and db_result.get("error"):
                                    raise RuntimeError(str(db_result["error"]))
                                # Reuse the same formatting rules as regular calls.
                                answer, relevant_codes = _render_result(
                                    tool_name, db_result, tool_args, question
                                )
                                if relevant_codes is None:
                                    relevant_codes = sorted(_extract_codes(db_result))
                                return _output(
                                    answer,
                                    relevant_codes,
                                    [tool_name],
                                    "Python fallback after Qwen tool-selection failure; "
                                    "based on authorized mock PostgreSQL records.",
                                )
                            except Exception as exc:
                                failures.append(
                                    f"Python fallback failed: {type(exc).__name__}: {exc}"
                                )

                    note = "No successful database lookup was performed."
                    if failures:
                        note += " Tool validation/execution issue: " + failures[-1][:160]
                    else:
                        note += (" Qwen did not select an executable database tool "
                                 "and no approved fallback was available.")
                    return _output("I could not complete a verified database lookup.", [], [], note)

                last_name, last_result, last_args = evidence[-1]
                answer, relevant_codes = _render_result(last_name, last_result, last_args, question)
                if relevant_codes is not None:
                    codes = set(relevant_codes)
                return _output(answer, codes, executed, "Based on PostgreSQL tool results (mock data).")

            messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
            had_error = False
            for call in calls:
                fn_call = call.get("function") or {} if isinstance(call, dict) else {}
                name = fn_call.get("name", "")
                args: dict = {}
                if name == NOT_ACADEMIC and not evidence:
                    return _output(OUT_OF_SCOPE_ANSWER, [], [], "Out of scope; no lookup needed.")
                if name not in registry:
                    result = {"error": "Tool unavailable for this student session."}
                    had_error = True
                    failures.append(result["error"])
                else:
                    try:
                        args = _validate_args(registry[name], fn_call.get("arguments", {}))
                        if name in ("get_calendar_dates", "find_sections", "get_program_requirements", "get_my_courses"):
                            args = _merge_prefill(name, args, question)   # fix the term, fill missing fields
                        if name == "get_calendar_dates":
                            if not all(args.get(key) for key in ("term", "calendar", "part_of_term")):
                                raise ValueError("Calendar needs term, calendar, part_of_term")
                            if "withdraw" in question.lower() and "withdraw" not in str(args.get("keyword", "")).lower():
                                raise ValueError("For withdrawal question include keyword='withdraw'")
                        # Eligibility asks whether THIS student has satisfied
                        # prerequisites; generic prerequisite lookup is insufficient.
                        if (name == "get_prerequisites" and banner_id and
                                re.search(r"\b(have i|am i|can i|eligible|do i meet|did i meet)\b", question.lower())):
                            raise ValueError(
                                "Personal prerequisite eligibility requires check_eligibility, "
                                "not get_prerequisites. Choose the student-bound tool."
                            )
                        if name == "get_my_courses" and status:
                            args["status"] = status
                        result = registry[name](**args)
                        if isinstance(result, dict) and result.get("error"):
                            raise RuntimeError(str(result["error"]))
                        executed.append(name)
                        evidence.append((name, result, args))
                        codes.update(_extract_codes(result))
                        if name == "get_my_courses":
                            answer, rows_codes = _format_transcript(result, status)
                            return _output(answer, rows_codes, executed, "Based on this mock student's database records.")
                                                # Every tool result is formatted by Python (_render_result), so a second
                        # Qwen round only adds time. Return right after the first successful lookup.
                        answer, rel = _render_result(name, result, args, question)
                        return _output(answer, rel if rel is not None else sorted(codes), executed,
                                       "Based on PostgreSQL tool results (mock data).")
                    except Exception as exc:
                        result = {"error": f"{type(exc).__name__}: {exc}"}
                        failures.append(result["error"])
                        had_error = True
                messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result, ensure_ascii=False, default=str)[:25000]})
            if had_error:
                specs = all_specs   # the router's tool was rejected: let Qwen choose among all tools again
                messages.append({"role": "user", "content": (
                    "A tool call was rejected. Read the error, correct the tool arguments, "
                    "and make another tool call. Do not guess facts.")})

        if evidence:
            name, item, args = evidence[-1]
            answer, relevant_codes = _render_result(name, item, args, question)
            if relevant_codes is not None:
                codes = set(relevant_codes)
            return _output(answer, codes, executed,
                           "Tool-call limit reached; facts from retrieved database records.")
        return _output("No verified database lookup could be completed.", [], [],
                       "Tool-call limit reached. " + (failures[-1][:160] if failures else ""))
    except Exception as exc:
        return _output("Unable to connect to Ollama or PostgreSQL.", codes, executed,
                       f"Technical error ({type(exc).__name__}): {str(exc)[:160]}")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="UAIR local Qwen3 academic agent")
    parser.add_argument("--banner-id", default=None, help="Mock ID e.g. MOCK0003")
    args = parser.parse_args()
    print(f"UAIR agent. Model: {MODEL}. Student: {args.banner_id or 'public-only'}")
    print("Type 'quit' to exit.")
    while True:
        try:
            question = input("Student> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question.lower() in ("quit", "exit"):
            break
        print(json.dumps(ask(question, args.banner_id), indent=2, ensure_ascii=False))
