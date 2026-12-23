import unittest
from agent_v2.answer_validator import validate_answer
from agent_v2.registry import ToolRegistry
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.hypothesis_refs import MISSING, review_line

H = dict(hypothesis_id="h-e1692408", status="refuted", verifiable=True,
         test_id="weak_coverage", params={"ap_id":"AP-01"}, object="AP-01")
R = dict(evidence_id="E001",tool_name="run_registered_test",status="success",data={"hypothesis":H})
C = dict(violations=[MISSING],window={"status":"passed"},valid_evidence=["E001"])
LINE = "AP-01 弱覆盖假设状态为 refuted（反驳）。"
A = "h-e1692408 refuted E001。"

class TestVerifiedRefs(unittest.TestCase):
    def test_known(self):
        self.assertEqual(validate_answer(A,[R])["cited_evidence"],["E001"])
        self.assertTrue(validate_answer(A,[R])["ok"])
    def test_standalone(self):
        for ref in ("E1692408","e1692408","E999","h-e1692409"):
            self.assertFalse(validate_answer(A+ref,[R])["ok"])
    def test_no_ref(self):
        self.assertFalse(validate_answer("h-e1692408 refuted",[R])["ok"])
    def test_wrong_state(self):
        self.assertFalse(validate_answer(A.replace("refuted","supported"),[R])["ok"])
    def test_failed(self):
        self.assertFalse(validate_answer(A,[dict(R,status="failed")])["ok"])
    def test_mismatch(self):
        for text in (LINE.replace("01","02"),LINE.replace("反驳","支持"),LINE.replace("refuted","supported"),LINE+LINE,"状态 refuted。"):
            self.assertIsNone(review_line(text,[R],C))
    def test_ambiguous(self):
        self.assertIsNone(review_line(LINE,[R,R],C))
    def test_require_evidence(self):
        for c in (dict(C,valid_evidence=[]),dict(C,window={"status":"failed"}),dict(C,violations=[MISSING,"其他违规"])):
            self.assertIsNone(review_line(LINE,[R],c))
    def execute(self,line,enabled=True):
        start,end="2026-01-03 09:00:00","2026-01-03 10:00:00"
        def run_registered_test():
            return dict(hypothesis=dict(H,metrics={"rsrp_avg":-90.693}),data_status="ok",
                        query_ref={"start_time":start,"end_time":end})
        reg=ToolRegistry.from_mapping({"run_registered_test":run_registered_test})
        decisions=iter([dict(type="tool_call",tool="run_registered_test"),
                        dict(type="final",answer=line)])
        return DynamicOrchestrator(reg,lambda _:next(decisions),retry_once=enabled).run("核查",dict(win_start=start,win_end=end))
    def test_repair(self):
        r=self.execute("RSRP均值-90.693dBm E001。"+LINE)
        self.assertEqual(r["status"],"success",r)
        self.assertEqual((r["tool_calls"],r["retry_count"]),(1,1))
        self.assertEqual(r["answer_validation"]["metrics"]["checked"],1)
        self.assertIn("反驳） E001",r["answer"])
    def test_wrong_metric(self):
        self.assertIsNone(self.execute("RSRP均值-20dBm E001。"+LINE)["answer"])
    def test_disabled(self):
        self.assertIsNone(self.execute("检验 E001。"+LINE,False)["answer"])
