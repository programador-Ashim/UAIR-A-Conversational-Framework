# Agent tools (tools.py)

The LLM only decides WHICH tool to call and puts the result into words. Every fact comes from the database.
The agent gives facts only, no recommendations.

```python
from tools import login, general_tools
t = login("MOCK0003")        # Banner ID typed on the login screen; returns None if not found
t.get_course("CSC 322")
```
`login()` fixes the student for the whole chat. Student tools never take a Banner ID as an argument, so a student cannot
ask the agent for someone else's record. Without login, only the general tools work (`general_tools()`).

## General tools (no login needed)
| Tool | Inputs | Returns |
|---|---|---|
| get_course | course_code | title, credits, level, description, cross-listed partner, prerequisites, terms that have a section (plus a "no section listed" note) |
| get_prerequisites | course_code | prerequisite options (ALL items in ONE option are required; ANY option is enough), corequisites, conditions |
| search_courses | query, level?, limit? | matching courses by title/description words |
| find_sections | course_code?, term?, day?, instructor?, delivery?, gen_ed_attribute?, limit? | sections with meeting days, times, building, room |
| get_calendar_dates | term?, calendar? ('ground'/'online'), part_of_term?, keyword?, on_or_after? | deadlines, breaks, finals |
| search_policy | query, audience? ('undergraduate'/'graduate'), limit? | policy passages (quote only these) |
| get_program_requirements | program, group? | required courses by group, plus the program's non-course rules |

## Student tools (after login)
| Tool | Returns |
|---|---|
| get_my_profile | name, level, status, programs, credits earned / in progress / still needed, class standing |
| get_my_courses(status?, term?) | the student's transcript |
| check_eligibility(course_code) | prerequisite_status: no_prerequisites / met / met_if_taken_concurrently / not_met / cannot_verify, with the status of every item; courses in progress do NOT count |
| get_my_requirements | the student's program requirement groups with completed / transfer / in_progress / not_passed / not_taken for each course |

## Rules the agent must follow when answering
- "No section listed in Fall 2026 or Spring 2027" is not the same as "not offered".
- Seats and open/full status are not stored: say so and point to the live schedule.
- `cannot_verify` means a placement test, permission or standing decides: state the catalog rule, do not guess.
- Minor requirements outside Computer Science and the 4+1 course list are not in the database: refer to the adviser.
- Policy answers must come from `search_policy` passages only.
- Mock students only. Do not use real student data without the university's permission.

## Notes
- `get_calendar_dates`: always pass `part_of_term` (use `'1'` for normal full-term ground classes) together with `term` and `calendar`. Without it the tool returns every part of term (including 7-week and online sessions), which mixes dates. Default to `calendar='ground'` unless the student says online or ABSN.
- `search_courses` is keyword-ranked, so a loose query like "machine learning" can also return weaker matches (e.g. CSC 638). Use the top result and confirm with `get_course`.
