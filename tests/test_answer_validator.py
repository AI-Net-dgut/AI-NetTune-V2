
import unittest

from agent_v2.answer_validator import validate_answer


class TestAnswerValidator(unittest.TestCase):

    def setUp(self):
        self.evidence = [
            {
                "evidence_id": "E001",
                "tool_name": "query_kpi",
                "status": "success",
                "data": {"reply": "RSRP均值-91.5dBm"},
            },
            {
                "evidence_id": "E002",
                "tool_name": "fault_diagnosis",
                "status": "success",
                "data": {"reply": "发现覆盖异常"},
            },
            {
                "evidence_id": "E003",
                "tool_name": "forecast",
                "status": "error",
                "data": None,
            },
        ]

    def test_valid_evidence_reference(self):
        result = validate_answer(
            "校园网络指标正常，依据 E001。",
            self.evidence,
        )
        self.assertTrue(result["ok"])

    def test_unknown_evidence_reference(self):
        result = validate_answer(
            "分析结果依据 E099。",
            self.evidence,
        )
        self.assertFalse(result["ok"])

    def test_failed_evidence_reference(self):
        result = validate_answer(
            "预测结果依据 E003。",
            self.evidence,
        )
        self.assertFalse(result["ok"])

    def test_missing_evidence_reference(self):
        result = validate_answer(
            "校园网络分析已经完成。",
            self.evidence,
        )
        self.assertFalse(result["ok"])

    def test_multiple_valid_references(self):
        result = validate_answer(
            "KPI 查询和故障研判分别依据 E001、E002。",
            self.evidence,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(
            result["valid_evidence"],
            ["E001", "E002"],
        )

    def test_empty_answer(self):
        result = validate_answer("", self.evidence)
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
