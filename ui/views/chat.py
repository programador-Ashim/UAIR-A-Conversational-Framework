"""Student chat. Messages live only in st.session_state (server memory for this browser tab).
They are never written to disk or the database, and sign-out deletes them."""
import time
import streamlit as st
import db
import progress
import theme
from agent_bridge import get_answer, engine_label

ss = st.session_state
t = db.student_tools(ss.banner_id)
if t is None:                      # ID disappeared (database reloaded): sign out cleanly
    for k in list(ss.keys()):
        del ss[k]
    st.rerun()
p = t.get_my_profile()
name = f"{p['first_name']} {p['last_name']}"
grad = p["level"] == "graduate"
status_by_code = progress.course_status(t.get_my_courses()["courses"])

theme.apply(theme.APP_NAME, f"Signed in as {name}")

SUGGESTED = (["What courses have I completed?", "What do I still need to graduate?", "Am I eligible for CSC 637?",
              "Thesis or project?", "When is the last day of classes for Fall 2026?"]
             if grad else
             ["What courses have I completed?", "What is my class standing?", "Am I eligible for CSC 343?",
              "What do I still need to graduate?", "When is the last day of classes for Fall 2026?"])
CONF = {"high": ("green", "High confidence"), "medium": ("orange", "Medium confidence"), "low": ("red", "Low confidence - please verify")}
KIND = {"catalog": ":material/menu_book:", "record": ":material/assignment_ind:", "schedule": ":material/calendar_month:",
        "calendar": ":material/event:", "policy": ":material/gavel:", "program": ":material/school:"}


def sign_out():
    for k in list(ss.keys()):          # deletes the whole conversation and the sign-in
        del ss[k]


def queue(key):
    if ss.get(key):
        ss.pending, ss[key] = ss[key], None


ss.setdefault("messages", [])
ss.setdefault("pending", None)

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    progs = [x for x in p["programs"] if x["program_type"] != "general_education"]
    major = next((x["program"] for x in progs if x["program_type"] == "major"), "")
    extra = "<br>".join(f"{x['program_type'].title()}: <b>{x['program_detail']}</b>" for x in progs if x["program_type"] in ("concentration", "track", "minor"))
    standing = f" · {p['class_standing']}" if p.get("class_standing") else ""
    st.markdown(f"""<div class="ut-card"><div class="name">{name}</div>
      <div class="meta">{p['banner_id']} · {p['level'].title()}{standing}<br>{major}<br>{extra}<br>Entered {p['entry_term']}</div></div>""",
                unsafe_allow_html=True)
    progress.credit_bar(p["credits_earned"], p["credits_in_progress"], p["credits_required"], compact=True)
    if p.get("note"):
        st.caption(p["note"])
    if st.button("New conversation", icon=":material/refresh:", use_container_width=True):
        ss.messages = []
        st.rerun()
    st.button("Sign out", icon=":material/logout:", type="primary", use_container_width=True, on_click=sign_out)
    st.markdown('<div class="ut-private">This chat is <b>not saved</b>. Signing out deletes it. Admins cannot see it.</div>',
                unsafe_allow_html=True)
    eng, eng_status = engine_label()
    st.caption(f":material/smart_toy: Answer engine: **{eng}**  \n{eng_status}")

# ------------------------------------------------------------------ conversation
st.title(theme.APP_NAME)
with st.expander("My degree progress", icon=":material/insights:", expanded=not ss.messages):
    progress.degree_panel(t, p)


def render(m, i):
    st.markdown(progress.highlight(m["text"], status_by_code))
    short = progress.summary(f"{m['text']}\n{m.get('details', '')}", status_by_code)
    if short:
        st.markdown(short)
    color, label = CONF[m["confidence"]]
    with st.container(horizontal=True):
        st.badge(label, color=color)
        if m.get("engine"):
            st.badge(m["engine"], icon=":material/smart_toy:", color="blue" if m["engine"].startswith("Qwen") else "gray")
    if m["sources"]:
        with st.expander(f"Sources ({len(m['sources'])})", icon=":material/link:"):
            for s in m["sources"]:
                st.markdown(f"{KIND.get(s['kind'], '')} " + (f"[{s['title']}]({s['url']})" if s.get("url") else s["title"]))
            if m.get("details"):
                st.caption("Exact database result")
                st.markdown(progress.highlight(m["details"], status_by_code))
            if m.get("tools_used"):
                st.caption("Database tools used: " + " · ".join(f"`{c}`" for c in m["tools_used"]))
            if m.get("data_note"):
                st.caption(f"Note: {m['data_note']}")
    else:
        st.caption(":material/help: No sources for this answer - treat it as general guidance.")
        if m.get("data_note"):
            st.caption(f"Note: {m['data_note']}")
    if m["needs_advisor"]:
        st.warning(m.get("advisor_note") or "This needs an official decision - talk to your academic adviser.", icon=":material/support_agent:")
    st.feedback("thumbs", key=f"fb_{i}")       # stays in this session only
    if m.get("follow_ups") and i == len(ss.messages) - 1:
        st.pills("Ask next", m["follow_ups"], key=f"fu_{i}", label_visibility="collapsed", on_change=queue, args=(f"fu_{i}",))


if not ss.messages:
    with st.chat_message("assistant", avatar=":material/school:"):
        st.markdown(f"Hi {p['first_name']}! I can check **your credits and requirements**, whether you can take a course, **class sections**, "
                    "**calendar dates** and **university policies**. Every answer comes from the university course database and shows "
                    "its sources. Course codes are coloured by your status:")
        progress.legend()
        st.pills("Suggested", SUGGESTED, key="starter", label_visibility="collapsed", on_change=queue, args=("starter",))

for i, m in enumerate(ss.messages):
    with st.chat_message(m["role"], avatar=":material/school:" if m["role"] == "assistant" else ":material/person:"):
        if m["role"] == "user":
            st.markdown(m["text"])
        else:
            render(m, i)

st.caption(f":material/info: {theme.APP_NAME} can make mistakes and gives facts, not recommendations. Confirm decisions with your academic adviser. "
           "Seat availability is not shown - check the live schedule.")
prompt = st.chat_input("Ask about your courses, requirements or schedule...")
if ss.pending and not prompt:
    prompt, ss.pending = ss.pending, None

if prompt:
    ss.messages.append({"role": "user", "text": prompt})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(prompt)
    with st.chat_message("assistant", avatar=":material/school:"):
        with st.status(f"{engine_label()[0]} is checking your record and the course database...") as status:
            t0 = time.time()
            ans = get_answer(prompt, ss.messages[:-1], t)
            status.update(label=f"Done in {time.time() - t0:.1f}s", state="complete")
    ss.messages.append({"role": "assistant", **ans})
    st.rerun()
