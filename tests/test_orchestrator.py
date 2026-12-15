"""动态编排器核心流程测试，不调用真实大模型或业务数据。"""
import unittest
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry


def mock_kpi(scenario: str, metric: str = "rsrp") -> dict:
    return {"scenario": scenario, "metric": metric, "value": -95}


class TestDynamicOrchestrator(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry.from_mapping({
            "query_kpi": mock_kpi,
            "chat": lambda scenario: {"text": scenario},
        })

    def test_tool_then_final(self):
        decisions = iter([
            {"type": "tool_call", "tool": "query_kpi",
             "arguments": {"scenario": "campus", "metric": "rsrp"}},
            {"type": "final", "answer": "RSRP 为 -95。"},
        ])
        obj = DynamicOrchestrator(self.registry, lambda payload: next(decisions))
        result = obj.run("查询校园 RSRP")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["tool_calls"], 1)
        self.assertEqual(result["steps"][0]["result"]["data"]["value"], -95)

    def test_chat_not_allowed_by_default(self):
        obj = DynamicOrchestrator(self.registry, lambda payload: {
            "type": "tool_call", "tool": "chat", "arguments": {"scenario": "campus"}
        })
        self.assertEqual(obj.run("分析网络")["status"], "error")

    def test_max_steps(self):
        obj = DynamicOrchestrator(self.registry, lambda payload: {
            "type": "tool_call", "tool": "query_kpi", "arguments": {"scenario": "campus"}
        }, max_steps=2)
        result = obj.run("持续查询")
        self.assertEqual(result["status"], "max_steps_reached")
        self.assertEqual(len(result["steps"]), 2)

    def test_unknown_tool(self):
        obj = DynamicOrchestrator(self.registry, lambda payload: {
            "type": "tool_call", "tool": "missing", "arguments": {}
        })
        self.assertEqual(obj.run("调用不存在工具")["status"], "error")

    def test_planner_exception(self):
        def broken(payload):
            raise RuntimeError("模拟模型异常")
        obj = DynamicOrchestrator(self.registry, broken)
        self.assertEqual(obj.run("分析网络")["status"], "error")

    def test_empty_request(self):
        obj = DynamicOrchestrator(self.registry, lambda payload: {
            "type": "final", "answer": "完成"
        })
        with self.assertRaises(ValueError):
            obj.run(" ")

    def test_evidence_recorded_after_tool_execution(self):
        decisions = iter([
            {
                "type": "tool_call",
                "tool": "query_kpi",
                "arguments": {"scenario": "校园"}
            },
            {
                "type": "final",
                "answer": "校园 KPI 查询完成，依据 E001。"
            },
        ])

        obj = DynamicOrchestrator(
            self.registry,
            lambda payload: next(decisions)
        )

        result = obj.run("查询校园 KPI")

        self.assertEqual(result["status"], "success")
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(
            result["evidence"][0]["evidence_id"], "E001"
        )
        self.assertEqual(
            result["evidence"][0]["tool_name"], "query_kpi"
        )

    def test_evidence_available_to_next_planner_call(self):
        observed = []

        def planner(payload):
            observed.append(payload)

            if payload["step"] == 1:
                return {
                    "type": "tool_call",
                    "tool": "query_kpi",
                    "arguments": {"scenario": "校园"}
                }

            return {
                "type": "final",
                "answer": "分析完成"
            }

        obj = DynamicOrchestrator(self.registry, planner)
        result = obj.run("查询校园 KPI")

        self.assertEqual(result["status"], "success")
        self.assertEqual(len(observed), 2)
        self.assertEqual(len(observed[1]["evidence"]), 1)
        self.assertEqual(
            observed[1]["evidence"][0]["evidence_id"], "E001"
        )

    def test_evidence_summary(self):
        decisions = iter([
            {
                "type": "tool_call",
                "tool": "query_kpi",
                "arguments": {"scenario": "校园"}
            },
            {
                "type": "final",
                "answer": "查询完成"
            },
        ])

        obj = DynamicOrchestrator(
            self.registry,
            lambda payload: next(decisions)
        )

        result = obj.run("查询校园 KPI")

        self.assertEqual(
            result["evidence_summary"]["total"], 1
        )
        self.assertEqual(
            result["evidence_summary"]["successful"], 1
        )
        self.assertEqual(
            result["evidence_summary"]["failed"], 0
        )



if __name__ == "__main__":
    unittest.main()
