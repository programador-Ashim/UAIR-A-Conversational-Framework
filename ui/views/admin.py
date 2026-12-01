"""Admin dashboard at /admin. Read-only view of the team database.
Student chats are never stored, so they cannot appear here. Data is loaded by database/load.py, not edited in the UI."""
import hmac
import altair as alt
import pandas as pd
import streamlit as st
import db
import theme

ss = st.session_state
ORANGE = theme.ORANGE


def admin_credentials():
    try:
        a = st.secrets["admin"]
        return a["username"], a["password"]
    except Exception:
        return "admin", "admin"            # prototype default - set ui/.streamlit/secrets.toml before any real use


def admin_logout():
    ss.pop("is_admin", None)


def bar(df, x, y, title=None, horizontal=True):
    enc = dict(x=alt.X(f"{x}:Q", title=None), y=alt.Y(f"{y}:N", sort="-x", title=None)) if horizontal else \
        dict(x=alt.X(f"{x}:N", title=None, axis=alt.Axis(labelAngle=0)), y=alt.Y(f"{y}:Q", title=None))
    return alt.Chart(df, title=title).mark_bar(color=ORANGE).encode(**enc, tooltip=list(df.columns))


# ------------------------------------------------------------------ login
if not ss.get("is_admin"):
    theme.apply("Course Advisor - Administration")
    _, mid, _ = st.columns([1, 1.25, 1])
    with mid:
        st.title("Admin sign-in")
        with st.form("admin_login", border=True):
            u = st.text_input("Username")
            pw_in = st.text_input("Password", type="password")
            go = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if go:
            user, pw = admin_credentials()
            if hmac.compare_digest(u, user) and hmac.compare_digest(pw_in, pw):
                ss.is_admin = True
                st.rerun()
            st.error("Username or password is not correct.")
        st.caption("Prototype login: admin / admin. Change it in ui/.streamlit/secrets.toml.")
        theme.footer()
    st.stop()

# ------------------------------------------------------------------ dashboard
theme.apply("Course Advisor - Administration", "Signed in as admin")
c1, c2 = st.columns([5, 1])
c1.title("Course data dashboard")
c2.button("Sign out", icon=":material/logout:", on_click=admin_logout, use_container_width=True)

err = db.ping()
if err:
    st.error(f"Database not reachable: `{err}`. Start it with `bash database/setup.sh`.")
    st.stop()

n = lambda table: db.query(f"SELECT count(*) AS n FROM {table}")[0]["n"]
k = st.columns(5)
k[0].metric("Courses", n("courses"))
k[1].metric("Class sections", n("sections"))
k[2].metric("Calendar events", n("academic_calendar"))
k[3].metric("Policy passages", n("policy_passages"))
k[4].metric("Mock students", n("students"))

st.info("**Student chats are not stored.** Conversations live only in the student's browser session and are deleted at sign-out, "
        "so they never appear here. This dashboard is read-only: data is loaded by the database team with `database/load.py`.",
        icon=":material/lock:")

tab1, tab2, tab3, tab4 = st.tabs(["Overview", "Courses", "Sections", "Data checks"])

with tab1:
    a, b = st.columns(2)
    per_term = pd.DataFrame(db.query("SELECT term AS \"Term\", count(*) AS \"Sections\" FROM sections GROUP BY 1 ORDER BY 1"))
    a.altair_chart(bar(per_term, "Term", "Sections", "Sections per term", horizontal=False), use_container_width=True)
    subj = pd.DataFrame(db.query("SELECT split_part(course_code,' ',1) AS \"Subject\", count(*) AS \"Sections\" FROM sections GROUP BY 1 ORDER BY 2 DESC LIMIT 12"))
    b.altair_chart(bar(subj, "Sections", "Subject", "Sections by subject (top 12)"), use_container_width=True)
    a, b = st.columns(2)
    deliv = pd.DataFrame(db.query("SELECT delivery AS \"Delivery\", count(*) AS \"Sections\" FROM sections GROUP BY 1"))
    a.altair_chart(bar(deliv, "Sections", "Delivery", "Delivery mode"), use_container_width=True)
    load = pd.DataFrame(db.query("""SELECT instructor AS "Instructor", count(*) AS "CSC sections" FROM sections
                                    WHERE course_code LIKE 'CSC %%' AND instructor IS NOT NULL AND instructor <> 'TBA' GROUP BY 1 ORDER BY 2 DESC LIMIT 10"""))
    if not load.empty:
        b.altair_chart(bar(load, "CSC sections", "Instructor", "CSC teaching load (both terms)"), use_container_width=True)

with tab2:
    f1, f2 = st.columns([2, 1])
    qtext = f1.text_input("Search code or title", placeholder="e.g. CSC 3 or machine learning")
    level = f2.segmented_control("Level", ["All", "undergraduate", "graduate"], default="All")
    sql = """SELECT c.course_code AS "Code", c.title AS "Title", c.credits_min AS "Min cr", c.credits_max AS "Max cr", c.level AS "Level",
                    c.meets_with AS "Cross-listed", (SELECT count(*) FROM course_requirements r WHERE r.course_code=c.course_code) AS "Prereq rows",
                    (SELECT count(*) FROM sections s WHERE s.course_code=c.course_code) AS "Sections"
             FROM courses c WHERE (%s = '' OR c.course_code ILIKE %s OR c.title ILIKE %s) AND (%s = 'All' OR c.level = %s) ORDER BY 1"""
    like = f"%{qtext.strip()}%"
    rows = db.query(sql, (qtext.strip(), like, like, level or "All", level or "All"))
    st.caption(f"{len(rows)} courses")
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, height=460)

with tab3:
    g = db.general_tools()
    f1, f2, f3 = st.columns(3)
    term = f1.segmented_control("Term", ["Fall 2026", "Spring 2027"], default="Spring 2027")
    code = f2.text_input("Course code", placeholder="e.g. CSC 101")
    subject_only = f3.toggle("CSC only", value=True)
    res = g.find_sections(course_code=code or None, term=term, limit=400)
    out = []
    for s in res.get("sections", []):
        if subject_only and not s["course_code"].startswith("CSC"):
            continue
        meets = "; ".join(f"{m.get('days') or ''} {m.get('start_time') or ''}-{m.get('end_time') or ''} {m.get('building') or ''} {m.get('room') or ''}".strip()
                          for m in s.get("meetings") or []) or "-"
        out.append({"CRN": s["crn"], "Course": s["course_code"], "Title": s["course_title"], "Type": s.get("schedule_type"),
                    "Meets": meets, "Instructor": s.get("instructor"), "Delivery": s.get("delivery"), "Credits": s.get("credits")})
    st.caption(f"{len(out)} sections · {res.get('note_seats', '')}")
    st.dataframe(pd.DataFrame(out), hide_index=True, use_container_width=True, height=460)

with tab4:
    from agent_bridge import engine_label, ENGINE, MODEL
    eng, eng_status = engine_label()
    (st.success if eng.startswith("Qwen") else st.warning)(
        f"**Answer engine:** {eng} - {eng_status}. Mode `UAIR_ENGINE={ENGINE}`, model `{MODEL}`.", icon=":material/smart_toy:")
    checks = [
        ("Sections whose course is missing from courses", "SELECT count(*) AS n FROM sections s LEFT JOIN courses c USING(course_code) WHERE c.course_code IS NULL"),
        ("Prerequisite rows pointing to unknown courses", "SELECT count(*) AS n FROM course_requirements r LEFT JOIN courses c ON c.course_code=r.required_course WHERE r.required_course IS NOT NULL AND c.course_code IS NULL"),
        ("Cross-listed pairs that are not symmetric", "SELECT count(*) AS n FROM courses a JOIN courses b ON a.meets_with=b.course_code WHERE b.meets_with IS DISTINCT FROM a.course_code"),
        ("Sections with no meeting time (online/TBA)", "SELECT count(*) AS n FROM sections s WHERE NOT EXISTS (SELECT 1 FROM section_meetings m WHERE m.crn=s.crn)"),
        ("Courses with no section in either term", "SELECT count(*) AS n FROM courses c WHERE NOT EXISTS (SELECT 1 FROM sections s WHERE s.course_code=c.course_code)"),
    ]
    rows = []
    for label, sql in checks:
        v = db.query(sql)[0]["n"]
        must_be_zero = label.startswith(("Sections whose", "Prerequisite", "Cross-listed"))
        rows.append({"Check": label, "Count": v, "Result": ("OK" if v == 0 else "Problem") if must_be_zero else "Info"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.caption("The full test suite (55 checks) is `python database/checks.py`.")

theme.footer()
