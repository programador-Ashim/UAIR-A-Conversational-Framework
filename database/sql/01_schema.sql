-- Utica CS course chatbot: database schema (PostgreSQL 16)
-- Run order: 01_schema.sql -> load.py -> 02_views.sql -> 03_checks.sql
DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;

CREATE TABLE programs (
  program_name text PRIMARY KEY
);

-- ---- faculty contacts ----
CREATE TABLE contacts (
  faculty_id          text PRIMARY KEY,
  faculty_name        text NOT NULL,
  faculty_contact_no  text NOT NULL,
  email_address       text NOT NULL UNIQUE
);

CREATE INDEX ON contacts(faculty_name);

CREATE TABLE subject_codes (
  subject_name text PRIMARY KEY,
  code_prefix  text NOT NULL,
  sections_in_schedules int
);

CREATE TABLE courses (
  course_code      text PRIMARY KEY,                 -- 'CSC 101'
  subject_prefix   text NOT NULL,
  course_number    text NOT NULL,
  title            text NOT NULL,
  credits_as_listed text,
  credits_min      int,
  credits_max      int,
  level            text NOT NULL CHECK (level IN ('undergraduate','graduate')),
  scope            text NOT NULL,                    -- cs_catalog or supporting_or_gen_ed
  meets_with       text REFERENCES courses(course_code),  -- cross-listed partner (UG <-> grad)
  meets_with_text  text,                             -- original text when partner is not in our data
  description      text
);

CREATE TABLE course_requirements (
  req_id           serial PRIMARY KEY,
  course_code      text NOT NULL REFERENCES courses(course_code),
  requirement_type text NOT NULL CHECK (requirement_type IN ('prerequisite','corequisite','pre_or_corequisite')),
  option_no        int  NOT NULL,                    -- items with the same option_no are ALL required; ANY one option is enough
  item_type        text NOT NULL CHECK (item_type IN ('course','condition')),
  required_course  text REFERENCES courses(course_code),
  condition_text   text,
  concurrent_allowed boolean NOT NULL DEFAULT false,   -- catalog says this prerequisite may be taken at the same time
  raw_text         text,
  CHECK ((item_type='course' AND required_course IS NOT NULL) OR (item_type='condition' AND condition_text IS NOT NULL))
);
CREATE INDEX ON course_requirements(course_code);
CREATE INDEX ON course_requirements(required_course);

CREATE TABLE program_requirements (
  row_id             serial PRIMARY KEY,
  program            text NOT NULL REFERENCES programs(program_name),
  requirement_group  text NOT NULL,
  sub_group          text,
  rule               text,
  group_credits      text,
  course_code        text NOT NULL REFERENCES courses(course_code),
  title_in_program_page text,
  credits_listed     text,
  alternative_set    text,
  schedule_gen_ed_attribute text
);
CREATE INDEX ON program_requirements(program);
CREATE INDEX ON program_requirements(course_code);

CREATE TABLE program_rules (
  rule_id   serial PRIMARY KEY,
  program   text NOT NULL REFERENCES programs(program_name),
  topic     text NOT NULL,
  rule_text text NOT NULL
);

CREATE TABLE part_of_term (
  term        text NOT NULL,
  calendar    text NOT NULL CHECK (calendar IN ('ground','online')),
  code        text NOT NULL,
  label       text,
  start_date  date NOT NULL,
  end_date    date NOT NULL,
  PRIMARY KEY (term, calendar, code)
);

CREATE TABLE academic_calendar (          -- no foreign key: includes parts (nursing, OT, education) not used by our sections
  event_id     serial PRIMARY KEY,
  term         text NOT NULL,
  calendar     text NOT NULL,
  part_of_term text NOT NULL,
  part_label   text,
  event        text NOT NULL,
  start_date   date NOT NULL,
  end_date     date NOT NULL
);
CREATE INDEX ON academic_calendar(term, calendar, part_of_term);
CREATE INDEX ON academic_calendar(start_date);

CREATE TABLE sections (
  crn            text PRIMARY KEY,
  term           text NOT NULL,
  source         text,
  subject        text,
  subject_code   text,
  course_number  text,
  course_code    text NOT NULL REFERENCES courses(course_code),
  course_title   text,
  credits        numeric,
  instructor     text,
  campus         text,
  schedule_type  text,
  delivery       text,
  calendar       text NOT NULL,           -- derived: online if delivery is Distance Learning, else ground
  part_of_term   text NOT NULL,
  start_date     date NOT NULL,
  end_date       date NOT NULL,
  linked         text,
  gen_ed_attributes text,                 -- original text, ';' separated (see section_gen_ed_attributes)
  other_attributes  text,
  FOREIGN KEY (term, calendar, part_of_term) REFERENCES part_of_term(term, calendar, code)
);
CREATE INDEX ON sections(course_code);
CREATE INDEX ON sections(term);

CREATE TABLE section_meetings (
  crn        text NOT NULL REFERENCES sections(crn),
  meeting_no int  NOT NULL,
  days       text NOT NULL,               -- M T W R F S U
  days_full  text,
  start_time time NOT NULL,
  end_time   time NOT NULL,
  building   text,
  room       text,
  PRIMARY KEY (crn, meeting_no)
);

CREATE TABLE section_gen_ed_attributes (
  crn       text NOT NULL REFERENCES sections(crn),
  attribute text NOT NULL,
  PRIMARY KEY (crn, attribute)
);

CREATE TABLE policy_passages (
  passage_id serial PRIMARY KEY,
  source     text NOT NULL,
  section    text NOT NULL,
  passage_no int  NOT NULL,
  text       text NOT NULL,
  tsv        tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(section,'') || ' ' || text)) STORED
);
CREATE INDEX policy_passages_tsv ON policy_passages USING GIN (tsv);

-- ---- students (MOCK data in the prototype) ----
CREATE TABLE students (
  banner_id   text PRIMARY KEY,
  first_name  text NOT NULL,
  last_name   text NOT NULL,
  level       text NOT NULL CHECK (level IN ('undergraduate','graduate')),
  status      text NOT NULL CHECK (status IN ('admitted_not_started','active')),
  entry_term  text NOT NULL
);
CREATE TABLE student_programs (
  sp_id          serial PRIMARY KEY,
  banner_id      text NOT NULL REFERENCES students(banner_id),
  program        text REFERENCES programs(program_name),   -- NULL for minors outside our data
  program_type   text NOT NULL CHECK (program_type IN ('major','minor','concentration','track','general_education')),
  program_detail text
);
CREATE TABLE student_courses (
  sc_id       serial PRIMARY KEY,
  banner_id   text NOT NULL REFERENCES students(banner_id),
  course_code text NOT NULL REFERENCES courses(course_code),
  term        text NOT NULL,
  grade       text,
  status      text NOT NULL CHECK (status IN ('completed','in_progress','failed','withdrawn','transfer')),
  credits     numeric NOT NULL
);
CREATE INDEX ON student_courses(banner_id);
