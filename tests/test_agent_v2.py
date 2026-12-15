"""V2 工具注册中心和执行器单元测试。"""
import unittest

from agent_v2.registry import ToolRegistry
from agent_v2.executor import ToolExecutor


def mock_query_kpi(scenario: str, ap_id: str | None = None) -> dict:
    return {"scenario": scenario, "ap_id": ap_id}


class TestAgentV2(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry.from_mapping({"query_kpi": mock_query_kpi})
        self.executor = ToolExecutor(self.registry)

    def test_registry(self):
        self.assertTrue(self.registry.has_tool("query_kpi"))

    def test_parameter_schema(self):
        spec = self.registry.get_spec("query_kpi")
        self.assertEqual([p.name for p in spec.parameters], ["scenario", "ap_id"])
        self.assertTrue(spec.parameters[0].required)
        self.assertFalse(spec.parameters[1].required)

    def test_successful_execution(self):
        result = self.executor.execute(
            "query_kpi", {"scenario": "campus", "ap_id": "AP-01"}
        )
        self.assertEqual(result.status, "success")
        self.assertEqual(result.data["ap_id"], "AP-01")

    def test_missing_required_parameter(self):
        result = self.executor.execute("query_kpi", {})
        self.assertEqual(result.status, "error")
        self.assertIn("缺少必填参数", result.error)

    def test_unknown_parameter(self):
        result = self.executor.execute(
            "query_kpi", {"scenario": "campus", "unknown": "test"}
        )
        self.assertEqual(result.status, "error")
        self.assertIn("未知参数", result.error)

    def test_unknown_tool(self):
        result = self.executor.execute("not_exists", {})
        self.assertEqual(result.status, "error")


if __name__ == "__main__":
    unittest.main()
