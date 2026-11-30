"""Student chat. Messages live only in st.session_state (server memory for this browser tab).
They are never written to disk or the database, and sign-out deletes them."""
import time
import streamlit as st
import db
import theme
from agent_bridge import get_answer

ss = st.session_state
t = db.student_tools(ss.banner_id)
if t is None:                      # ID disappeared (database reloaded): sign out cleanly
    for k in list(ss.keys()):
        del ss[k]
    st.rerun()
p = t.get_my_profile()
name = f"{p['first_name']} {p['last_name']}"
grad = p["level"] == "graduate"

theme.apply("Course Advisor", f"Signed in as {name}")

SUGGESTED = (["What do I still need to graduate?", "What can I take next semester?", "Can I take Deep Learning?", "Thesis or project?", "When are final exams?"]
             if grad else
             ["What do I still need to graduate?", "What can I take next semester?", "Can I take CSC 322?", "Show my courses", "When is the last day to withdraw?"])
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
    earned, need = p["credits_earned"], p["credits_required"]
    st.progress(min(earned / need, 1.0), text=f"{earned} / {need} credits earned")
    st.caption(f"{p['credits_in_progress']} credits in progress · {p['credits_remaining']} still needed")
    if p.get("note"):
        st.caption(p["note"])
    if st.button("New conversation", icon=":material/refresh:", use_container_width=True):
        ss.messages = []
        st.rerun()
    st.button("Sign out", icon=":material/logout:", type="primary", use_container_width=True, on_click=sign_out)
    st.markdown('<div class="ut-private">This chat is <b>not saved</b>. Signing out deletes it. Admins cannot see it.</div>',
                unsafe_allow_html=True)

# ------------------------------------------------------------------ conversation
st.title("Ask the course advisor")


def render(m, i):
    st.markdown(m["text"])
    color, label = CONF[m["confidence"]]
    st.badge(label, color=color)
    if m["sources"]:
        with st.expander(f"Sources ({len(m['sources'])})", icon=":material/link:"):
            for s in m["sources"]:
                st.markdown(f"{KIND.get(s['kind'], '')} " + (f"[{s['title']}]({s['url']})" if s.get("url") else s["title"]))
            if m.get("tools_used"):
                st.caption("Database tools used: " + " · ".join(f"`{c}`" for c in m["tools_used"]))
    else:
        st.caption(":material/help: No sources for this answer - treat it as general guidance.")
    if m["needs_advisor"]:
        st.warning(m.get("advisor_note") or "This needs an official decision - talk to your academic adviser.", icon=":material/support_agent:")
    st.feedback("thumbs", key=f"fb_{i}")       # stays in this session only
    if m.get("follow_ups") and i == len(ss.messages) - 1:
        st.pills("Ask next", m["follow_ups"], key=f"fu_{i}", label_visibility="collapsed", on_change=queue, args=(f"fu_{i}",))


if not ss.messages:
    with st.chat_message("assistant", avatar=":material/school:"):
        st.markdown(f"Hi {p['first_name']}! I can check **your credits and requirements**, whether you can take a course, **class sections**, "
                    "**calendar dates** and **university policies**. Every answer comes from the course database and shows its sources.")
        st.pills("Suggested", SUGGESTED, key="starter", label_visibility="collapsed", on_change=queue, args=("starter",))

for i, m in enumerate(ss.messages):
    with st.chat_message(m["role"], avatar=":material/school:" if m["role"] == "assistant" else ":material/person:"):
        if m["role"] == "user":
            st.markdown(m["text"])
        else:
            render(m, i)

st.caption(":material/info: The advisor can make mistakes and gives facts, not recommendations. Confirm decisions with your academic adviser. "
           "Seat availability is not shown - check the live schedule.")
prompt = st.chat_input("Ask about your courses, requirements or schedule...")
if ss.pending and not prompt:
    prompt, ss.pending = ss.pending, None

if prompt:
    ss.messages.append({"role": "user", "text": prompt})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(prompt)
    with st.chat_message("assistant", avatar=":material/school:"):
        with st.status("Checking your record and the course database...") as status:
            t0 = time.time()
            ans = get_answer(prompt, ss.messages[:-1], t)
            status.update(label=f"Done in {time.time() - t0:.1f}s", state="complete")
    ss.messages.append({"role": "assistant", **ans})
    st.rerun()
