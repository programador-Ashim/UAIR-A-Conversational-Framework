"""Offline tests: Python resolves term phrases and fills calendar/schedule arguments.

Run from repository root:  python -m unittest discover -s ai_agent/tests -t . -v
"""
import os
import unittest
from datetime import date
from unittest.mock import patch

from ai_agent import agent, clef_router
from ai_agent.tests.test_premium_agent import FakeAdvisor

class RecordingAdvisor(FakeAdvisor):
    """FakeAdvisor that also records calendar, schedule and program calls with their arguments."""
    def get_program_requirements(self, program, group=None):
        self.calls.append(("get_program_requirements", {"program": program}))
        return {"found": True, "program": program, "groups": [], "rules": []}

    def find_sections(self, course_code=None, term=None, day=None, instructor=None, delivery=None,
                      gen_ed_attribute=None, limit=40):
        kwargs = {k: v for k, v in dict(course_code=course_code, term=term, day=day, instructor=instructor,
                                        delivery=delivery, gen_ed_attribute=gen_ed_attribute).items() if v}
        self.calls.append(("find_sections", kwargs))
        return {"sections": []}

    def get_calendar_dates(self, term=None, calendar="ground", part_of_term=None, keyword=None, on_or_after=None,
                           limit=30):
        self.calls.append(("get_calendar_dates", {"term": term, "calendar": calendar,
                                                  "part_of_term": part_of_term, "keyword": keyword}))
        return {"events": []}


DEC = date(2026, 12, 3)     # during Fall 2026
MAR = date(2027, 3, 10)     # during Spring 2027


class ResolveTerm(unittest.TestCase):
    def check(self, question, today, expected):
        self.assertEqual(agent._resolve_term(question, today), expected, question)

    def test_explicit_term_wins(self):
        self.check("When is the last day to withdraw in Fall 2026?", MAR, "Fall 2026")
        self.check("spring semester 2027 finals", DEC, "Spring 2027")

    def test_relative_phrases_in_december(self):
        self.check("What's the add/drop deadline this fall?", DEC, "Fall 2026")
        self.check("Is CSC 225 offered online next semester?", DEC, "Spring 2027")
        self.check("When do classes end this semester?", DEC, "Fall 2026")
        self.check("Who teaches CSC 101 in the spring?", DEC, "Spring 2027")
        self.check("Is CSC 322 offered next fall?", DEC, "Fall 2027")

    def test_relative_phrases_in_march(self):
        self.check("When do classes end this semester?", MAR, "Spring 2027")
        self.check("Is CSC 225 offered online next semester?", MAR, "Fall 2027")
        self.check("spring break dates", MAR, "Spring 2027")
        self.check("courses in the fall", MAR, "Fall 2027")

    def test_no_term_named(self):
        self.check("What room is CSC 343 in?", DEC, None)

    def test_today_override(self):
        with patch.dict(os.environ, {"UAIR_TODAY": "2027-02-01"}):
            self.assertEqual(agent._today(), date(2027, 2, 1))
        with patch.dict(os.environ, {"UAIR_TODAY": "not a date"}):
            self.assertEqual(agent._today(), date.today())


class Prefill(unittest.TestCase):
    def test_calendar_add_drop(self):
        pre = agent._prefill("get_calendar_dates", "What's the add/drop deadline this fall?", DEC)
        self.assertEqual(pre, {"term": "Fall 2026", "calendar": "ground", "part_of_term": "1", "keyword": "Add/Drop"})
        self.assertTrue(agent._prefill_complete("get_calendar_dates", pre))

    def test_calendar_defaults_to_current_term(self):
        pre = agent._prefill("get_calendar_dates", "When are final exams?", DEC)
        self.assertEqual((pre["term"], pre["keyword"]), ("Fall 2026", "Final Exam"))

    def test_online_calendar_part_not_guessed(self):
        pre = agent._prefill("get_calendar_dates", "When is the last day to withdraw from an online class?", DEC)
        self.assertEqual(pre["calendar"], "online")
        self.assertNotIn("part_of_term", pre)
        self.assertFalse(agent._prefill_complete("get_calendar_dates", pre))

    def test_unknown_event_left_to_qwen(self):
        pre = agent._prefill("get_calendar_dates", "When is the pass/fail deadline?", DEC)
        self.assertNotIn("keyword", pre)
        self.assertFalse(agent._prefill_complete("get_calendar_dates", pre))

    def test_sections(self):
        pre = agent._prefill("find_sections", "Is CSC 225 offered online next semester?", DEC)
        self.assertEqual(pre, {"course_code": "CSC 225", "term": "Spring 2027", "delivery": "online"})
        pre = agent._prefill("find_sections", "Which CSC 101 sections meet on Tuesday?", DEC)
        self.assertEqual(pre["day"], "Tuesday")
        self.assertFalse(agent._prefill_complete("find_sections", agent._prefill("find_sections", "online classes?", DEC)))

    def test_merge_replaces_guessed_term_and_fills_gaps(self):
        with patch.dict(os.environ, {"UAIR_TODAY": "2026-12-03"}):
            merged = agent._merge_prefill("get_calendar_dates", {"term": "Fall 2025", "keyword": "drop"},
                                          "What's the add/drop deadline this fall?")
        self.assertEqual(merged, {"term": "Fall 2026", "keyword": "Add/Drop", "calendar": "ground", "part_of_term": "1"})


class Programs(unittest.TestCase):
    def test_program_named(self):
        for q, name in (("What are the general education requirements?", "General Education"),
                        ("gen ed requirements", "General Education"),
                        ("What courses are in the CS master's program?", "Computer Science (M.S.)"),
                        ("What does the Computer Science B.S. require?", "Computer Science (B.S.)"),
                        ("What does the major require?", "Computer Science (B.S.)")):
            self.assertEqual(agent._prefill("get_program_requirements", q), {"program": name}, q)
        self.assertEqual(agent._prefill("get_program_requirements", "What are the requirements?"), {})

    def test_fallback_only_for_general_program_questions(self):
        self.assertEqual(agent._date_schedule_fallback("What are the general education requirements?"),
                         ("get_program_requirements", {"program": "General Education"}))
        self.assertIsNone(agent._date_schedule_fallback("Which major requirements am I missing?"))
        self.assertIsNone(agent._date_schedule_fallback("Tell me about the computer science department"))


class InAgent(unittest.TestCase):
    def _ask(self, question, qwen_reply, route=None, banner_id=None):
        advisor = RecordingAdvisor()
        env = {"UAIR_TODAY": "2026-12-03", "UAIR_ROUTER": "clef" if route else "qwen"}
        reply = {"answers": {"tool": {"choice": route, "confidence": 0.9}}} if route else None
        with patch.dict(os.environ, env), \
             patch.object(clef_router, "_post", return_value=reply), \
             patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama", return_value=qwen_reply) as llm:
            result = agent.ask(question, banner_id)
        return result, advisor, llm

    def test_qwen_told_todays_date(self):
        call = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_course", "arguments": {"course_code": "CSC 322"}}}]}
        _, _, llm = self._ask("What is CSC 322?", call)
        system = llm.call_args_list[0].args[0][0]["content"]
        self.assertIn("Today is 2026-12-03", system)
        self.assertIn("next term is Spring 2027", system)

    def test_qwen_calendar_call_is_completed(self):
        call = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_calendar_dates", "arguments": {"keyword": "add"}}}]}
        result, advisor, _ = self._ask("What's the add/drop deadline this fall?", call)
        self.assertEqual(result["tools_used"], ["get_calendar_dates"])
        name, kwargs = advisor.calls[0][0], advisor.calls[0][1]
        self.assertEqual(name, "get_calendar_dates")
        self.assertEqual((kwargs["term"], kwargs["calendar"], kwargs["part_of_term"]), ("Fall 2026", "ground", "1"))

    def test_no_tool_call_falls_back_for_calendar(self):
        result, advisor, llm = self._ask("What's the add/drop deadline this fall?",
                                         {"role": "assistant", "content": "I am not sure."})
        self.assertEqual(llm.call_count, 3)            # first try plus two retries
        self.assertEqual(result["tools_used"], ["get_calendar_dates"])
        self.assertEqual(advisor.calls[0][1]["term"], "Fall 2026")

    def test_no_fallback_for_unclear_question(self):
        result, advisor, _ = self._ask("Tell me something interesting", {"role": "assistant", "content": "Hi"})
        self.assertEqual((result["tools_used"], advisor.calls), ([], []))

    def test_routed_calendar_runs_without_qwen(self):
        result, advisor, llm = self._ask("What's the add/drop deadline this fall?", None, route="get_calendar_dates")
        self.assertEqual(llm.call_count, 0)
        self.assertEqual(result["tools_used"], ["get_calendar_dates"])
        self.assertEqual(advisor.calls[0][1]["keyword"], "Add/Drop")

    def test_routed_sections_runs_without_qwen(self):
        result, advisor, llm = self._ask("Who teaches CSC 101 in the spring?", None, route="find_sections")
        self.assertEqual(llm.call_count, 0)
        self.assertEqual(advisor.calls[0][1], {"course_code": "CSC 101", "term": "Spring 2027"})

    def test_routed_program_runs_without_qwen(self):
        result, advisor, llm = self._ask("What are the general education requirements?", None,
                                         route="get_program_requirements")
        self.assertEqual(llm.call_count, 0)
        self.assertEqual(advisor.calls[0], ("get_program_requirements", {"program": "General Education"}))

    def test_no_tool_call_falls_back_for_program(self):
        result, advisor, llm = self._ask("What are the general education requirements?",
                                         {"role": "assistant", "content": "Okay, let me think..."})
        self.assertEqual(result["tools_used"], ["get_program_requirements"])


if __name__ == "__main__":
    unittest.main()
