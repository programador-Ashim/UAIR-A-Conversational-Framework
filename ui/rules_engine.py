"""Rule-based answer engine (backup).

Used when the Qwen3 agent (ai_agent/agent.py) is not available - Ollama not running, model not pulled - or when the
agent could not complete a database lookup. It picks a tool from database/tools.py by keywords and formats the result.
Every fact comes from the database. It states facts only and gives no recommendations (database/TOOLS.md rules).

get_answer(question, history, t) -> dict with text, sources, confidence, needs_advisor, advisor_note, follow_ups, tools_used
  t = database.tools.AdvisorTools already bound to the signed-in student.
"""
import re

CURRENT_TERM, NEXT_TERM = "Fall 2026", "Spring 2027"
TERMS = ["Fall 2026", "Spring 2027"]
DONE = ("completed", "transfer")
CODE_RE = re.compile(r"\b([A-Za-z]{2,4})\s*-?\s*(\d{3}[A-Za-z]?)\b")
STOP = {"can", "i", "take", "the", "a", "an", "course", "class", "is", "there", "what", "about", "tell", "me", "on", "in", "for", "do",
        "my", "am", "eligible", "to", "allowed", "prerequisites", "prereqs", "prerequisite", "of", "who", "teaches", "when", "offered",
        "does", "it", "need", "needs", "any", "courses", "classes", "please", "how", "with", "be", "will", "you",
        "able", "sign", "up", "register", "enroll", "into", "could", "would", "like", "want", "get"}
WEEKDAYS = {"monday": "M", "tuesday": "T", "wednesday": "W", "thursday": "R", "friday": "F", "saturday": "S"}
STATUS_ICON = {"completed": "✅ done", "transfer": "✅ transfer", "in_progress": "🔄 in progress", "not_passed": "❌ not passed", "not_taken": "⬜ not taken"}


# ------------------------------------------------------------------ helpers
class Ctx:
    """Collects sources and tool calls while one answer is built."""

    def __init__(self, t):
        self.t, self.sources, self.calls = t, [], []

    def call(self, name, *args, **kw):
        shown = ", ".join([repr(a) for a in args] + [f"{k}={v!r}" for k, v in kw.items() if v is not None])
        self.calls.append(f"{name}({shown})")
        return getattr(self.t, name)(*args, **kw)

    def src(self, title, kind):
        if title not in [s["title"] for s in self.sources]:
            self.sources.append({"title": title, "kind": kind})


def answer(ctx, text, confidence="high", follow_ups=(), advisor=None):
    return {"text": text, "sources": ctx.sources, "confidence": confidence, "needs_advisor": bool(advisor),
            "advisor_note": advisor or "", "follow_ups": list(follow_ups)[:3], "tools_used": ctx.calls}


def codes_in(q):
    return [f"{a.upper()} {b.upper()}" for a, b in CODE_RE.findall(q)]


def term_in(q):
    ql = q.lower()
    if "fall" in ql or "this semester" in ql or "this term" in ql or "current" in ql:
        return CURRENT_TERM
    if "spring" in ql or "next" in ql:
        return NEXT_TERM
    return None


def find_course(ctx, q, level):
    """Course code from the question, or the best title match (e.g. 'Deep Learning'). Returns (code, matched_by_name)."""
    found = codes_in(q)
    if found:
        return found[0], False
    words = [w for w in re.findall(r"[A-Za-z+#]+", q.lower()) if w not in STOP]
    if not words:
        return None, False
    res = ctx.call("search_courses", " ".join(words), level=level, limit=3)
    if res.get("courses"):
        return res["courses"][0]["course_code"], True
    return None, False


def t12(hhmm):
    if not hhmm:
        return "TBA"
    h, m = map(int, hhmm.split(":")[:2])
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


def meeting_text(s):
    if not s.get("meetings"):
        return "no meeting time (online/asynchronous or TBA)"
    parts = []
    for m in s["meetings"]:
        where = " ".join(x for x in (m.get("building"), m.get("room")) if x)
        parts.append(f"{m.get('days') or 'TBA'} {t12(m.get('start_time'))}-{t12(m.get('end_time'))}" + (f", {where}" if where else ""))
    return "; ".join(parts)


def is_grad(profile):
    return profile.get("level") == "graduate"


# ------------------------------------------------------------------ intents
def do_profile(ctx, q, p):
    progs = [x for x in p["programs"] if x["program_type"] != "general_education"]
    lines = [f"**{p['first_name']} {p['last_name']}** ({p['banner_id']}), {p['level']}, entered {p['entry_term']}."]
    for x in progs:
        name = x["program"] or "(not in our database)"
        lines.append(f"- {x['program_type'].replace('_', ' ').title()}: {name}" + (f" - {x['program_detail']}" if x["program_detail"] and x["program_detail"] != x["program"] and x["program_type"] != "major" else ""))
    lines.append(f"\n| Credits earned | In progress | Required | Still needed |\n|---|---|---|---|\n"
                 f"| {p['credits_earned']} | {p['credits_in_progress']} | {p['credits_required']} | {p['credits_remaining']} |")
    if p.get("class_standing"):
        nxt = next(((n, c) for n, c in (("Sophomore", 27), ("Junior", 57), ("Senior", 87)) if p["credits_earned"] < c), None)
        gap = f" You need **{nxt[1] - p['credits_earned']}** more earned credit(s) to reach {nxt[0]} ({nxt[1]})." if nxt else ""
        lines.append(f"\nClass standing: **{p['class_standing']}** (based on credits earned; in-progress credits do not count yet).{gap}")
    if p.get("note"):
        lines.append(f"\n_{p['note']}_")
    if p.get("minor_note"):
        lines.append(f"\n_{p['minor_note']}_")
    ctx.src("Your academic record (mock student)", "record")
    return answer(ctx, "\n".join(lines), follow_ups=["What do I still need to graduate?", "Show my courses", "What can I take next semester?"],
                  advisor=p.get("minor_note"))


def group_summary(g):
    """(label, done?, lines) for one requirement group."""
    cs = g["courses"]
    rule = (g.get("rule") or "").lower()
    alts = {}
    for c in cs:
        if c.get("alternative_set"):
            alts.setdefault(c["alternative_set"], []).append(c)
    if rule.startswith("choose") and not alts:
        done = any(c["status"] in DONE for c in cs)
        ip = [c for c in cs if c["status"] == "in_progress"]
    else:
        singles = [c for c in cs if not c.get("alternative_set")]
        done = all(c["status"] in DONE for c in singles) and all(any(c["status"] in DONE for c in a) for a in alts.values())
        ip = [c for c in cs if c["status"] == "in_progress"]
    name = g["group"] + (f" - {g['sub_group']}" if g.get("sub_group") else "")
    return name, done, ip


def do_remaining(ctx, q, p):
    r = ctx.call("get_my_requirements")
    sp = r["student_progress"]
    ctx.src("Your academic record (mock student)", "record")
    ctx.src("Program requirements (catalog, team database)", "program")
    out = [f"You have **{sp['credits_earned']} of {sp['credits_required']}** credits earned, **{sp['credits_in_progress']}** in progress, "
           f"so **{sp['credits_remaining']}** are still needed (in-progress credits count only after you pass)."]
    for prog in r["programs"]:
        if prog["program"].startswith("General Education"):
            continue
        out.append(f"\n**{prog['program']}**\n\n| Requirement | Rule | Status | Still to do |\n|---|---|---|---|")
        for g in prog["groups"]:
            name, done, ip = group_summary(g)
            cs = g["courses"]
            if done:
                status, todo = "✅ done", "-"
            elif (g.get("rule") or "").lower().startswith("choose") and not any(c.get("alternative_set") for c in cs):
                status = "🔄 in progress" if ip else "⬜ open"
                todo = ", ".join(c["course_code"] for c in ip) + " (in progress)" if ip else "one of: " + ", ".join(c["course_code"] for c in cs)
            else:
                missing = [c["course_code"] for c in cs if c["status"] not in DONE and c["status"] != "in_progress" and not c.get("alternative_set")]
                alt_open = {}
                for c in cs:
                    if c.get("alternative_set"):
                        alt_open.setdefault(c["alternative_set"], []).append(c)
                for a in alt_open.values():
                    if not any(c["status"] in DONE + ("in_progress",) for c in a):
                        missing.append(" or ".join(c["course_code"] for c in a))
                status = "🔄 in progress" if ip and not missing else "⬜ open"
                todo = ", ".join(missing) if missing else ""
                if ip:
                    todo = (todo + "; " if todo else "") + ", ".join(c["course_code"] for c in ip) + " in progress"
            rule_txt = "all required (one of each 'or' pair)" if any(c.get("alternative_set") for c in cs) else (g.get("rule") or "")
            out.append(f"| {name} | {rule_txt} | {status} | {todo} |")
    gen = [p_ for p_ in r["programs"] if p_["program"].startswith("General Education")]
    if gen:
        out.append("\n_General Education: this list shows only Gen Ed courses you have taken; use the catalog rules for the remaining areas._")
    notes = [n for n in r.get("notes", []) if not n.startswith("Gen Ed lists")]
    if notes:
        out.append("\n" + "\n".join(f"_{n}_" for n in notes))
    advisor = "Minor requirements are not in our database - ask your adviser." if any("Minor" in n for n in notes) else None
    return answer(ctx, "\n".join(out), follow_ups=["What can I take next semester?", "Show my courses", "Thesis or project?" if is_grad(p) else "What concentrations are there?"],
                  advisor=advisor)


def eligibility_lines(e):
    st = e["prerequisite_status"]
    head = {"no_prerequisites": "has **no prerequisites**, so you can take it.",
            "met": "- you **meet the prerequisites**.",
            "met_if_taken_concurrently": "- you can take it **only if you take the missing course in the same term** (the catalog allows it at the same time).",
            "not_met": "- you **do not meet the prerequisites yet**.",
            "cannot_verify": "- I **can't verify** this from your transcript (a placement test, permission or standing decides)."}[st]
    lines = [f"**{e['course_code']} {e['title']}** {head}"]
    hist = e.get("student_history_for_this_course") or []
    if e.get("already_passed"):
        return [f"You have **already passed {e['course_code']} {e['title']}**, so you do not need to take it again."]
    elif any(h["status"] == "in_progress" for h in hist):
        lines.insert(0, f"You are **taking {e['course_code']} now** ({next(h['term'] for h in hist if h['status'] == 'in_progress')}).\n")
    for o in e.get("options", []):
        items = []
        for it in o["all_of"]:
            if "course" in it:
                mark = "✅" if it["met"] else ("🔄" if it["student_status"] == "in_progress" else "❌")
                extra = " (may be taken at the same time)" if it.get("may_be_taken_concurrently") else ""
                items.append(f"{mark} {it['course']} {it['title']} - {it['student_status'].replace('_', ' ')}{extra}")
            else:
                items.append(f"❔ {it['condition']} - cannot be checked from the transcript")
        label = f"Option {o['option']} (all of these)" if len(e["options"]) > 1 else "Prerequisites (all of these)"
        lines.append(f"\n{label}:\n" + "\n".join(f"- {x}" for x in items))
    if e.get("corequisites"):
        lines.append("\nCorequisites: " + ", ".join(f"{c['course']} ({c['student_status'].replace('_', ' ')})" for c in e["corequisites"]))
    if e.get("already_passed") or any(h["status"] == "in_progress" for h in hist):
        pass
    elif hist:
        h = "; ".join(f"{x['term']} {x['status']}" + (f" ({x['grade']})" if x.get("grade") else "") for x in e["student_history_for_this_course"])
        lines.append(f"\n_Your history with this course: {h}._")
    lines.append("\n_In-progress courses do not count until you pass them. A grade of D or better is assumed to count; confirm if a minimum grade applies._")
    return lines


def sections_lines(ctx, code, term=None):
    res = ctx.call("find_sections", course_code=code, term=term)
    ctx.src(f"Class schedule {', '.join(res.get('terms_in_database', TERMS))} (team database)", "schedule")
    if not res.get("sections"):
        return [f"\n**When it runs:** {res.get('message', 'No section listed.')}"], False
    rows = ["\n**Sections listed:**\n\n| Term | CRN | Type | Meets | Instructor | Delivery |\n|---|---|---|---|---|---|"]
    for s in res["sections"][:10]:
        rows.append(f"| {s['term']} | {s['crn']} | {s.get('schedule_type') or ''} | {meeting_text(s)} | {s.get('instructor') or 'TBA'} | {s.get('delivery') or ''} |")
    rows.append(f"\n_{res.get('note_seats', '')}_")
    return rows, True


def do_eligibility(ctx, q, p):
    many = list(dict.fromkeys(codes_in(q)))
    if len(many) > 1:                       # "Can I take CSC 303 and CSC 343?" -> one answer per course
        parts = [one_eligibility(ctx, c, p) for c in many[:4]]
        worst = "high" if all(x["confidence"] == "high" for x in parts) else "medium"
        notes = [x["advisor_note"] for x in parts if x["needs_advisor"]]
        return answer(ctx, "\n\n---\n\n".join(x["text"] for x in parts), worst,
                      ["What do I still need to graduate?", "What can I take next semester?"], notes[0] if notes else None)
    return one_eligibility(ctx, q, p)


def one_eligibility(ctx, q, p):
    code, by_name = find_course(ctx, q, p["level"])
    if not code:
        return answer(ctx, "Which course do you mean? Please give the course code, for example **CSC 322**.", "low")
    e = ctx.call("check_eligibility", code)
    if not e.get("found"):
        return answer(ctx, f"I can't find **{code}** in the catalog data. Check the code and try again.", "low")
    ctx.src(f"Course catalog: {code} (team database)", "catalog")
    ctx.src("Your academic record (mock student)", "record")
    lines = (["_I matched your question to this course by its title._\n"] if by_name else []) + eligibility_lines(e)
    if e["prerequisite_status"] == "not_met":           # one step down the chain: what the missing courses need
        missing = list(dict.fromkeys(it["course"] for o in e["options"] for it in o["all_of"]
                                     if "course" in it and not it["met"] and it["student_status"] != "in_progress"))
        chain = []
        for m in missing[:3]:
            sub = ctx.call("check_eligibility", m)
            if sub.get("found"):
                need = [f"{it['course']} - {it['student_status'].replace('_', ' ')}" for o in sub["options"] for it in o["all_of"] if "course" in it]
                st_txt = {"met": "you meet its prerequisites", "no_prerequisites": "it has no prerequisites",
                          "met_if_taken_concurrently": "you can take it with its missing course in the same term",
                          "not_met": "you do not meet its prerequisites yet", "cannot_verify": "a placement test or permission decides"}[sub["prerequisite_status"]]
                chain.append(f"- **{m}**: {st_txt}" + (f" (needs {', '.join(need)})" if need else "") + ".")
        if chain:
            lines.append("\n**Next step in the chain:**\n" + "\n".join(chain))
    c = ctx.call("get_course", code)
    if c.get("meets_with"):
        partner = next((x for x in ctx.call("get_my_courses")["courses"] if x["course_code"] == c["meets_with"]), None)
        if partner and partner["status"] in DONE:
            lines.insert(0, f"⚠️ You already passed **{partner['course_code']}**, which is cross-listed with {code}. "
                            "You cannot get credit for both, so this course would give you **no extra credit**.\n")
        else:
            lines.append(f"\n_Cross-listed (meets with) **{c['meets_with']}**. {c.get('meets_with_note') or 'You cannot get credit for both.'}_")
    if (c.get("level") == "graduate") != is_grad(p):
        lines.append(f"\n_Note: this is a **{c.get('level')}** course and you are an {p['level']} student._")
    sec, has = sections_lines(ctx, code)
    lines += sec
    st = e["prerequisite_status"]
    advisor = None
    if st == "cannot_verify":
        advisor = "A placement test, permission or standing decides this - check with your adviser or the department."
    elif (c.get("level") == "graduate") != is_grad(p):
        advisor = "Taking a course at another level needs your adviser's approval."
    conf = "high" if st in ("met", "not_met", "no_prerequisites") and not by_name else "medium"
    return answer(ctx, "\n".join(lines), conf, [f"What is {code} about?", "What do I still need to graduate?", "What can I take next semester?"], advisor)


def do_course(ctx, q, p):
    code, by_name = find_course(ctx, q, p["level"])
    if not code:
        return do_search(ctx, q, p)
    c = ctx.call("get_course", code)
    if not c.get("found"):
        return answer(ctx, f"I can't find **{code}** in the catalog data.", "low")
    ctx.src(f"Course catalog: {code} (team database)", "catalog")
    lines = [f"**{c['course_code']} {c['title']}** - {c['credits']} credits, {c['level']}.", f"\n{c.get('description') or ''}"]
    pre = c.get("prerequisites", {})
    if pre.get("has_prerequisites"):
        opts = [" and ".join(it.get("course") or it.get("condition") for it in o["all_of"]) for o in pre["prerequisites"]]
        lines.append("\n**Prerequisites:** " + "  **or**  ".join(opts))
    else:
        lines.append("\n**Prerequisites:** none listed.")
    if c.get("meets_with"):
        lines.append(f"\n**Cross-listed with:** {c['meets_with']}" + (f" - {c['meets_with_note']}" if c.get("meets_with_note") else ""))
    sec, _ = sections_lines(ctx, code, term_in(q))
    lines += sec
    return answer(ctx, "\n".join(lines), "medium" if by_name else "high", [f"Can I take {code}?", f"Who teaches {code}?", "What do I still need to graduate?"])


def do_sections(ctx, q, p):
    ql = q.lower()
    code, by_name = (codes_in(q)[0], False) if codes_in(q) else (find_course(ctx, q, p["level"]) if re.search(r"who teaches|when is|sections? (of|for)", ql) else (None, False))
    term = term_in(q)
    if code:
        c = ctx.call("get_course", code)
        if not c.get("found"):
            return answer(ctx, f"I can't find **{code}** in the catalog data.", "low")
        ctx.src(f"Course catalog: {code} (team database)", "catalog")
        lines, has = sections_lines(ctx, code, term)
        return answer(ctx, f"**{code} {c['title']}**" + "\n".join(lines), "high" if has and not by_name else "medium",
                      [f"Can I take {code}?", f"What is {code} about?"])
    day = next((v for k, v in WEEKDAYS.items() if k in ql), None)
    online = "online" in ql or "on-line" in ql
    # tools.find_sections(delivery='online') matches '%online%' but the data says 'On-Line', so filter here instead
    res = ctx.call("find_sections", term=term or NEXT_TERM, day=day, limit=400)
    ctx.src(f"Class schedule {term or NEXT_TERM} (team database)", "schedule")
    subj = "MAT" if "math" in ql else "CSC"
    rows = [s for s in res.get("sections", []) if s["course_code"].startswith(subj) and s.get("credits")]
    if online:
        rows = [s for s in rows if "line" in (s.get("delivery") or "").lower()]
    if "evening" in ql or "night" in ql:
        rows = [s for s in rows if s.get("meetings") and all((m.get("start_time") or "00:00") >= "17:00" for m in s["meetings"])]
    if not rows:
        return answer(ctx, f"No {subj} sections match that in {term or NEXT_TERM}.", "medium")
    out = [f"**{subj} sections in {term or NEXT_TERM}**" + (" (online)" if online else "") + (" (evening)" if "evening" in ql else "") + (f" on {day}" if day else "") +
           f" - {len(rows)} found:\n\n| Course | CRN | Meets | Instructor | Delivery |\n|---|---|---|---|---|"]
    for s in rows[:15]:
        out.append(f"| {s['course_code']} {s['course_title']} | {s['crn']} | {meeting_text(s)} | {s.get('instructor') or 'TBA'} | {s.get('delivery') or ''} |")
    if len(rows) > 15:
        out.append(f"\n_Showing 15 of {len(rows)}. Ask about a specific course for its sections._")
    out.append("\n_Seat availability is not stored; check the live schedule._")
    return answer(ctx, "\n".join(out), "high", ["Can I take one of these?", "What do I still need to graduate?"])


CAL_WORDS = [("final", "Final Exams"), ("add", "Add/Drop"), ("drop", "Add/Drop"), ("withdraw", "Withdraw"), ("pass/fail", "Pass/Fail"),
             ("audit", "Pass/Fail"), ("spring break", "Spring Break"), ("october break", "October Break"), ("thanksgiving", "Thanksgiving"),
             ("break", "Break"), ("registration", "Registration Begins"), ("register", "Registration Begins"), ("commencement", "Commencement"),
             ("graduation", "Commencement"), ("degree", "Degree"), ("first day", "First Day"), ("start", "First Day"), ("begin", "First Day"),
             ("last day of class", "Last Day of Classes"), ("end", "Last Day of Classes"), ("grades due", "Final Grades"), ("midterm", "Mid Term")]


def do_calendar(ctx, q, p):
    ql = q.lower()
    term = term_in(q) or CURRENT_TERM
    kw = next((v for k, v in CAL_WORDS if k in ql), None)
    res = ctx.call("get_calendar_dates", term=term, calendar="online" if "online" in ql else "ground", part_of_term="1", keyword=kw)
    ctx.src(f"Academic calendar {term} (team database)", "calendar")
    ev = res.get("events", [])
    if not ev and kw:
        res = ctx.call("get_calendar_dates", term=term, calendar="ground", part_of_term="1")
        ev = res.get("events", [])
    if not ev:
        return answer(ctx, f"I found no calendar dates for {term}.", "low")
    out = [f"**{term} - full-term {'online' if 'online' in ql else 'on-ground'} classes**\n\n| Date | Event |\n|---|---|"]
    for e in ev[:20]:
        d = e["start_date"] + (f" to {e['end_date']}" if e.get("end_date") and e["end_date"] != e["start_date"] else "")
        out.append(f"| {d} | {e['event']} |")
    out.append("\n_Dates for 7-week or other parts of term can differ; ask if your class is not a full-term class._")
    return answer(ctx, "\n".join(out), "high", ["When are final exams?", "Last day to withdraw?", "When does Spring 2027 start?"])


def do_policy(ctx, q, p):
    res = ctx.call("search_policy", q, audience=p["level"], limit=3)
    ps = res.get("passages", [])
    other = False
    if not ps:
        res = ctx.call("search_policy", q, limit=3)
        ps = res.get("passages", [])
        other = bool(ps)
    if not ps:
        return answer(ctx, "I couldn't find a catalog policy about that. Please ask your adviser or the Registrar.", "low",
                      advisor="No matching policy was found in the catalog data.")
    out = ["Here is what the catalog says (quoted from the policy text):"]
    if other:
        out.insert(0, f"⚠️ I found no **{p['level']}** policy on this, so below is the closest policy from the other catalog. "
                      "It may not apply to you.\n")
    for x in ps[:2]:
        ctx.src(f"{x['source']} - {x['section']}", "policy")
        text = x["text"] if len(x["text"]) < 900 else x["text"][:900].rsplit(" ", 1)[0] + " ..."
        out.append(f"\n**{x['section']}** ({x['source']})\n\n> " + text.replace("\n", "\n> "))
    return answer(ctx, "\n".join(out), "medium", ["When is the last day to withdraw?", "What do I still need to graduate?"],
                  advisor="Policies can have exceptions - confirm your case with your adviser or the Registrar.")


def do_transcript(ctx, q, p):
    ql = q.lower()
    status = "in_progress" if any(w in ql for w in ("taking", "in progress", "current", "this semester", "enrolled")) else \
        "completed" if any(w in ql for w in ("completed", "passed", "finished")) else None
    res = ctx.call("get_my_courses", status=status)
    ctx.src("Your academic record (mock student)", "record")
    if not res["courses"]:
        return answer(ctx, "Your transcript has no courses yet." + (" You are admitted but have not started classes." if p["status"] == "admitted_not_started" else ""),
                      follow_ups=["Can I take CSC 101?", "When does Spring 2027 start?"])
    out = [f"**Your courses** ({res['count']}):\n\n| Term | Course | Grade | Status | Credits |\n|---|---|---|---|---|"]
    for c in res["courses"]:
        out.append(f"| {c['term']} | {c['course_code']} {c['title']} | {c.get('grade') or '-'} | {c['status'].replace('_', ' ')} | {c['credits']} |")
    out.append("\n_Only completed and transfer credits count toward credits earned; failed, withdrawn and in-progress do not._")
    return answer(ctx, "\n".join(out), "high", ["What do I still need to graduate?", "What can I take next semester?"])


def do_my_professors(ctx, q, p):
    """'Who is my professor?' -> instructors listed for the courses the student is taking now.
    The record does not store which section the student is in, so every listed section is shown and nothing is guessed."""
    res = ctx.call("get_my_courses", status="in_progress")
    ctx.src("Your academic record (mock student)", "record")
    if not res["courses"]:
        return answer(ctx, "You have no courses in progress, so there is no current professor to show.",
                      follow_ups=["Who teaches CSC 101?", "What courses have I completed?"])
    rows = ["| Course | Instructor(s) listed | Sections |\n|---|---|---|"]
    many = False
    for c in res["courses"]:
        secs = ctx.t.find_sections(course_code=c["course_code"], term=c["term"]).get("sections", [])
        names = sorted({s.get("instructor") or "TBA" for s in secs})
        many = many or len(secs) > 1
        rows.append(f"| {c['course_code']} {c['title']} ({c['term']}) | " + (", ".join(names) if secs else "no section listed") +
                    f" | {len(secs) or '-'} |")
    ctx.calls.append(f"find_sections(term=...) for {len(res['courses'])} courses")
    ctx.src(f"Class schedule {CURRENT_TERM} (team database)", "schedule")
    out = [f"Instructors listed for the courses you are taking now:\n"] + rows
    note = "\n_Your record does not store which section you are registered in"
    out.append(note + (", so courses with several sections show every instructor. Check your schedule in Banner for yours._" if many else "._"))
    return answer(ctx, "\n".join(out), "medium", ["What courses am I currently taking?", "Who teaches CSC 101?"])


def do_next(ctx, q, p):
    """Facts only (no recommendation): required courses not yet taken, with eligibility and whether a section is listed next term."""
    r = ctx.call("get_my_requirements")
    ctx.src("Your academic record (mock student)", "record")
    ctx.src("Program requirements (catalog, team database)", "program")
    ctx.src(f"Class schedule {NEXT_TERM} (team database)", "schedule")
    todo, seen = [], set()
    for prog in r["programs"]:
        if prog["program"].startswith("General Education"):
            continue
        for g in prog["groups"]:
            name, done, ip = group_summary(g)
            if done or (ip and (g.get("rule") or "").lower().startswith("choose") and not any(c.get("alternative_set") for c in g["courses"])):
                continue
            for c in g["courses"]:
                if c["status"] in ("not_taken", "not_passed") and c["course_code"] not in seen:
                    seen.add(c["course_code"])
                    todo.append((name, c))
    if not todo:
        return answer(ctx, "Every requirement group in your program is either done or in progress this term. "
                           "Check **What do I still need to graduate?** for remaining credits.", follow_ups=["What do I still need to graduate?"])
    rows = []
    for name, c in todo[:24]:
        e = ctx.t.check_eligibility(c["course_code"])
        s = ctx.t.find_sections(course_code=c["course_code"], term=NEXT_TERM)
        rows.append((name, c, e.get("prerequisite_status", "?"), s.get("count", 0), s.get("sections", [])))
    ctx.calls.append(f"check_eligibility(...) and find_sections(term='{NEXT_TERM}') for {len(rows)} courses")
    label = {"met": "✅ met", "no_prerequisites": "✅ none", "met_if_taken_concurrently": "🟡 if taken together", "not_met": "❌ not met", "cannot_verify": "❔ check"}
    rows.sort(key=lambda x: (x[2] not in ("met", "no_prerequisites", "met_if_taken_concurrently"), x[3] == 0))
    out = [f"Here are the courses you still need, whether you meet the prerequisites, and whether a **{NEXT_TERM}** section is listed. "
           "These are facts from your record and the schedule - choose with your adviser.\n",
           "| Course | Requirement | Prerequisites | Sections in " + NEXT_TERM + " |\n|---|---|---|---|"]
    for name, c, st, n, secs in rows:
        when = meeting_text(secs[0]) if n else "none listed"
        out.append(f"| {c['course_code']} {c['title']} | {name} | {label.get(st, st)} | {when}" + (f" (+{n - 1} more)" if n > 1 else "") + " |")
    if p.get("credits_in_progress"):
        out.append(f"\n_Assumes you pass your {p['credits_in_progress']} in-progress credits; prerequisites that are in progress now are counted as not met._")
    out.append("_\"None listed\" does not always mean the course is not offered; seats are not stored, so check the live schedule._")
    return answer(ctx, "\n".join(out), "medium", ["Can I take " + rows[0][1]["course_code"] + "?", "Show my courses", "When does registration begin?"],
                  advisor="The chatbot lists facts; your adviser approves your schedule.")


def do_culminating(ctx, q, p):
    if not is_grad(p):
        return answer(ctx, "The thesis (CSC 699) or project (CSC 698) is part of the **MS** program. Your BS program does not have this requirement.",
                      follow_ups=["What do I still need to graduate?"])
    mine = {c["course_code"]: c for c in ctx.call("get_my_courses")["courses"] if c["course_code"] in ("CSC 698", "CSC 699")}
    ctx.src("Your academic record (mock student)", "record")
    out = []
    if mine:
        c = list(mine.values())[0]
        route = "project" if c["course_code"] == "CSC 698" else "thesis"
        out.append(f"You are already on the **{route}** route: **{c['course_code']}** ({c['term']}, {c['status'].replace('_', ' ')}, {c['credits']} credits). "
                   "Switching would need your supervisor's and adviser's approval.\n")
    out.append("| | CSC 698 Project | CSC 699 Thesis |\n|---|---|---|")
    d = {}
    for code in ("CSC 698", "CSC 699"):
        c = ctx.call("get_course", code)
        ctx.src(f"Course catalog: {code} (team database)", "catalog")
        d[code] = c
    desc = lambda c: (c.get("description") or "").replace("\n", " ")[:260] + ("..." if len(c.get("description") or "") > 260 else "")
    out.append(f"| Credits | {d['CSC 698'].get('credits')} | {d['CSC 699'].get('credits')} |")
    out.append(f"| Catalog description | {desc(d['CSC 698'])} | {desc(d['CSC 699'])} |")
    out.append("\nThe MS rule: choose a thesis (CSC 699) or a software project (CSC 698); each is 6 credits in total.")
    return answer(ctx, "\n".join(out), "high" if mine else "medium", ["What do I still need to graduate?", "Show my courses"],
                  advisor="Your supervisor and adviser approve the thesis or project topic.")


def do_tracks(ctx, q, p):
    prog = "Computer Science (M.S.)" if is_grad(p) else "Computer Science (B.S.)"
    r = ctx.call("get_program_requirements", prog)
    ctx.src(f"Program requirements: {prog} (team database)", "program")
    mine = next((x["program_detail"] for x in p["programs"] if x["program_type"] in ("track", "concentration")), None)
    kind = "track" if is_grad(p) else "concentration"
    groups = {}
    for g in r.get("groups", []):
        if is_grad(p) and g["group"] == "Specializations":
            groups.setdefault(g["sub_group"], []).extend(g["courses"])
        elif not is_grad(p) and g["group"].startswith("Concentration:"):
            groups.setdefault(g["group"].split(": ", 1)[1], []).extend(g["courses"])
    out = [f"Your {kind}: **{mine or 'not declared yet'}**.\n", f"| {kind.title()} | Courses |\n|---|---|"]
    for name, cs in groups.items():
        out.append(f"| {'**' + name + '** (yours)' if name == mine else name} | " + ", ".join(f"{c['course_code']} {c['title']}" for c in cs) + " |")
    rule = next((x["rule_text"] for x in r.get("rules", []) if x.get("topic") in ("Concentration", "Total credits")), None)
    if rule:
        out.append(f"\n_{rule}_")
    return answer(ctx, "\n".join(out), "high", ["What do I still need to graduate?", "What can I take next semester?"],
                  advisor=f"Changing your {kind} needs your adviser's approval.")


def do_search(ctx, q, p):
    words = [w for w in re.findall(r"[A-Za-z+#]+", q.lower()) if w not in STOP]
    res = ctx.call("search_courses", " ".join(words) or q, level=p["level"], limit=6)
    ctx.src("Course catalog (team database)", "catalog")
    if not res.get("courses"):
        return unknown(ctx, q, p)
    out = ["Courses that match:\n\n| Course | Credits | Level |\n|---|---|---|"]
    out += [f"| {c['course_code']} {c['title']} | {c['credits']} | {c['level']} |" for c in res["courses"]]
    out.append("\n_Results are ranked by keywords; ask about one course to see its details._")
    return answer(ctx, "\n".join(out), "medium", [f"What is {res['courses'][0]['course_code']} about?", f"Can I take {res['courses'][0]['course_code']}?"])


def unknown(ctx, q, p):
    return answer(ctx, "I can answer questions about **your record** (credits, requirements, transcript), **courses** (details, prerequisites, "
                       "whether you can take one), **class sections**, **calendar dates** and **university policies**. Could you rephrase?",
                  "low", ["What do I still need to graduate?", "Can I take CSC 322?", "When are final exams?"])


def greet(ctx, q, p):
    return answer(ctx, f"Hi {p['first_name']}! Ask me about your credits and requirements, whether you can take a course, class times, "
                       "calendar dates or a university policy.", "high", ["What do I still need to graduate?", "What can I take next semester?", "Show my courses"])


def out_of_scope(ctx, q, p):
    return answer(ctx, "I can only help with courses, requirements, schedules and academic policies. For anything else please contact the "
                       "right university office.", "low", ["What do I still need to graduate?"])


RULES = [
    (r"^(hi|hello|hey|good (morning|afternoon|evening)|thanks?|thank you)\b[!. ]*$", greet),
    (r"\b(weather|joke|recipe|bitcoin|stock|movie|song|password)\b", out_of_scope),
    (r"\b(thesis|project)\b", do_culminating),
    (r"\b(track|tracks|concentration|concentrations|specialization)\b", do_tracks),
    (r"\b(deadline|last day|final exams?|finals|exams?|break|thanksgiving|calendar|semester start|start date|classes (start|begin)|registration|register|commencement|when does .* (start|begin|end))\b", do_calendar),
    (r"\b(policy|policies|repeat|incomplete|probation|gpa|grading|transfer credit|withdraw|withdrawal|academic honesty|full[- ]time|credit (load|limit)|maximum credit|readmission|absence)\b", do_policy),
    (r"\b(my|our) (professors?|instructors?|teachers?|lecturers?)\b|\bwho (teaches|is teaching) me\b", do_my_professors),
    (r"\b(what should i take|take next|next semester|next term|what can i take|plan my)\b", do_next),
    (r"\b(graduate|graduation|still need|remaining|left to|requirements?|degree audit|on track)\b", do_remaining),
    (r"\b(can i take|could i take|eligible|allowed to take|able to (take|sign up|register|enroll)|sign up for|register for|enroll in|am i ready|prereq\w*|qualif\w*)\b", do_eligibility),
    (r"\b(who teaches|instructor|professor|section|sections|what time|when is|meets|room|schedule|offered|evening|online|monday|tuesday|wednesday|thursday|friday)\b", do_sections),
    (r"\b(transcript|my courses|my classes|my grades|taking now|am i taking|currently taking|enrolled in|courses i took|have i (completed|taken|passed|finished)|completed courses)\b", do_transcript),
    (r"\b(credits|standing|profile|my program|my major|who am i|freshman|sophomore|junior|senior)\b", do_profile),
    (r"\b(courses? (on|about)|is there a course|search)\b", do_search),
]


def get_answer(question, history, t):
    ctx = Ctx(t)
    p = ctx.call("get_my_profile")
    q = question.strip()
    ql = q.lower()
    try:
        for pat, fn in RULES:
            if re.search(pat, ql):
                return fn(ctx, q, p)
        prev = next((m["text"].lower() for m in reversed(history or []) if m.get("role") == "user"), "")
        if codes_in(q) and prev and re.match(r"^\s*(what|how) about|^\s*and\b|^\s*[a-z]{2,4}\s*\d{3}\??\s*$", ql):
            for pat, fn in RULES:
                if fn in (do_eligibility, do_sections, do_course) and re.search(pat, prev):
                    return fn(ctx, q, p)
        if codes_in(q):
            return do_course(ctx, q, p)
        return unknown(ctx, q, p)
    except Exception as e:  # never crash the chat; show a safe message
        return answer(ctx, f"Sorry, something went wrong while checking the database ({type(e).__name__}). Please try again or rephrase.", "low")
