"""Student sign-in with a Banner ID (database/tools.py login()). The prototype has only mock students, so there is no password yet."""
import streamlit as st
import db
import theme

theme.apply("Course Advisor", "Computer Science (B.S. and M.S.)")

left, mid, right = st.columns([1, 1.7, 1])
with mid:
    st.title("Sign in")
    st.write("Ask about your courses, requirements, class schedule, calendar dates and university policies.")
    err = db.ping()
    if err:
        st.error(f"The course database is not running. Start it with `bash database/setup.sh` (see ui/README.md).\n\n`{err}`",
                 icon=":material/database:")
    with st.form("student_login", border=True):
        bid = st.text_input("Banner ID", placeholder="e.g. MOCK0003")
        ok = st.form_submit_button("Sign in", type="primary", use_container_width=True, disabled=bool(err))
    if ok:
        t = db.student_tools(bid) if bid.strip() else None
        if t:
            for k in list(st.session_state.keys()):      # start from a clean slate
                del st.session_state[k]
            st.session_state.banner_id = t.banner_id
            st.session_state.messages = []
            st.rerun()
        else:
            st.error("That Banner ID was not found.")
    st.markdown('<div class="ut-private"><b>Your chat is private.</b> It is not saved anywhere and is deleted when you '
                'sign out. Nobody - not even an administrator - can read it.</div>', unsafe_allow_html=True)
    if not err:
        with st.expander("Mock students for testing (invented people)"):
            st.caption("Prototype only: sign-in uses the Banner ID alone. A real version needs university single sign-on.")
            st.dataframe(
                [{"Banner ID": s["banner_id"], "Name": f"{s['first_name']} {s['last_name']}", "Level": s["level"],
                  "Status": s["status"].replace("_", " ")} for s in db.mock_students()],
                hide_index=True, use_container_width=True)
    theme.footer()
