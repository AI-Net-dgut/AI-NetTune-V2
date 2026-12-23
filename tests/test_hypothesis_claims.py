import unittest
from agent_v2.answer_validator import validate_answer
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry


def source(hid, status, eid="E001"):
    return dict(evidence_id=eid, tool_name="run_registered_test", status="success",
                data=dict(hypothesis=dict(hypothesis_id=hid, status=status)))


class TestHypothesisClaims(unittest.TestCase):
    def setUp(self):
        self.rows = [source("h-1234abcd", "refuted"), source("h-1234abce", "supported", "E002")]

    def ok(self, text):
        return validate_answer(text, self.rows)["ok"]

    def test_pair(self):
        self.assertTrue(self.ok("h-1234abcd 结果 refuted（反驳） E001，h-1234abce supported E002。"))

    def test_prefix(self):
        self.assertFalse(self.ok("状态为 supported 的假设 h-1234abcd E001。"))

    def test_missing_reference(self):
        self.assertFalse(self.ok("假设状态 supported。另见 E001。"))

    def test_reverse(self):
        self.assertFalse(self.ok("h-1234abcd 弱覆盖假设，状态为 supported（支持） E001。"))

    def test_mixed(self):
        self.assertFalse(self.ok("h-1234abcd refuted（支持） E001。"))

    def test_external(self):
        self.rows = [source("h-1234abcd","inconclusive")]
        self.assertFalse(self.ok("h-1234abcd supported E001。"))
        self.assertTrue(self.ok("h-1234abcd inconclusive（证据不足） E001。"))

    def test_chinese(self):
        self.assertFalse(self.ok("弱覆盖假设核查结果为支持 E001。"))
        self.assertTrue(self.ok("弱覆盖假设核查结果为反驳 E001。"))

    def test_wrong_ref(self):
        self.assertFalse(self.ok("h-1234abcd supported E002。"))

    def test_unknown(self):
        self.assertFalse(self.ok("h-00000000 refuted E001。"))

    def test_crossed(self):
        self.assertFalse(self.ok("h-1234abcd refuted E002，h-1234abce supported E001。"))

    def test_plain(self):
        self.assertTrue(self.ok("没有支持证据，需人工复核 E001。"))

    def test_orchestration(self):
        def run_registered_test():
            return self.rows[0]["data"]
        registry = ToolRegistry.from_mapping({"run_registered_test": run_registered_test})
        for label, expected in (("supported","validation_failed"),("refuted","success")):
            decisions = iter([dict(type="tool_call",tool="run_registered_test",arguments={}),
                              dict(type="final",answer=f"h-1234abcd {label} E001。")])
            result = DynamicOrchestrator(registry,lambda _:next(decisions)).run("核查")
            self.assertEqual(result["status"],expected,result)
