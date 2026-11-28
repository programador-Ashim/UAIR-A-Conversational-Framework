# Utica CS Course Chatbot: Database

## Build it (one command)
Needs Docker and Python 3.  `pip install psycopg2-binary` then:

    bash setup.sh

This starts PostgreSQL 16 (with pgvector), creates all tables, loads every CSV in `data/`, creates the views, and runs 55 checks.
Connection: host localhost, port 5432, user postgres, password utica, database utica.

## Folders
- `sql/01_schema.sql`  tables, primary keys, foreign keys, indexes (rebuilds from scratch)
- `load.py`            loads the CSVs; add `--mock` to also load the 10 mock students
- `sql/02_views.sql`   `student_progress` (credits earned/left, class standing) and `student_option_status` (which prerequisite options a student has met)
- `tools.py`           the agent's tools (see TOOLS.md); `python demo_tools.py` prints example calls
- `TOOLS.md`           what each tool takes and returns, and the rules the agent must follow
- `checks.py`          55 automatic checks (data + tools)
- `sql/04_vector_setup_OPTIONAL.sql`  pgvector column for policy passages (after the embedding model is chosen)
- `data/`              the CSV files; `data/mock/` the mock students (invented people); `data/source_fixed/` the repaired Spring 2027 Gen Ed workbook (reference only)

## Notes
- Prerequisites: rows with the same `option_no` are ALL required; ANY one option is enough.
  (Fixed on Nov 28: CSC 417 is CSC 322 AND MAT 331 AND CSC 201.)
- `concurrent_allowed`: CSC 322's catalog text says CSC 301 may be taken at the same time.
- Credits earned = completed + transfer only. Failed, withdrawn and in-progress do not count.
- `academic_calendar` has no foreign key (it includes nursing/OT/education parts).
- Policy search: `policy_passages.tsv` has a full-text index (works now, no vectors needed).
- Mock students are test data only. Do not load real student data without the university's permission.
