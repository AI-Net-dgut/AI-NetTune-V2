import json
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from agent_v2.api import TOOLS, AnalysisRequest, analyze, chat_v2
from agent_v2.registry import ToolRegistry

BASE = dict(message="查询校园 RSRP", window_start="2026-01-03 09:00:00", window_end="2026-01-03 10:00:00")
GOOD = "RSRP均值-90.7dBm，依据 E001 。"


class TestApi(unittest.TestCase):
    def test_bad_input(self):
        for change in ({"message": " "}, {"window_start": "2026-02-30 00:00:00"},
                       {"window_end": "2026-01-01 00:00:00"}, {"max_steps": 100}, {"scenario":"其他"}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                AnalysisRequest(**{**BASE, **change})

    def execute(self, decisions):
        self.calls = []

        def query(scenario: str, win_start: str, win_end: str):
            self.calls.append((scenario, win_start, win_end))
            return {"reply": "RSRP均值-90.7dBm", "query_ref": {"start_time":win_start, "end_time":win_end}}

        registry = ToolRegistry.from_mapping({name: query for name in TOOLS})
        queue = iter(decisions)

        def planner(payload):
            action = next(queue)
            if action.startswith("tool:"):
                return {"type":"tool_call", "tool":action[5:], "arguments":{"win_start":"wrong"}}
            return {"type":"final", "answer":action}
        return analyze(AnalysisRequest(**BASE), registry, planner)

    def test_success(self):
        r = self.execute(["tool:query_kpi", GOOD])
        self.assertEqual(r["code"], 0)
        self.assertEqual(self.calls, [("校园", BASE["window_start"], BASE["window_end"])])
        self.assertTrue(r["data"]["evidence"][0]["cited"])
        self.assertNotIn("steps", r["data"])
        self.assertNotIn("reply", str(r))

    def test_no_evidence(self):
        self.assertNotEqual(self.execute(["网络正常"])["code"], 0)

    def test_retry(self):
        r = self.execute(["tool:query_kpi", GOOD.replace("-90.7", "999"), GOOD])
        self.assertEqual(r["data"]["retry_count"], 1)
        self.assertEqual(r["data"]["answer"], GOOD)

    def test_reject(self):
        bad = GOOD.replace("-90.7", "999")
        r = self.execute(["tool:query_kpi", bad, bad])
        self.assertEqual(r["code"], 40901)
        self.assertIsNone(r["data"]["answer"])

    def test_blocked_tool(self):
        self.assertEqual(self.execute(["tool:chat"]).status_code, 502)

    def test_step_limit(self):
        self.assertEqual(self.execute(["tool:query_kpi"] * 5)["code"], 40902)

    def test_tool_whitelist(self):
        for name in ("run_registered_test", "compare_windows",
                     "simulate_plan_candidates", "analyze_user_impact", "retrieve_cases",
                     "query_spectrum", "get_topology", "get_heatmap"):
            self.assertIn(name, TOOLS)
        self.assertNotIn("save_case", TOOLS)
        self.assertNotIn("review_case", TOOLS)

    def test_planner_exception_returns_502(self):
        def query(scenario: str, win_start: str, win_end: str):
            return {}

        registry = ToolRegistry.from_mapping({name: query for name in TOOLS})

        def planner(payload):
            raise RuntimeError("planner boom")

        r = analyze(AnalysisRequest(**BASE), registry, planner)
        self.assertEqual(r.status_code, 502)
        self.assertEqual(json.loads(r.body)["code"], 50201)

    def test_chat_v2_model_disabled_returns_503(self):
        import main
        with patch.object(main, "ENABLE_LLM", False):
            r = chat_v2(AnalysisRequest(**BASE))
        self.assertEqual(r.status_code, 503)
        self.assertEqual(json.loads(r.body)["code"], 50301)
