
"""统一证据管理模块单元测试。"""

import unittest

from agent_v2.evidence import EvidenceManager


class TestEvidenceManager(unittest.TestCase):

    def setUp(self):
        self.manager = EvidenceManager()

    def test_add_successful_evidence(self):
        result = {
            "tool_name": "query_kpi",
            "status": "success",
            "data": {
                "reply": "RSRP均值-91.5dBm",
                "query_ref": {
                    "scenario": "校园",
                    "start_time": "2026-01-01 00:00:00",
                    "end_time": "2026-01-30 23:59:00",
                },
            },
            "error": None,
        }

        record = self.manager.add_tool_result(
            1, "query_kpi", {"scenario": "校园"}, result
        )

        self.assertEqual(record["evidence_id"], "E001")
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["metadata"]["scenario"], "校园")
        self.assertEqual(
            record["metadata"]["win_start"],
            "2026-01-01 00:00:00",
        )

    def test_add_failed_evidence(self):
        result = {
            "status": "error",
            "data": None,
            "error": "模拟查询失败",
        }

        self.manager.add_tool_result(
            1, "query_kpi", {}, result
        )

        self.assertEqual(len(self.manager.failed_evidence()), 1)
        self.assertEqual(len(self.manager.successful_evidence()), 0)

    def test_multiple_evidence_ids(self):
        for i in range(1, 4):
            self.manager.add_tool_result(
                i,
                "query_kpi",
                {},
                {"status": "success", "data": {"value": i}},
            )

        records = self.manager.list_evidence()

        self.assertEqual(
            [x["evidence_id"] for x in records],
            ["E001", "E002", "E003"],
        )

    def test_summary(self):
        self.manager.add_tool_result(
            1, "query_kpi", {},
            {"status": "success", "data": {"value": 1}},
        )

        self.manager.add_tool_result(
            2, "fault_diagnosis", {},
            {"status": "error", "error": "测试错误"},
        )

        summary = self.manager.summary()

        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["successful"], 1)
        self.assertEqual(summary["failed"], 1)

    def test_returned_data_is_isolated(self):
        source = {
            "status": "success",
            "data": {"value": 100},
        }

        self.manager.add_tool_result(
            1, "query_kpi", {}, source
        )

        source["data"]["value"] = 999

        self.assertEqual(
            self.manager.list_evidence()[0]["data"]["value"],
            100,
        )


if __name__ == "__main__":
    unittest.main()
