import unittest
from agent_v2.answer_validator import validate_answer


class TestEmptyCases(unittest.TestCase):
    def check_line(self,line):
        rows=[dict(tool_name="retrieve_cases",evidence_id="E001",status="success",data=dict(cases=[])),
              dict(tool_name="query_kpi",evidence_id="E002",status="success")]
        return validate_answer(line+"。本次查询已完成 E002。", rows)["ok"]

    def test_reference_and_format(self):
        for line in ["未检索到已审核案例 E001","历史案例：未检索到已审核案例（证据 E001）",
                     "历史案例仅供参考，审核通过不等于现场证实，未检索到已审核案例 E001",
                     "未检索到已审核案例，仅供参考 [E001]","检索到 0 条已审核案例 E001",
                     "**历史案例检索结果：**未检索到已审核的历史案例（证据编号：E001）"]:
            with self.subTest(line=line):
                self.assertTrue(self.check_line(line))

    def test_never_infer(self):
        for line in ["历史案例仅供参考 E001","检索到 1 条已审核案例 E001",
                     "未检索到已审核案例，但当前正常 E001","未检索到已审核案例，历史曾有拥塞 E001",
                     "未检索到已审核案例，RSRP -120dBm E001","历史案例：当前无故障 E001",
                     "未检索到已审核案例 E999","未检索到已审核案例，另有1条待审 E001"]:
            with self.subTest(line=line):
                self.assertFalse(self.check_line(line))
