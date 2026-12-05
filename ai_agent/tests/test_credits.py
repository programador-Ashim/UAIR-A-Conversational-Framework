"""Offline tests: every course list the agent shows includes each course's credits.

Run from repository root:  python -m unittest discover -s ai_agent/tests -t . -v
"""
import unittest

from ai_agent import agent


class CreditLabel(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(agent._credits(3), "3 credits")
        self.assertEqual(agent._credits("1"), "1 credit")
        self.assertEqual(agent._credits("3.000"), "3 credits")
        self.assertEqual(agent._credits("0,4"), "0 or 4 credits")
        self.assertEqual(agent._credits("0, 4"), "0 or 4 credits")
        self.assertEqual(agent._credits("1 to 3"), "1 to 3 credits")
        self.assertEqual(agent._credits("3 (from MS program page)"), "3 credits")
        self.assertIsNone(agent._credits(None))
        self.assertIsNone(agent._credits(""))


class CourseListsShowCredits(unittest.TestCase):
    def test_search_courses(self):
        out = agent._format_search_courses({"query": "data", "courses": [
            {"course_code": "CSC 343", "title": "Database Systems", "credits": "3", "level": "Undergraduate"}]}, {})
        self.assertIn("CSC 343: Database Systems (3 credits, Undergraduate)", out)

    def test_sections(self):
        out = agent._format_sections({"sections": [
            {"course_code": "CSC 101", "course_title": "Computer Science I", "crn": "123", "term": "Spring 2027",
             "credits": "4"}]}, {})
        self.assertIn("CRN 123 | 4 credits", out)

    def test_program_requirements(self):
        out = agent._format_program_requirements({"program": "Computer Science (B.S.)", "groups": [
            {"group": "Core", "courses": [{"course_code": "CSC 101", "title": "Computer Science I", "credits": "3"},
                                          {"course_code": "PHY 261", "title": "Physics I", "credits": "0,4"}]}]}, {})
        self.assertIn("CSC 101: Computer Science I (3 credits)", out)
        self.assertIn("PHY 261: Physics I (0 or 4 credits)", out)

    def test_my_requirements(self):
        out, codes = agent._format_my_requirements({"programs": [{"program": "Computer Science (B.S.)", "groups": [
            {"group": "Core", "courses": [{"course_code": "CSC 322", "title": "Programming Languages",
                                           "credits": "3", "status": "not_taken"}]}]}]}, "what do I still need")
        self.assertIn("CSC 322: Programming Languages (3 credits) — not taken yet", out)
        self.assertEqual(codes, ["CSC 322"])

    def test_my_courses(self):
        out, _ = agent._format_transcript({"courses": [
            {"course_code": "CSC 101", "title": "Computer Science I", "term": "Fall 2025", "credits": 3,
             "grade": "A", "status": "completed"}]}, None)
        self.assertIn("CSC 101: Computer Science I (Fall 2025, 3 credits, grade A, completed)", out)

    def test_course_details(self):
        out, _ = agent._render_result("get_course", {"course_code": "CSC 322", "title": "Programming Languages",
                                                     "credits": "3"}, {}, "")
        self.assertIn("Credits: 3", out)


class RewordKeepsCredits(unittest.TestCase):
    FACTS = ("Catalog search for 'data' returned 2 course(s):\n- CSC 343: Database Systems (4 credits, Undergraduate)\n"
             "- CSC 101: Computer Science I (0 or 3 credits, Undergraduate)")

    def test_reply_with_credits_passes(self):
        self.assertEqual(agent._dropped_credits(
            "You could look at CSC 343: Database Systems (4 credits) and CSC 101 (0 or 3 credits).", self.FACTS), [])

    def test_reply_without_credits_is_rejected(self):
        self.assertEqual(agent._dropped_credits("Matches: CSC 343 and CSC 101.", self.FACTS),
                         ["CSC 343 credits", "CSC 101 credits"])

    def test_course_without_listed_credits_is_ignored(self):
        self.assertEqual(agent._dropped_credits("CSC 322 needs CSC 102.", "CSC 322: Data Structures\nCredits: 3"), [])


class TranscriptTerm(unittest.TestCase):
    def test_unrequested_term_is_dropped(self):
        self.assertEqual(agent._merge_prefill("get_my_courses", {"status": "completed", "term": "Fall 2026"},
                                              "What courses have I completed?"), {"status": "completed"})

    def test_named_term_is_kept(self):
        self.assertEqual(agent._merge_prefill("get_my_courses", {"term": "fall"}, "What did I take in Fall 2025?"),
                         {"term": "Fall 2025"})


if __name__ == "__main__":
    unittest.main()
