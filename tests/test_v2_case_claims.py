import unittest
from agent_v2.answer_validator import validate_answer


class TestCaseClaims(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(evidence_id="E001",tool_name="retrieve_cases",status="success"),
                     dict(evidence_id="E002",tool_name="fault_diagnosis",status="success")]

    def ok(self, answer):
        return validate_answer(answer,self.rows)["ok"]

    def test_history(self):
        self.assertTrue(self.ok("历史案例中曾发生拥塞 E001。当前故障活跃 E002。"))

    def test_caution(self):
        self.assertTrue(self.ok("历史有拥塞案例，当前仍需核实 E001。"))

    def test_current(self):
        self.assertFalse(self.ok("有相关指标 E002。本次已经确认校园发生拥塞 E001。"))

    def test_mixed(self):
        self.assertFalse(self.ok("历史曾发生拥塞，但当前确认弱覆盖 E001 E002。"))

    def test_normal(self):
        self.assertFalse(self.ok("现网正常 E001。"))

    def test_no_history(self):
        self.assertTrue(self.ok("当前网络拥塞 E002。"))

    def test_unqualified(self):
        self.assertFalse(self.ok("AP-01 存在弱覆盖 E001。"))

    def test_disclaimer(self):
        self.assertTrue(self.ok("历史案例不能确认当前故障 E001。"))

    def test_disclaimer_with_claim(self):
        self.assertFalse(self.ok("历史案例不能确认当前故障，但本次已确认拥塞 E001。"))
