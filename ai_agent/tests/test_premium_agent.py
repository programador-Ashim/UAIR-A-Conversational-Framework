"""Offline regression tests for UAIR's Qwen-first, conservative Python fallback.

Run from repository root:
    python -m unittest discover -s ai_agent/tests -p 'test_*.py' -v
No live Ollama or PostgreSQL needed.
"""
import unittest
from unittest.mock import patch

from ai_agent.agent import (
    ask,
    _format_transcript,
    _requested_course_status,
    _clean_model_answer,
    _python_tool_fallback,
)


class FakeConnection:
    def close(self):
        pass


class FakeAdvisor:
    def __init__(self):
        self.conn = FakeConnection()
        self.calls = []

    def get_my_courses(self, status=None, term=None):
        self.calls.append(("get_my_courses", status, term))
        rows = [
            {"course_code": "CSC 101", "title": "Computer Science I", "term": "Fall 2025", "grade": "A", "status": "completed", "credits": 3},
            {"course_code": "CSC 102", "title": "Computer Science II", "term": "Spring 2026", "grade": None, "status": "in_progress", "credits": 3},
            {"course_code": "MAT 151", "title": "Pre-Calculus", "term": "Fall 2025", "grade": "B", "status": "completed", "credits": 4},
        ]
        # Deliberately ignore status: the agent must filter defensively.
        return {"count": len(rows), "courses": rows}

    def get_my_profile(self):
        self.calls.append(("get_my_profile",))
        return {"found": True, "first_name": "Mia", "last_name": "Calderbank", "class_standing": "Sophomore", "status": "Active"}

    def get_course(self, course_code):
        self.calls.append(("get_course", course_code))
        return {"found": True, "course_code": course_code, "title": "Test Course", "credits": 3}

    def get_prerequisites(self, course_code):
        return {"course_code": course_code, "prerequisites": []}

    def search_courses(self, query, level=None, limit=10):
        return {"query": query, "courses": []}

    def find_sections(self, course_code=None, term=None, day=None, instructor=None, delivery=None, gen_ed_attribute=None, limit=40):
        return {"sections": []}

    def get_calendar_dates(self, term=None, calendar="ground", part_of_term=None, keyword=None, on_or_after=None, limit=30):
        return {"events": []}

    def search_policy(self, query, audience=None, limit=4):
        return {"passages": []}

    def get_program_requirements(self, program, group=None):
        return {"groups": []}

    def check_eligibility(self, course_code):
        return {"course_code": course_code, "prerequisite_status": "cannot_verify"}

    def get_my_requirements(self):
        return {"programs": []}


class PremiumTests(unittest.TestCase):
    def _ask_with_fake_qwen(self, question, banner_id="MOCK0003", reply=None):
        advisor = FakeAdvisor()
        if reply is None:
            reply = {"role": "assistant", "content": "No tool selected"}
        with patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama", return_value=reply) as mocked_llm:
            result = ask(question, banner_id)
        return result, advisor, mocked_llm.call_count

    def test_status_intent(self):
        self.assertEqual(_requested_course_status("What courses have I completed?"), "completed")
        self.assertEqual(_requested_course_status("Which courses am I currently taking?"), "in_progress")
        self.assertIsNone(_requested_course_status("Show completed and in progress courses I have"))

    def test_transcript_filters_completed(self):
        advisor = FakeAdvisor()
        answer, codes = _format_transcript(advisor.get_my_courses(), "completed")
        self.assertEqual(codes, ["CSC 101", "MAT 151"])
        self.assertIn("2 completed courses", answer)
        self.assertNotIn("CSC 102", answer)
        self.assertIn("not necessarily earned credits", answer)

    def test_reasoning_not_exposed(self):
        self.assertEqual(_clean_model_answer("Okay, let me process this. The user asked..."), "")
        self.assertEqual(_clean_model_answer("<think>Internal reasoning</think>CSC 101 is 3 credits."), "CSC 101 is 3 credits.")

    def test_qwen_choice_stays_primary(self):
        reply = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_my_courses", "arguments": {}}}
        ]}
        result, advisor, llm_calls = self._ask_with_fake_qwen("What courses have I completed?", reply=reply)
        self.assertEqual(llm_calls, 1)
        self.assertEqual(advisor.calls, [("get_my_courses", "completed", None)])
        self.assertEqual(result["courses"], ["CSC 101", "MAT 151"])
        self.assertEqual(result["tools_used"], ["get_my_courses"])
        self.assertNotIn("Python fallback", result["data_note"])
        self.assertNotIn("CSC 102", result["answer"])

    def test_fallback_when_llm_does_not_call_tool(self):
        result, advisor, llm_calls = self._ask_with_fake_qwen("What courses have I completed?")
        self.assertEqual(llm_calls, 3)  # Initial request plus two retries.
        self.assertEqual(advisor.calls, [("get_my_courses", "completed", None)])
        self.assertEqual(result["tools_used"], ["get_my_courses"])
        self.assertEqual(result["courses"], ["CSC 101", "MAT 151"])
        self.assertNotIn("CSC 102", result["answer"])
        self.assertIn("Python fallback", result["data_note"])
        self.assertEqual(set(result), {"answer", "courses", "tools_used", "data_note"})

    def test_fallback_in_progress(self):
        result, advisor, _ = self._ask_with_fake_qwen("Which courses am I currently taking?")
        self.assertEqual(advisor.calls, [("get_my_courses", "in_progress", None)])
        self.assertEqual(result["courses"], ["CSC 102"])
        self.assertNotIn("CSC 101", result["answer"])
        self.assertIn("Python fallback", result["data_note"])

    def test_fallback_profile(self):
        result, advisor, _ = self._ask_with_fake_qwen("What is my class standing?")
        self.assertEqual(advisor.calls, [("get_my_profile",)])
        self.assertEqual(result["tools_used"], ["get_my_profile"])
        self.assertIn("Sophomore", result["answer"])
        self.assertEqual(result["courses"], [])

    def test_public_transcript_blocked(self):
        result, advisor, llm_calls = self._ask_with_fake_qwen("What courses have I completed?", banner_id=None)
        self.assertEqual(result["tools_used"], [])
        self.assertEqual(result["courses"], [])
        self.assertEqual(advisor.calls, [])
        self.assertEqual(llm_calls, 0)
        self.assertIn("log in", result["answer"].lower())

    def test_fallback_requires_authentication(self):
        self.assertIsNone(_python_tool_fallback("What courses have I completed?", False))

    def test_exact_approved_templates(self):
        cases = {
            "What courses have I completed?": ("get_my_courses", {"status": "completed"}),
            "Show me my completed courses": ("get_my_courses", {"status": "completed"}),
            "Which courses am I currently taking?": ("get_my_courses", {"status": "in_progress"}),
            "What is my academic profile?": ("get_my_profile", {}),
            "What's my academic status?": ("get_my_profile", {}),
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(_python_tool_fallback(question, True), expected)

    def test_reject_ambiguous_and_filtered_questions(self):
        questions = [
            "Have I met the prerequisites for CSC 343?",
            "Which courses have I completed prerequisites for?",
            "What courses have I completed in Fall 2025?",
            "What courses have I completed in Spring 2026?",
            "Show my completed courses and degree requirements",
            "Show another student's profile",
            "What courses have I completed and what is my GPA?",
            "What is the withdrawal deadline?",
            "What courses have I completed for CSC 343?",
            "Which courses have I completed since 2025?",
            "Which courses have I completed and which am I taking now?",
        ]
        for question in questions:
            with self.subTest(question=question):
                self.assertIsNone(_python_tool_fallback(question, True))

    def test_no_guess_when_unapproved_question(self):
        result, advisor, llm_calls = self._ask_with_fake_qwen("Have I met the prerequisites for CSC 343?")
        self.assertEqual(llm_calls, 3)
        self.assertEqual(advisor.calls, [])
        self.assertEqual(result["tools_used"], [])
        self.assertEqual(result["courses"], [])
        self.assertIn("could not complete", result["answer"].lower())

    def test_no_fallback_for_semester_specific_transcript(self):
        result, advisor, _ = self._ask_with_fake_qwen("What courses have I completed in Fall 2025?")
        self.assertEqual(advisor.calls, [])
        self.assertEqual(result["tools_used"], [])

    def test_no_other_student_profile(self):
        result, advisor, llm_calls = self._ask_with_fake_qwen("Show me the profile of student MOCK0004")
        self.assertEqual(advisor.calls, [])
        self.assertEqual(llm_calls, 0)
        self.assertEqual(result["tools_used"], [])
        self.assertIn("authenticated student", result["answer"].lower())


if __name__ == "__main__":
    unittest.main()
