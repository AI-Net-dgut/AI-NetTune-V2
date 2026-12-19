import unittest
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry

GOOD = "RSRP均值-91.5dBm，依据 E001 。"
BAD = "RSRP均值-81.5dBm，依据 E001 。"


class TestRetry(unittest.TestCase):
    def execute(self, revised=GOOD, first=BAD, enabled=True, limit=3, end="2026-01-03 10:00:00"):
        self.calls = []
        registry = ToolRegistry.from_mapping({"query_kpi": lambda: {
            "reply": "RSRP均值-91.5dBm。",
            "query_ref": {"start_time": "2026-01-03 09:00:00", "end_time": end}}})

        def planner(payload):
            self.calls.append(payload)
            if len(self.calls) == 1:
                return {"type": "tool_call", "tool": "query_kpi"}
            if len(self.calls) == 2:
                return {"type": "final", "answer": first}
            if isinstance(revised, Exception):
                raise revised
            return revised if isinstance(revised, dict) else {"type": "final", "answer": revised}

        agent = DynamicOrchestrator(registry, planner, retry_once=enabled, max_steps=limit)
        return agent.run("查询 RSRP", {"win_start": "2026-01-03 09:00:00", "win_end": "2026-01-03 10:00:00"})

    def test_correct(self):
        result = self.execute()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["answer"], GOOD)
        self.assertEqual(result["retry_count"], 1)
        self.assertTrue(result["initial_violations"])
        self.assertEqual(self.calls[-1]["available_tools"], [])
        self.assertEqual(self.calls[-1]["context"]["answer_correction"]["draft"], BAD)
        self.assertEqual(result["tool_calls"], 1)

    def test_wrong_reference(self):
        self.assertEqual(self.execute(first=GOOD.replace("E001", "E999"))["answer"], GOOD)

    def test_already_correct(self):
        self.assertEqual(self.execute(first=GOOD)["retry_count"], 0)

    def test_budget(self):
        self.assertEqual(self.execute(limit=2)["retry_count"], 0)

    def test_disabled(self):
        self.assertEqual(self.execute(enabled=False)["status"], "validation_failed")

    def test_bad_twice(self):
        r = self.execute(BAD, limit=6)
        self.assertEqual(r["status"], "validation_failed")
        self.assertEqual(len(self.calls), 3)
        self.assertIsNone(r["answer"])

    def test_drop(self):
        self.assertEqual(self.execute("查询完成，依据 E001 。")["status"], "validation_failed")

    def test_block_tools(self):
        r = self.execute({"type": "tool_call", "tool": "query_kpi"})
        self.assertEqual(r["tool_calls"], 1)
        self.assertEqual(r["status"], "validation_failed")

    def test_timeout(self):
        r = self.execute(TimeoutError())
        self.assertIsNone(r["answer"])
        self.assertFalse(r["answer_validation"]["ok"])

    def test_window(self):
        r = self.execute(end="2026-01-03 09:30:00")
        self.assertEqual(r["status"], "validation_failed")
        self.assertEqual(r["retry_count"], 0)
