"""Utica University Course Advisor - student chat + admin dashboard (UI).

Run from the repo root (after `bash database/setup.sh`):
    python -m streamlit run ui/app.py

Routes
  /        student sign-in with a Banner ID, then the chat
  /admin   admin sign-in, then the dashboard (not linked anywhere in the student UI)
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))   # so views can import db, theme, agent_bridge

st.set_page_config(page_title="Course Advisor | Utica University", page_icon=":material/school:", layout="wide")

signed_in = "banner_id" in st.session_state
here = Path(__file__).resolve().parent / "views"
student_home = st.Page(here / "chat.py", title="Ask the advisor", url_path="chat", default=True) if signed_in \
    else st.Page(here / "login.py", title="Sign in", url_path="login", default=True)
admin = st.Page(here / "admin.py", title="Admin", url_path="admin")

# position="hidden": no page menu, so students never see a link to /admin
st.navigation([student_home, admin], position="hidden").run()
