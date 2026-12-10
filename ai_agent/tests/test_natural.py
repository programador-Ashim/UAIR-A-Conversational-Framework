"""Offline tests: greetings, off-topic questions and natural (Qwen-worded, Python-checked) answers.

Run from repository root:  python -m unittest discover -s ai_agent/tests -t . -v
"""
import os
import unittest
from unittest.mock import patch

from ai_agent import agent
from ai_agent.tests.test_premium_agent import FakeAdvisor

FACTS = ("CSC 322: Programming Languages\nCredits: 3\nPrerequisites: CSC 225 and MAT 201.\n"
         "Last day to withdraw: Friday, November 13, 2026 (Fall 2026).")


def _tool_call(name, arguments=None):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments or {}}}]}


class SmallTalk(unittest.TestCase):
    def test_greetings_are_answered_without_lookup(self):
        for q in ("hi", "Hi!", "hello there", "hi, how are you?", "Good morning", "hey how are you doing today"):
            reply = agent._small_talk(q, signed_in=True)
            self.assertIsNotNone(reply, q)
            self.assertIn("your own credits", reply)
        self.assertNotIn("your own credits", agent._small_talk("hi", signed_in=False))

    def test_thanks_bye_help(self):
        self.assertIn("welcome", agent._small_talk("thanks so much!", False))
        self.assertIn("Goodbye", agent._small_talk("ok bye", False))
        self.assertIn("CSC 322", agent._small_talk("What can you do?", False))

    def test_real_questions_are_not_small_talk(self):
        for q in ("hi, what are the prerequisites for CSC 322?", "help me find CSC 101 sections",
                  "thanks, when is the last day to withdraw?", "How are prerequisites checked?"):
            self.assertIsNone(agent._small_talk(q, True), q)

    def test_hi_never_opens_the_student_record(self):
        advisor = FakeAdvisor()
        with patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama") as llm:
            result = agent.ask("hi, how are you?", "MOCK0003")
        self.assertEqual((result["tools_used"], advisor.calls, llm.call_count), ([], [], 0))
        self.assertIn("no lookup needed", result["data_note"])


class OffTopic(unittest.TestCase):
    def test_qwen_marks_question_not_academic(self):
        advisor = FakeAdvisor()
        with patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama", return_value=_tool_call(agent.NOT_ACADEMIC)) as llm:
            result = agent.ask("Where can I get good pizza near campus?", "MOCK0003")
        self.assertEqual(result["answer"], agent.OUT_OF_SCOPE_ANSWER)
        self.assertEqual((result["tools_used"], advisor.calls, llm.call_count), ([], [], 1))
        offered = [s["function"]["name"] for s in llm.call_args.args[1]]
        self.assertIn(agent.NOT_ACADEMIC, offered)


class Grounding(unittest.TestCase):
    def test_faithful_reply_passes(self):
        reply = ("CSC 322 (Programming Languages) is a 3-credit course. You need CSC 225 and MAT 201 first. "
                 "The last day to withdraw this fall is Friday, November 13, 2026.")
        self.assertEqual(agent._ungrounded(reply, FACTS), [])

    def test_new_details_are_caught(self):
        self.assertEqual(agent._ungrounded("You also need CSC 101.", FACTS), ["CSC 101"])
        self.assertEqual(agent._ungrounded("It is a 4-credit course.", FACTS), ["4"])
        self.assertEqual(agent._ungrounded("The deadline is Monday, November 13.", FACTS), ["Monday"])
        self.assertEqual(agent._ungrounded("Email registrar@utica.edu.", FACTS), ["registrar@utica.edu"])
        self.assertEqual(agent._ungrounded("You need two more courses.", FACTS), ["two"])
        self.assertEqual(agent._ungrounded("Professor Smith teaches it.", FACTS), ["Smith"])

    def test_dates_are_spelled_out(self):
        self.assertEqual(agent._spell_dates("Last day: 2026-11-02."), "Last day: Monday, November 2, 2026.")
        self.assertEqual(agent._spell_dates("bad 2026-13-40"), "bad 2026-13-40")

    def test_concurrent_note_names_its_course(self):
        self.assertEqual(agent._clarify("CSC 102 AND CSC 301 (may be concurrent)"),
                         "CSC 102 AND CSC 301 (only CSC 301 may also be taken in the same semester)")

    def test_may_is_not_a_month_unless_dated(self):
        self.assertEqual(agent._ungrounded("CSC 322 may be a good fit.", FACTS), [])
        self.assertEqual(agent._ungrounded("The deadline is May 3.", FACTS), ["May"])

    def test_details_from_the_question_count_as_known(self):
        self.assertEqual(agent._ungrounded("Classes start in Spring 2027.", "Classes begin: Monday, January 18",
                                           "When do classes start in Spring 2027?"), [])
        self.assertEqual(agent._ungrounded("You got an A in CSC 101.", "No courses match.", "What grade in CSC 101?"),
                         ["A"])  # the code came from the question, but the grade did not
        self.assertEqual(agent._ungrounded("You earned a B+ in CSC 101.", "CSC 101 | Fall 2025 | B+", ""), [])
        self.assertEqual(agent._ungrounded("You need CSC 999.", FACTS, "What about CSC 101?"), ["CSC 999"])

    def test_number_forms_match(self):
        self.assertEqual(agent._ungrounded("Your GPA is 3.5.", "GPA: 3.50"), [])
        self.assertEqual(agent._ungrounded("Credits: 3", "credits 3.0"), [])


class NaturalAnswers(unittest.TestCase):
    def _ask(self, question, rewrite, tool="get_course", args=None, banner_id=None):
        advisor = FakeAdvisor()
        replies = [_tool_call(tool, {"course_code": "CSC 322"} if args is None else args), {"role": "assistant", "content": rewrite}]
        with patch.dict(os.environ, {"UAIR_NATURAL": "1", "UAIR_ROUTER": "qwen"}), \
             patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama", side_effect=replies) as llm:
            return agent.ask(question, banner_id), llm

    def test_grounded_rewrite_is_used_and_template_kept(self):
        template, _ = self._ask("What is CSC 322?", "unused")       # learn the template from the fake database
        good = template["details"] if "details" in template else template["answer"]
        result, llm = self._ask("What is CSC 322?", "Sure! " + good.splitlines()[0])
        self.assertEqual(llm.call_count, 2)
        self.assertTrue(result["answer"].startswith("Sure!"))
        self.assertEqual(result["details"], good)
        self.assertIn("checked against the database", result["data_note"])

    def test_invented_fact_falls_back_to_template(self):
        result, _ = self._ask("What is CSC 322?", "CSC 322 is taught by Professor Smith and needs CSC 999.")
        self.assertNotIn("details", result)
        self.assertNotIn("CSC 999", result["answer"])
        self.assertIn("not in the database result: CSC 999, Smith", result["data_note"])

    def test_degree_audit_is_not_reworded(self):
        result, llm = self._ask("What do I still need to graduate?", "You are done!", tool="get_my_requirements", args={},
                                banner_id="MOCK0003")
        self.assertEqual(llm.call_count, 1)
        self.assertNotIn("details", result)

    def test_policy_source_is_kept(self):
        facts = ("- Credits need a grade of B.\n  Source: Graduate catalog; Section: Transfer Credit; Passage 1\n"
                 "- Six hours at most.\n  Source: Graduate catalog; Section: Transfer Credit; Passage 2")
        self.assertTrue(agent._policy_sources(facts).startswith("\n\nSource: Graduate catalog, Transfer Credit. "))

    def test_reasoning_text_falls_back_to_template(self):
        result, _ = self._ask("What is CSC 322?", "Okay, let me think about the user's question first...")
        self.assertNotIn("details", result)

    def test_no_rewrite_without_a_lookup(self):
        with patch.dict(os.environ, {"UAIR_NATURAL": "1"}), patch("ai_agent.agent._call_ollama") as llm:
            result = agent.ask("thank you!", None)
        self.assertEqual(llm.call_count, 0)
        self.assertNotIn("details", result)


class Name(unittest.TestCase):
    def test_calls_itself_advisor_helper(self):
        name = "Utica University course advisor helper"
        self.assertIn(name, agent._small_talk("who are you", signed_in=False))
        self.assertIn(name, agent.OUT_OF_SCOPE_ANSWER)


class NotFoundIsNotReworded(unittest.TestCase):
    def test_unknown_course_shown_as_is(self):
        advisor = FakeAdvisor()
        advisor.check_eligibility = lambda course_code: {"found": False, "course_code": course_code}
        call = _tool_call("check_eligibility", {"course_code": "CSC 347"})
        with patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch.dict(os.environ, {"UAIR_NATURAL": "1"}), \
             patch("ai_agent.agent._call_ollama", return_value=call) as llm:
            result = agent.ask("Am I eligible for CSC 347?", "MOCK0001")
        self.assertEqual(result["answer"], "CSC 347 was not found in the available course catalog.")
        self.assertEqual(llm.call_count, 1)   # only the tool choice, no rewording call


if __name__ == "__main__":
    unittest.main()
