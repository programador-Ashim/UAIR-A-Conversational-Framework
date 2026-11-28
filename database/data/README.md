# Utica CS Course Chatbot: Database Files (Fall 2026 + Spring 2027)

Scope: Computer Science (BS and MS). All files are UTF-8 CSV with a header row.
Course codes are written "CSC 101" (prefix, space, number) in every file, so they join directly.

| File | Rows | What it holds | Key columns |
|---|---|---|---|
| courses.csv | 216 | Every course the chatbot needs: CS courses, Gen Ed, program and prerequisite courses | course_code (key), title, credits_min/max, level, meets_with, description |
| course_requirements.csv | 118 | Prerequisites and corequisites. Items with the same option_no are ALL required; ANY one option satisfies the requirement; concurrent_allowed = may be taken in the same term | course_code, requirement_type, option_no, required_course or condition_text |
| program_requirements.csv | 199 | BS CS, MS CS and Gen Ed (37 credits) course lists with the rule and credits | program, requirement_group, rule, course_code, alternative_set, schedule_gen_ed_attribute |
| program_rules.csv | 19 | Non-course rules (total credits, concentrations, tracks, Gen Ed rules, MS admission background) | program, topic, rule_text |
| sections.csv | 311 | One row per class section (CRN is the key), Fall 2026 and Spring 2027, CS + Gen Ed | crn, term, course_code, instructor, delivery, part_of_term, start/end date, gen_ed_attributes |
| section_meetings.csv | 249 | Days, times, building and room per section (a section can have 2 meeting blocks; online sections have none) | crn, meeting_no, days, days_full, start_time, end_time |
| part_of_term.csv | 24 | Part-of-term codes with dates, ground and online | term, calendar, code, start_date, end_date |
| academic_calendar.csv | 390 | Dated events (deadlines, breaks, finals, registration) per part of term | term, calendar, part_of_term, event, start_date, end_date |
| policy_passages.csv | 209 | Undergraduate and graduate policy text split into passages (for text search) | source, section, passage_no, text |
| subject_codes.csv | 28 | Subject name in the schedule to course code prefix | subject_name, code_prefix |

Joins: sections.course_code = courses.course_code; section_meetings.crn = sections.crn;
course_requirements.course_code / required_course = courses.course_code;
sections.part_of_term + term -> part_of_term.csv and academic_calendar.csv.

## Things to know
- "No section listed" is not the same as "not offered": CSC 303 and CSC 322 have no section in Fall 2026 or Spring 2027; CSC 316/325/425 appear only as tutorials; about half of the Gen Ed courses have no section either term.
- Seats, waitlist and open/full status are NOT included (they change daily).
- sections.linked is blank for Spring 2027 Gen Ed (the source has no linked information).
- CSC 645, 655, 665 and SOC 201 have blank credits (no source lists them).
- Source typos: the catalog says "three concentrations" but lists five (five used); the Spring online DT2 dates said 2026 (corrected to 2027); the Fall OT calendar ends 12/11/25 (left as written).
- No 4+1 course list exists in the graduate catalog, and MS admission is matched in person, so neither has course rows.
- utica_spring_2027_gened_courses_FIXED.xlsx is the repaired source workbook, kept for reference only.
