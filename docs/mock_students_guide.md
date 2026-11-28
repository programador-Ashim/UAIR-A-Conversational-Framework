# Mock students for testing the prototype

All 10 students are invented (names, Banner IDs MOCK0001 to MOCK0010). They are NOT real people.
Transcripts follow the real catalog: every course exists in courses.csv, every prerequisite was met before the course was taken,
and credits come from courses.csv. In-progress courses (Fall 2026) are NOT linked to real sections.

## Files
- students.csv: banner_id, first_name, last_name, level, status, entry_term
- student_programs.csv: major, concentration or track, minor, general_education rows per student
- student_courses.csv: transcript, one row per attempt. NEW column `credits` (credits for that attempt; needed for variable-credit courses such as CSC 698)
  status values: completed, in_progress, failed, withdrawn, transfer. Only completed and transfer count toward credits earned.

## How the numbers are calculated
- credits earned = sum of `credits` where status is completed or transfer (in_progress, failed, withdrawn are excluded)
- credits left = 120 (BS) or 30 (MS) minus credits earned
- class standing (undergraduate): Sophomore 27+, Junior 57+, Senior 87+ credits earned
- Prerequisites count only if the course is completed or transferred (not in progress)

## The 10 students and what each one tests

| ID | Name | Profile | Earned / in progress | Tests |
|---|---|---|---|---|
| MOCK0001 | Ava Brightman | BS, admitted, not started, enters Spring 2027 | 0 / 0 | Login shows "admitted, not started"; empty transcript; CSC 101 has no prerequisite, CSC 102 is not met |
| MOCK0002 | Noah Fairweather | BS freshman, Fall 2026, no concentration yet | 0 / 12 | In-progress courses do not count (CSC 102 needs CSC 101, which is still in progress); no concentration declared |
| MOCK0003 | Mia Calderbank | BS sophomore, Intelligent Systems | 32 / 12 | Sophomore standing; eligible for CSC 303 and CSC 343; NOT yet eligible for CSC 322 (needs CSC 301, in progress) or CSC 425 |
| MOCK0004 | Liam Hartwell | BS junior, Scientific | 64 / 16 | Junior standing; eligible for CSC 433 and CSC 303; CSC 417 not yet met (needs MAT 331, in progress); 56 credits left |
| MOCK0005 | Emma Stonebridge | BS senior, Software Development | 95 / 13 | Senior; 25 credits left (12 if the current term is passed); all 12 major courses done; concentration complete once CSC 445 and 465 finish; took CSC 408/415/455 so grad cross-listed CSC 608/615/655 give no extra credit; asks about MS (agent sends her to her adviser) |
| MOCK0006 | Olivia Redfern | BS junior, Business concentration + Mathematics minor | 62 / 13 | Business concentration complete (ECN 241 counts as the statistics option); minor is NOT in our data, so the agent can name it but not list requirements |
| MOCK0007 | Ethan Voss | BS transfer student, Computer Security | 21 / 14 | Transfer credits count; CSC 102 allowed because CSC 101 is a transfer credit; prerequisite chain CYB 355 <- CYB 205 <- CYB 107 |
| MOCK0008 | Sophia Lindgren | BS sophomore, Scientific | 56 / 14 | One credit short of Junior (57); CSC 201 failed, then retaken and passed; MAT 201 withdrawn (W), then retaken and passed; failed and withdrawn credits excluded |
| MOCK0009 | Kai Ellsworth | MS new student, AI track | 0 / 6 | Graduate level; 6 credits in progress = full-time threshold (6+); CSC 627 is cross-listed with CSC 427 |
| MOCK0010 | Zara Whitlock | MS advanced, Software Development track | 24 / 6 | 9 core credits done; track and elective done; only CSC 698 project (6 credits, in progress) left; 6 credits left; thesis vs project |

## Things to be careful about
- MAT 151 is taken with a math placement score (its prerequisite includes a placement condition). The transcripts do not store placement scores, so the agent cannot verify it; it should state the catalog rule.
- Whether a failing grade blocks a prerequisite is assumed (D or better counts; F and W do not). Confirm with the professors if a minimum grade such as C is required.
- Minors outside Computer Science are not in the database (program is blank for MOCK0006's minor row).
- Add the `credits` column to student_courses in the ER diagram and table-creation script.
