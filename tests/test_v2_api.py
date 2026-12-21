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
        data = r["data"]
        self.assertEqual(data["answer"], GOOD)
        self.assertIn("versions", data)
        self.assertEqual(data["versions"]["schema"], "versions-v1")
        self.assertEqual(data["evidence"][0]["id"], "E001")
        self.assertTrue(data["evidence"][0]["cited"])
        self.assertIn("versions", data["evidence"][0])
        self.assertEqual(data["steps"], [{"step": 1, "tool": "query_kpi",
                                         "status": "success", "evidence_id": "E001"}])
        self.assertEqual(data["initial_violations"], [])
        self.assertEqual(data["hypotheses"], [])
        self.assertEqual(data["hypothesis_summary"]["total"], 0)
        self.assertNotIn("reply", str(r))

    def test_no_evidence(self):
        self.assertNotEqual(self.execute(["网络正常"])["code"], 0)

    def test_retry(self):
        r = self.execute(["tool:query_kpi", GOOD.replace("-90.7", "999"), GOOD])
        self.assertEqual(r["data"]["retry_count"], 1)
        self.assertIn("999", str(r["data"]["initial_violations"]))
        self.assertEqual(len(r["data"]["steps"]), 1)
        self.assertEqual(r["data"]["answer_validation"]["violations"], [])
        self.assertEqual(r["data"]["answer"], GOOD)

    def test_success_attaches_presentation_and_readable_evidence(self):
        def query(scenario: str, win_start: str, win_end: str):
            return {
                "reply": "AP-01 RSRP均值-90.7dBm",
                "data_status": "ok",
                "effective_window": {"start": win_start, "end": win_end},
                "query_ref": {"scenario": scenario, "ap_id": "AP-01",
                              "start_time": win_start, "end_time": win_end},
                "sample_count": 183,
                "metrics": {
                    "rsrp": {"mean": -90.7, "unit": "dBm", "valid_count": 183, "sample_count": 183},
                    "sinr": {"mean": 1.5, "unit": "dB", "valid_count": 183, "sample_count": 183},
                },
                "thresholds": {"rsrp": -100.0, "sinr": 5.0},
                "weak_ratio": 0.0, "congestion_ratio": 0.0,
            }

        registry = ToolRegistry.from_mapping({name: query for name in TOOLS})
        decisions = iter([
            {"type": "tool_call", "tool": "query_kpi", "arguments": {}},
            {"type": "final", "answer": "AP-01 RSRP均值-90.7dBm，依据 E001 。"},
        ])
        r = analyze(AnalysisRequest(**BASE), registry, lambda payload: next(decisions))
        self.assertEqual(r["code"], 0)
        data = r["data"]
        self.assertIn("presentation", data)
        self.assertEqual(data["presentation"]["verdict"]["target"], "AP-01")
        self.assertIn("facts", data["presentation"])
        self.assertIn("plans", data)
        self.assertIn("plan_absent_reason", data)
        self.assertIn("charts", data)
        ev = data["evidence"][0]
        self.assertEqual(ev["tool"], "query_kpi")
        self.assertTrue(ev["cited"])
        self.assertIn("title", ev)
        self.assertIn("summary", ev)
        self.assertIn("window", ev)
        self.assertIn("targets", ev)
        self.assertIn("versions", ev)
        self.assertNotIn("reply", str(r))

    def test_insufficient_data_branch_keeps_readable_evidence(self):
        def query(scenario: str, win_start: str, win_end: str):
            return {
                "reply": "所选窗口没有可用采样",
                "data_status": "no_data",
                "range_notice": "数据覆盖校园场景，但所选窗口无采样",
                "effective_window": {"start": win_start, "end": win_end},
                "query_ref": {"scenario": scenario, "ap_id": "AP-01",
                              "start_time": win_start, "end_time": win_end},
            }

        registry = ToolRegistry.from_mapping({name: query for name in TOOLS})
        decisions = iter([
            {"type": "tool_call", "tool": "query_kpi", "arguments": {}},
            {"type": "final", "answer": "所选窗口没有可用采样。"},
        ])
        r = analyze(AnalysisRequest(**BASE), registry, lambda payload: next(decisions))
        self.assertEqual(r["code"], 0)
        data = r["data"]
        self.assertEqual(r["message"], "数据不足")
        self.assertEqual(data["presentation"]["verdict"]["status"], "insufficient_data")
        self.assertEqual(data["plans"], [])
        ev = data["evidence"][0]
        self.assertEqual(ev["status"], "success")
        self.assertIn("title", ev)
        self.assertIn("summary", ev)
        self.assertIn("data_status", ev)

    def test_reject(self):
        bad = GOOD.replace("-90.7", "999")
        r = self.execute(["tool:query_kpi", bad, bad])
        self.assertEqual(r["code"], 40901)
        self.assertIsNone(r["data"]["answer"])
        self.assertTrue(r["data"]["initial_violations"])
        self.assertTrue(r["data"]["answer_validation"]["violations"])

    def test_blocked_tool(self):
        self.assertEqual(self.execute(["tool:chat"]).status_code, 502)

    def test_step_limit(self):
        r = self.execute(["tool:query_kpi"] * 5)
        self.assertEqual(r["code"], 40902)
        self.assertEqual(len(r["data"]["steps"]), 5)
        self.assertIsNone(r["data"]["answer"])
        self.assertEqual(r["data"]["initial_violations"], [])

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

    def test_readonly_window_tools_pass_independent_validation(self):
        from datetime import datetime, timedelta

        def single(scenario: str, win_start: str, win_end: str):
            return {
                "reply": "ok",
                "query_ref": {"start_time": win_start, "end_time": win_end},
                "effective_window": {"start": win_start, "end": win_end},
                "data_range": {"start": "2026-01-01 00:00:00", "end": "2026-01-31 23:59:00"},
                "data_status": "ok",
                "range_notice": "",
            }

        def compare(scenario: str, win_start: str, win_end: str):
            start = datetime.strptime(win_start, "%Y-%m-%d %H:%M:%S")
            end = datetime.strptime(win_end, "%Y-%m-%d %H:%M:%S")
            base_end = start - timedelta(seconds=1)
            base_start = base_end - (end - start)
            bs = base_start.strftime("%Y-%m-%d %H:%M:%S")
            be = base_end.strftime("%Y-%m-%d %H:%M:%S")
            return {
                "reply": "ok",
                "query_ref": {"start_time": win_start, "end_time": win_end,
                              "baseline_start": bs, "baseline_end": be},
                "effective_window": {"start": win_start, "end": win_end},
                "data_range": {"start": "2026-01-01 00:00:00", "end": "2026-01-31 23:59:00"},
                "data_status": "ok",
                "range_notice": "基准窗口未提供，按当前窗口之前紧邻的等长时段推断",
                "current_window": {"requested": {"start": win_start, "end": win_end},
                                   "effective": {"start": win_start, "end": win_end}},
                "baseline_window": {"requested": {"start": bs, "end": be},
                                    "effective": {"start": bs, "end": be}},
            }

        mapping = {name: single for name in TOOLS}
        mapping["compare_windows"] = compare
        for tool in ("run_registered_test", "simulate_plan_candidates",
                     "analyze_user_impact", "compare_windows"):
            with self.subTest(tool=tool):
                decisions = iter([
                    {"type": "tool_call", "tool": tool, "arguments": {}},
                    {"type": "final", "answer": "分析完成，依据 E001 。"},
                ])
                r = analyze(AnalysisRequest(**BASE), ToolRegistry.from_mapping(mapping),
                            lambda payload: next(decisions))
                self.assertEqual(r["code"], 0, r)
                self.assertEqual(r["data"]["answer_validation"]["window"]["status"], "passed")
                self.assertEqual(r["data"]["evidence"][0]["cited"], True)


class TestPublicTrace(unittest.TestCase):
    def trace(self, tool="run_registered_test", status="success", hid="h-1"):
        from agent_v2.api import _public_trace
        return _public_trace({
            "evidence": [{"step": 1, "tool_name": tool, "status": status,
                          "evidence_id": "E001", "arguments": {"message": "private"},
                          "error": "private", "data": {"hypothesis": {"hypothesis_id": hid},
                                                       "reply": "private"}}],
            "hypotheses": [{"hypothesis_id": "h-1", "statement": "弱覆盖", "test_id": "weak_coverage",
                            "status": "refuted", "verifiable": True, "evidence_id": "E001",
                            "events": ["private"], "params": {"user_id": "private"}}],
            "hypothesis_summary": {"total": 1, "by_status": {"refuted": 1},
                                   "external_suggestions": 0, "run_id": "private"},
            "initial_violations": [], "retry_count": 0,
        })

    def test_compact_trace(self):
        trace = self.trace()
        self.assertNotIn("private", str(trace))
        self.assertEqual(trace["hypotheses"][0]["evidence_id"], "E001")
        self.assertEqual(trace["hypothesis_summary"]["by_status"]["refuted"], 1)

    def test_failed_tool_is_visible_but_unbound(self):
        trace = self.trace(status="error")
        self.assertEqual(trace["steps"][0]["status"], "error")
        self.assertIsNone(trace["hypotheses"][0]["evidence_id"])

    def test_no_cross_binding(self):
        for trace in (self.trace(tool="query_kpi"), self.trace(hid="h-2")):
            self.assertIsNone(trace["hypotheses"][0]["evidence_id"])
