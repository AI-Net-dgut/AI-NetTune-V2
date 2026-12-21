"""使用接近真实工具的不同签名，避免统一 mock 掩盖多传参数的问题。"""
import unittest

from agent_v2.api import AnalysisRequest, TOOLS, analyze
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry


class TestScope(unittest.TestCase):
    def test_cases_and_kpi(self):
        calls = []

        def cases(query: str, scenario: str):
            calls.append((query, scenario))
            return {"reply": "案例仅供参考"}

        def kpi(scenario: str, win_start: str, win_end: str):
            calls.append((scenario, win_start, win_end))
            return {"query_ref": {"start_time": win_start, "end_time": win_end},
                    "reply": "RSRP均值-90.7dBm"}

        registry = ToolRegistry.from_mapping({n: cases if n == "retrieve_cases" else kpi for n in TOOLS})
        req = AnalysisRequest(message="参考历史案例并查询校园 RSRP",
                              window_start="2026-01-03 09:00:00", window_end="2026-01-03 10:00:00")
        q = iter([
            {"type": "tool_call", "tool": "retrieve_cases",
             "arguments": {"query": "覆盖", "scenario": "商场"}},
            {"type": "tool_call", "tool": "query_kpi", "arguments": {"win_start": "wrong"}},
            {"type": "final", "answer": "历史案例仅供参考 E001 。RSRP均值-90.7dBm E002 。"},
        ])
        result = analyze(req, registry, lambda _: next(q))
        self.assertEqual(calls, [("覆盖", "校园"), ("校园", req.window_start, req.window_end)])
        self.assertEqual(result["code"], 0)
        self.assertEqual([e["status"] for e in result["data"]["evidence"]], ["success", "success"])

    def test_default_read_only(self):
        calls = []
        reg = ToolRegistry()
        reg.register("save_case", lambda: calls.append(1), access="write")
        agent = DynamicOrchestrator(reg, lambda _: {"type": "tool_call", "tool": "save_case"})
        result = agent.run("测试只读边界")
        self.assertEqual(calls, [])
        self.assertEqual(result["status"], "error")
