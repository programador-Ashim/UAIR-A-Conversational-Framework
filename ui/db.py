"""Connects the UI to the team database (../database/tools.py). This is the only file that talks to PostgreSQL.

Connection settings come from environment variables (PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE)
or from .streamlit/secrets.toml [database]. Defaults match database/docker-compose.yml.
"""
import os
import sys
from pathlib import Path

import streamlit as st

DB_DIR = Path(__file__).resolve().parent.parent / "database"
sys.path.insert(0, str(DB_DIR))
import tools  # noqa: E402  (team file: database/tools.py)

DEFAULTS = {"PGHOST": "localhost", "PGPORT": "5432", "PGUSER": "postgres", "PGPASSWORD": "utica", "PGDATABASE": "utica"}


def _settings():
    try:
        sec = dict(st.secrets.get("database", {}))
    except Exception:
        sec = {}
    for k, v in DEFAULTS.items():
        os.environ.setdefault(k, str(sec.get(k.lower().replace("pg", "", 1), sec.get(k, v))))


@st.cache_resource(show_spinner=False)
def _conn():
    _settings()
    c = tools.connect()
    c.autocommit = True      # read-only queries; a failed query never blocks the next one
    return c


def conn():
    c = _conn()
    if c.closed:
        _conn.clear()
        c = _conn()
    return c


def ping():
    """Returns None if the database answers, otherwise the error message."""
    try:
        with conn().cursor() as cur:
            cur.execute("SELECT 1")
        return None
    except Exception as e:  # shown on the login page so teammates know to run database/setup.sh
        return str(e).strip().splitlines()[0]


def student_tools(banner_id):
    """AdvisorTools bound to one student, or None if the Banner ID is not in the database."""
    return tools.login(banner_id, conn())


def general_tools():
    return tools.general_tools(conn())


def query(sql, args=None):
    """Small read-only helper for the admin dashboard (counts and charts only - never student chats)."""
    with conn().cursor() as cur:
        cur.execute(sql, args)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def mock_students():
    return query("SELECT banner_id, first_name, last_name, level, status FROM students WHERE banner_id LIKE 'MOCK%%' ORDER BY banner_id")
