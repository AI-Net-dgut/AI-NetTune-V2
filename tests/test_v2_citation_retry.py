"""多来源、不同精度与遗漏引用的联合回归。"""
import unittest

from agent_v2.registry import ToolRegistry
from agent_v2.orchestrator import DynamicOrchestrator

START, END = "2026-01-03 09:00:00", "2026-01-03 10:00:00"
CTX = {"win_start": START, "win_end": END}
BASE = {"query_ref": {"start_time": START, "end_time": END}, "data_status": "ok"}
FIRST = ("SINR均值1.54dB E001 。PRB利用率81.8%。RSRP均值-90.7dBm E001 。"
         "RSRP均值-90.693dBm E002 。SINR均值1.54dB E001 。RSRP均值-90.693dBm E001 。")
FIXED = ("SINR均值1.54dB E001 。PRB利用率81.8% E001 。RSRP均值-90.7dBm E001 。"
         "RSRP均值-90.693dBm E002 。")


class TestCitationRetry(unittest.TestCase):
    def execute(self, first=FIRST, revised=FIXED, prb=81.761, limit=5):
        def diagnosis():
            return {**BASE, "detail": {
                "kpi_evidence": [{"metric": "sinr", "avg_value": 1.54, "threshold": 5}],
                "ap_comparison": [{"ap_id": "AP-01", "prb_avg": 81.8, "rsrp_avg": -90.7}]}}

        def hypothesis():
            return {**BASE, "hypothesis": {"status": "refuted", "verifiable": True,
                    "metrics": {"rsrp_avg": -90.693, "prb_avg": prb}}}

        registry = ToolRegistry.from_mapping({"fault_diagnosis": diagnosis,
                                              "run_registered_test": hypothesis})
        self.guide = []
        actions = iter([{"type": "tool_call", "tool": name}
                        for name in ("fault_diagnosis", "run_registered_test")] +
                       [{"type": "final", "answer": first}, {"type": "final", "answer": revised}])

        def plan(payload):
            correction = payload["context"].get("answer_correction")
            if correction:
                self.assertEqual(payload["available_tools"], [])
                self.guide = correction["citation_guide"]
            return next(actions)

        return DynamicOrchestrator(registry, plan, max_steps=limit, retry_once=True).run("核查", CTX)

    def test_joint_rewrite(self):
        r = self.execute()
        self.assertEqual(r["status"], "success")
        self.assertEqual((r["tool_calls"], r["retry_count"]), (2, 1))
        self.assertEqual(len(r["initial_violations"]), 2)
        self.assertEqual(len(self.guide), 4)
        self.assertIn("PRB 81.8 % → E001.detail.ap_comparison.prb_avg", self.guide)
        self.assertIn("RSRP -90.693 dBm → E002.hypothesis.metrics.rsrp_avg", self.guide)

    def test_ambiguous(self):
        self.assertEqual(self.execute(prb=81.8)["retry_count"], 0)

    def test_wrong_ap(self):
        self.assertEqual(self.execute(FIRST.replace("PRB", "AP-02 PRB"))["retry_count"], 0)

    def test_unsupported_precision(self):
        self.assertEqual(self.execute(FIRST.replace("81.8%", "81.79%"))["retry_count"], 0)

    def test_wrong_unit(self):
        self.assertEqual(self.execute(FIRST.replace("81.8%", "81.8dBm"))["retry_count"], 0)

    def test_no_source_switch(self):
        self.assertEqual(self.execute(FIRST.replace("RSRP均值-90.693dBm E002 。", ""),
                                      revised=FIXED)["retry_count"], 0)

    def test_still_wrong(self):
        r = self.execute(revised=FIRST)
        self.assertEqual(r["status"], "validation_failed")
        self.assertIsNone(r["answer"])
        self.assertEqual(r["retry_count"], 1)

    def test_missing_prb_after_revision(self):
        r = self.execute(revised=FIXED.replace("PRB利用率81.8% E001 。", ""))
        self.assertEqual(r["status"], "validation_failed")
        self.assertIsNone(r["answer"])

    def test_budget(self):
        self.assertEqual(self.execute(limit=3)["retry_count"], 0)

    def test_first_pass(self):
        r = self.execute(first=FIXED)
        self.assertEqual((r["status"], r["retry_count"]), ("success", 0))
