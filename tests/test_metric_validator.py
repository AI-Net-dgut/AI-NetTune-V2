import unittest
from agent_v2.metric_validator import check_metrics
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry

REPLY = ("截至2026-01-30 23:59:00，网络整体：当前时段运行平稳。RSRP均值-91.5dBm，"
         "SINR均值6.6dB，平均吞吐量55.8Mbps，PRB利用率35.6%，共129600条采样。")


def evidence(ref="E001", reply=REPLY, status="success", tool="query_kpi"):
    return dict(evidence_id=ref, status=status, tool_name=tool, data={"reply": reply})


class TestMetrics(unittest.TestCase):
    def check(self, answer):
        return check_metrics(answer, [evidence()])

    def test_real_format(self):
        r = self.check("RSRP 为 −91.50 dBm，SINR 6.6 dB，吞吐量55.8 Mbps，PRB 利用率35.6％，依据 E001。")
        self.assertEqual(r["status"], "passed")
        self.assertEqual(r["checked"], 4)

    def test_wrong_sign(self):
        self.assertEqual(self.check("RSRP 91.5dBm E001")["status"], "failed")

    def test_swapped(self):
        self.assertEqual(self.check("SINR 55.8dB E001")["status"], "failed")

    def test_wrong_unit(self):
        self.assertEqual(self.check("吞吐量55.8Gbps E001")["status"], "failed")

    def test_unquoted(self):
        r = check_metrics("RSRP -80dBm E001", [evidence(), evidence("E002", "RSRP -80dBm")])
        self.assertEqual(r["status"], "failed")

    def test_two_sentences(self):
        r = check_metrics("RSRP -80dBm E001。RSRP -91.5dBm E002。",
                          [evidence(), evidence("E002", "RSRP -80dBm")])
        self.assertEqual(len(r["violations"]), 2)

    def test_failed_source(self):
        r = check_metrics("SINR 6.6dB E001", [evidence(status="error")])
        self.assertEqual(r["status"], "failed")

    def test_other_source(self):
        r = check_metrics("SINR 6.6dB E001", [evidence(tool="fault_diagnosis")])
        self.assertEqual(r["status"], "failed")

    def test_no_metric(self):
        self.assertEqual(self.check("2026年共129600条，依据 E001。")["status"], "not_checked")

    def test_orchestrator_rejects_wrong_value(self):
        registry = ToolRegistry.from_mapping({"query_kpi": lambda: {"reply": REPLY}})
        steps = iter([{"type": "tool_call", "tool": "query_kpi", "arguments": {}},
                      {"type": "final", "answer": "RSRP 为 -30dBm，依据 E001。"}])
        r = DynamicOrchestrator(registry, lambda payload: next(steps)).run("查询")
        self.assertEqual(r["status"], "validation_failed")
        self.assertIsNone(r["answer"])
        self.assertEqual(r["answer_validation"]["metrics"]["status"], "failed")
