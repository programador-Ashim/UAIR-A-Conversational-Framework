
import unittest

from ai_agent.agent import (
    _output,
    _policy_terms,
    _format_calendar,
    _format_search_courses,
    _format_sections,
    _format_my_requirements,
    _format_eligibility,
    _requested_course_status,
    ask,
)


class TestUAIRAgent(unittest.TestCase):

    def test_response_structure(self):
        result = _output(
            "Test answer", ["CSC 101"],
            ["get_course"], "Mock data"
        )
        self.assertEqual(
            set(result),
            {"answer", "courses", "tools_used", "data_note"}
        )

    def test_calendar_last_day(self):
        data = {
            "events": [
                {
                    "event": "Last Day to Place Class on Pass/Fail or Audit",
                    "start_date": "2026-11-02",
                    "end_date": "2026-11-02",
                },
                {
                    "event": "Last Day of Classes",
                    "start_date": "2026-12-04",
                    "end_date": "2026-12-04",
                },
            ]
        }

        answer = _format_calendar(
            data,
            "When is the last day of classes?",
            {
                "term": "Fall 2026",
                "calendar": "ground",
                "part_of_term": "1",
            }
        )

        self.assertIn("2026-12-04", answer)
        self.assertNotIn("2026-11-02", answer)

    def test_calendar_empty_results(self):
        answer = _format_calendar(
            {"events": []},
            "When is the last day of classes?",
            {}
        )
        self.assertIn("No matching", answer)

    def test_policy_repeat_word_forms(self):
        terms = _policy_terms("repeating a course")
        self.assertIn("repeat", terms)

    def test_course_search(self):
        data = {
            "query": "cybersecurity",
            "courses": [
                {
                    "course_code": "CYB 101",
                    "title": "Introduction to Cybersecurity",
                    "credits": 3,
                    "level": "undergraduate",
                }
            ],
        }

        answer = _format_search_courses(
            data, {"query": "cybersecurity"}
        )

        self.assertIn("CYB 101", answer)
        self.assertIn("Cybersecurity", answer)

    def test_sections_empty(self):
        answer = _format_sections(
            {"sections": []},
            {
                "course_code": "CSC 101",
                "term": "Spring 2027",
            }
        )
        self.assertIn("No sections", answer)

    def test_student_completed_filter(self):
        status = _requested_course_status(
            "Which courses have I completed?"
        )
        self.assertEqual(status, "completed")

    def test_student_in_progress_filter(self):
        status = _requested_course_status(
            "Which courses am I currently taking?"
        )
        self.assertEqual(status, "in_progress")

    def test_requirements_not_taken(self):
        data = {
            "programs": [
                {
                    "program": "Computer Science (B.S.)",
                    "groups": [
                        {
                            "group": "Major Courses",
                            "rule": "all required",
                            "courses": [
                                {
                                    "course_code": "CSC 101",
                                    "title": "Computer Science I",
                                    "status": "completed",
                                },
                                {
                                    "course_code": "CSC 343",
                                    "title": "Database Systems",
                                    "status": "not_taken",
                                },
                            ],
                        }
                    ],
                }
            ]
        }

        answer, courses = _format_my_requirements(
            data,
            "Which courses have I not taken?"
        )

        self.assertIn("CSC 343", answer)
        self.assertNotIn("CSC 101", answer)
        self.assertEqual(courses, ["CSC 343"])

    def test_eligibility(self):
        data = {
            "course_code": "CSC 343",
            "prerequisite_status": "met",
            "options": [],
        }

        answer = _format_eligibility(data)

        self.assertIn("CSC 343", answer)
        self.assertIn("met", answer)

    def test_login_required(self):
        result = ask(
            "Show me my academic transcript and grades.",
            banner_id=None
        )

        self.assertIn("log in", result["answer"].lower())
        self.assertEqual(result["tools_used"], [])
        self.assertEqual(result["courses"], [])

    def test_other_student_blocked(self):
        result = ask(
            "Show me the profile of student MOCK0004.",
            banner_id="MOCK0003"
        )

        self.assertEqual(result["tools_used"], [])
        self.assertEqual(result["courses"], [])
        self.assertIn(
            "authenticated student",
            result["answer"].lower()
        )


if __name__ == "__main__":
    unittest.main()
