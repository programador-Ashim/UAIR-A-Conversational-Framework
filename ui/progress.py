"""Degree progress display and answer highlighting for the student chat.

- credit_bar():        one bar split into earned / in progress / remaining credits
- requirement_rows():  progress per requirement group, with course chips coloured by status
- highlight():         colours course codes and status words inside an answer
- summary():           one-line summary of the courses an answer mentions
Colours: completed = green, in progress = orange, not passed = red, not taken = gray.
"""
import html
import re

import streamlit as st

import db

DONE, IN_PROGRESS = ("completed", "transfer"), "in_progress"
COLORS = {  # status -> (Streamlit markdown colour, chip background, chip text)
    "completed": ("green", "#DFF3E4", "#14642F"),
    "in_progress": ("orange", "#FFE9D6", "#9A3A00"),
    "not_passed": ("red", "#FBE0DD", "#9B1C12"),
    "not_taken": ("gray", "#ECEEF1", "#4A525C"),
}
LABEL = {"completed": "Completed", "in_progress": "In progress", "not_passed": "Not passed", "not_taken": "Not taken"}
CODE_RE = re.compile(r"\b([A-Z]{2,4}) ?(\d{3}[A-Z]?)\b")


@st.cache_data(ttl=3600, show_spinner=False)
def catalog_codes():
    return {r["course_code"] for r in db.query("SELECT course_code FROM courses")}


def course_status(courses):
    """{course_code: status} from the student's record; the best attempt wins (completed > in progress > not passed)."""
    rank = {"completed": 3, "in_progress": 2, "not_passed": 1}
    out = {}
    for c in courses:
        s = "completed" if c["status"] in DONE else IN_PROGRESS if c["status"] == IN_PROGRESS else "not_passed"
        if rank[s] > rank.get(out.get(c["course_code"]), 0):
            out[c["course_code"]] = s
    return out


def _norm(status):
    return "completed" if status in DONE else status if status in COLORS else "not_taken"


# ------------------------------------------------------------------ progress views
def credit_bar(earned, in_progress, required, compact=False):
    required = max(required or 0, 1)
    e = min(earned / required, 1) * 100
    ip = min(in_progress / required, 1 - e / 100) * 100
    remaining = max(required - earned - in_progress, 0)
    height = 12 if compact else 18
    done_pct = round(100 * min(earned / required, 1))
    st.markdown(f"""
<div class="ut-prog-head"><b>{done_pct}%</b> of {required} credits earned</div>
<div class="ut-prog" style="height:{height}px">
  <div style="width:{e:.1f}%;background:#E55200" title="Earned: {earned}"></div>
  <div style="width:{ip:.1f}%;background:#F5A623" title="In progress: {in_progress}"></div>
</div>
<div class="ut-legend">
  <span><i style="background:#E55200"></i>Earned {earned}</span>
  <span><i style="background:#F5A623"></i>In progress {in_progress}</span>
  <span><i style="background:#D9DDE3"></i>Remaining {remaining}</span>
</div>""", unsafe_allow_html=True)


def chip(code, status, title=""):
    _, bg, fg = COLORS[_norm(status)]
    tip = f' title="{html.escape(title)} - {LABEL[_norm(status)]}"' if title else ""
    return f'<span class="ut-chip" style="background:{bg};color:{fg}"{tip}>{html.escape(code)}</span>'


def legend():
    st.markdown('<div class="ut-legend">' + "".join(
        f'<span><i style="background:{COLORS[k][1]};border:1px solid {COLORS[k][2]}"></i>{LABEL[k]}</span>' for k in COLORS) + "</div>",
                unsafe_allow_html=True)


def _units(group):
    """A group's requirement units: one per required course, one per 'or' pair, or one for a 'choose 1' list."""
    cs = group["courses"]
    alts = {}
    for c in cs:
        if c.get("alternative_set"):
            alts.setdefault(c["alternative_set"], []).append(c)
    if (group.get("rule") or "").lower().startswith("choose") and not alts:
        return [cs]
    return [[c] for c in cs if not c.get("alternative_set")] + list(alts.values())


def requirement_rows(requirements):
    """Rows of (name, done, in_progress, total, chips_html) for the major/track/concentration groups."""
    rows = []
    for prog in requirements.get("programs", []):
        if prog["program"].startswith("General Education"):
            continue                                   # Gen Ed lists only courses already taken, so a % would mislead
        for g in prog["groups"]:
            units = _units(g)
            done = sum(any(c["status"] in DONE for c in u) for u in units)
            ip = sum(not any(c["status"] in DONE for c in u) and any(c["status"] == IN_PROGRESS for c in u) for u in units)
            name = g["group"] + (f" - {g['sub_group']}" if g.get("sub_group") else "")
            chips = "".join(chip(c["course_code"], c["status"], c.get("title", "")) for c in g["courses"])
            rows.append((name, done, ip, len(units), chips))
    return rows


def degree_panel(t, profile):
    """The 'My degree progress' panel at the top of the chat."""
    credit_bar(profile["credits_earned"], profile["credits_in_progress"], profile["credits_required"])
    rows = requirement_rows(t.get_my_requirements())
    if not rows:
        return
    st.markdown('<div class="ut-sub">By requirement</div>', unsafe_allow_html=True)
    for name, done, ip, total, chips in rows:
        c1, c2 = st.columns([2, 3], vertical_alignment="center")
        with c1:
            st.progress(done / total if total else 0, text=f"**{name}** · {done}/{total} done" + (f", {ip} in progress" if ip else ""))
        with c2:
            st.markdown(f'<div class="ut-chips">{chips}</div>', unsafe_allow_html=True)
    legend()


# ------------------------------------------------------------------ answer highlighting
WORDS = [  # (pattern, colour) - longest phrases first
    (r"\bnot[ _]passed\b|\bfailed\b|\bwithdrawn\b|\bnot met\b", "red"),
    (r"\bnot[ _]taken\b|\bnone listed\b|\bno section listed\b", "gray"),
    (r"\bin[ _]progress\b|\bif taken together\b|\bmet_if_taken_concurrently\b", "orange"),
    (r"\bcompleted\b|\btransfer credit\b|(?<!not )\bmet\b", "green"),
]
_SKIP = re.compile(r"(`[^`]*`|\]\([^)]*\)|https?://\S+)")   # leave code spans and links alone


def _colour_words(text):
    for pat, col in WORDS:
        text = re.sub(pat, lambda m: f":{col}[**{m.group(0).replace('_', ' ')}**]", text, flags=re.I)
    return text


def highlight(text, status_by_code):
    """Colour course codes by the student's status and colour status words, outside code spans and links."""
    if not text:
        return text
    known = catalog_codes()

    def codes(segment):
        def repl(m):
            code = f"{m.group(1)} {m.group(2)}"
            if code not in known:
                return m.group(0)
            col = COLORS[_norm(status_by_code.get(code, "not_taken"))][0]
            return f":{col}-background[:{col}[**{code}**]]"
        return CODE_RE.sub(repl, segment)

    parts = _SKIP.split(text)
    return "".join(p if i % 2 else codes(_colour_words(p)) for i, p in enumerate(parts))


def summary(text, status_by_code):
    """'This answer mentions 12 courses: 6 completed, 3 in progress, 3 not taken.' (only when 2+ courses are mentioned)."""
    known = catalog_codes()
    found = list(dict.fromkeys(f"{a} {b}" for a, b in CODE_RE.findall(text or "") if f"{a} {b}" in known))
    if len(found) < 2:
        return ""
    counts = {}
    for c in found:
        s = _norm(status_by_code.get(c, "not_taken"))
        counts[s] = counts.get(s, 0) + 1
    parts = [f":{COLORS[s][0]}[**{counts[s]} {LABEL[s].lower()}**]" for s in COLORS if counts.get(s)]
    return f"**Summary:** this answer mentions **{len(found)} courses** for you: " + ", ".join(parts) + "."
