"""Offline tests for the optional Clef-flash router. No Clef, Ollama or PostgreSQL needed.

Run from repository root:  python -m unittest discover -s ai_agent/tests -t . -v
"""
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

from ai_agent import agent, clef_router
from ai_agent.tests.test_premium_agent import FakeAdvisor


def clef_reply(choice, confidence, extra=None):
    probs = {choice: confidence, **(extra or {})}
    return {"model": "Cloudflare/clef-flash",
            "answers": {"tool": {"choice": choice, "confidence": confidence, "probabilities": probs}}}


class RouterUnit(unittest.TestCase):
    def test_off_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(clef_router.enabled())

    def test_student_tools_only_when_signed_in(self):
        signed_in = clef_router.options(True)
        public = clef_router.options(False)
        self.assertIn("check_eligibility", signed_in)
        self.assertNotIn("check_eligibility", public)
        self.assertIn(clef_router.NEEDS_LOGIN, public)
        self.assertNotIn(clef_router.NEEDS_LOGIN, signed_in)
        self.assertIn(clef_router.OUT_OF_SCOPE, public)

    def test_request_matches_systemone_format(self):
        body = clef_router.build_request("Can I take CSC 322?", True)
        q = body["questions"]["tool"]
        self.assertEqual(q["type"], "choice")
        self.assertEqual(set(q["criteria"]), set(clef_router.options(True)))
        json.dumps(body)  # must be serializable

    def test_parses_choice(self):
        with patch.object(clef_router, "_post", return_value=clef_reply("check_eligibility", 0.91)):
            d = clef_router.route("Can I take CSC 322?", True)
        self.assertEqual((d["route"], d["error"]), ("check_eligibility", None))
        self.assertAlmostEqual(d["confidence"], 0.91)

    def test_parses_list_probabilities_without_choice(self):
        reply = {"answers": {"tool": {"probabilities": [{"option": "find_sections", "probability": 0.8},
                                                        {"option": "get_course", "probability": 0.2}]}}}
        with patch.object(clef_router, "_post", return_value=reply):
            d = clef_router.route("When does CSC 101 meet?", False)
        self.assertEqual(d["route"], "find_sections")
        self.assertAlmostEqual(d["confidence"], 0.8)

    def test_rejects_option_not_offered(self):
        # A public session must never be routed to a student-bound tool.
        with patch.object(clef_router, "_post", return_value=clef_reply("get_my_courses", 0.99)):
            d = clef_router.route("show my courses", False)
        self.assertIsNone(d["route"])
        self.assertIn("not offered", d["error"])

    def test_unreachable_router_fails_open(self):
        with patch.object(clef_router, "_post", side_effect=urllib.error.URLError("connection refused")):
            d = clef_router.route("What is CSC 322?", False)
        self.assertIsNone(d["route"])
        self.assertIn("Clef unavailable", clef_router.describe(d))


class RouterInAgent(unittest.TestCase):
    def _ask(self, question, decision_reply, qwen_reply=None, banner_id="MOCK0003", post_error=None):
        advisor = FakeAdvisor()
        qwen_reply = qwen_reply or {"role": "assistant", "content": "No tool selected"}
        post = (patch.object(clef_router, "_post", side_effect=post_error) if post_error
                else patch.object(clef_router, "_post", return_value=decision_reply))
        with patch.dict(os.environ, {"UAIR_ROUTER": "clef", "CLEF_MIN_CONFIDENCE": "0.6"}), post, \
             patch("ai_agent.agent._db_module", return_value=(lambda: advisor, lambda bid: advisor)), \
             patch("ai_agent.agent._call_ollama", return_value=qwen_reply) as llm:
            result = agent.ask(question, banner_id)
        return result, advisor, llm

    def test_contract_keys_unchanged(self):
        result, _, _ = self._ask("pizza near campus?", clef_reply("out_of_scope", 0.97))
        self.assertEqual(set(result), {"answer", "courses", "tools_used", "data_note"})

    def test_out_of_scope_skips_qwen_and_database(self):
        result, advisor, llm = self._ask("Where is a good pizza place?", clef_reply("out_of_scope", 0.97))
        self.assertEqual(llm.call_count, 0)
        self.assertEqual(advisor.calls, [])
        self.assertEqual(result["tools_used"], [])
        self.assertIn("outside what I can help with", result["answer"])
        self.assertIn("Clef chose out_of_scope", result["data_note"])

    def test_no_argument_tool_runs_without_qwen(self):
        result, advisor, llm = self._ask("how far along am I?", clef_reply("get_my_profile", 0.88))
        self.assertEqual(llm.call_count, 0)
        self.assertEqual(advisor.calls, [("get_my_profile",)])
        self.assertEqual(result["tools_used"], ["get_my_profile"])

    def test_qwen_sees_only_the_routed_tool(self):
        call = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_course", "arguments": {"course_code": "CSC 322"}}}]}
        result, advisor, llm = self._ask("What is CSC 322 about?", clef_reply("get_course", 0.93), qwen_reply=call)
        specs = llm.call_args_list[0].args[1]
        self.assertEqual([s["function"]["name"] for s in specs], ["get_course"])
        self.assertEqual(result["tools_used"], ["get_course"])

    def test_low_confidence_keeps_all_tools(self):
        call = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_course", "arguments": {"course_code": "CSC 322"}}}]}
        result, _, llm = self._ask("CSC 322?", clef_reply("get_course", 0.41), qwen_reply=call)
        specs = llm.call_args_list[0].args[1]
        self.assertGreater(len(specs), 1)
        self.assertIn("below threshold", result["data_note"])

    def test_router_down_behaves_like_before(self):
        call = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "get_course", "arguments": {"course_code": "CSC 322"}}}]}
        result, _, llm = self._ask("What is CSC 322?", None, qwen_reply=call,
                                   post_error=urllib.error.URLError("refused"))
        self.assertGreater(len(llm.call_args_list[0].args[1]), 1)
        self.assertEqual(result["tools_used"], ["get_course"])

    def test_needs_login_for_public_session(self):
        result, advisor, llm = self._ask("how many credits do I have", clef_reply("needs_login", 0.9), banner_id=None)
        self.assertIn("log in", result["answer"])
        self.assertEqual((llm.call_count, advisor.calls), (0, []))


if __name__ == "__main__":
    unittest.main()
