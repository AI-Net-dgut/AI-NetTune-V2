"""V2 工具窗口四字段（query_ref / effective_window / data_range / data_status / range_notice）测试。

使用仓库真实 2026-01 演示数据，关闭 LLM，仅验证工具返回契约与区间语义。
"""
import os
import unittest

os.environ["NETTUNE_ENABLE_LLM"] = "0"

import main  # noqa: E402


class TestToolWindowFields(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = main.tool_query_kpi("校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        cls.fault = main.tool_fault_diagnosis("校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00")

    def test_query_kpi_normal_window_fields(self):
        d = self.net
        self.assertEqual(d["query_ref"]["start_time"], "2026-01-03 09:00:00")
        self.assertEqual(d["query_ref"]["end_time"], "2026-01-03 10:00:00")
        self.assertEqual(d["effective_window"], {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"})
        self.assertEqual(d["data_range"], {"start": main.TOOL_WINDOW_START, "end": main.TOOL_WINDOW_END})
        self.assertEqual(d["data_status"], "ok")
        self.assertEqual(d["range_notice"], "")

    def test_fault_diagnosis_normal_window_fields(self):
        d = self.fault
        self.assertEqual(d["query_ref"]["start_time"], "2026-01-03 09:00:00")
        self.assertEqual(d["effective_window"], {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"})
        sup = main._supported_range()
        self.assertEqual(d["data_range"], {"start": sup[0], "end": sup[1]})
        self.assertEqual(d["detail"]["data_range"], d["data_range"])
        self.assertEqual(d["detail"]["range_notice"], "")
        self.assertEqual(d["data_status"], "ok")
        self.assertEqual(d["range_notice"], "")

    def test_query_kpi_clips_to_network_range(self):
        d = main.tool_query_kpi("校园", "2026-01-30 23:00:00", "2026-01-31 01:00:00")
        self.assertEqual(d["query_ref"]["start_time"], "2026-01-30 23:00:00")  # 请求口径保留
        self.assertEqual(d["query_ref"]["end_time"], "2026-01-31 01:00:00")
        self.assertEqual(d["effective_window"], {"start": "2026-01-30 23:00:00", "end": "2026-01-30 23:59:00"})
        self.assertEqual(d["data_range"]["end"], "2026-01-30 23:59:00")
        self.assertTrue(d["range_notice"])
        self.assertEqual(d["data_status"], "ok")

    def test_query_kpi_fully_outside_network_range(self):
        d = main.tool_query_kpi("校园", "2026-02-10 09:00:00", "2026-02-10 10:00:00")
        self.assertIsNone(d["effective_window"])
        self.assertEqual(d["data_status"], "no_data")
        self.assertIn("超出网络数据支持范围", d["range_notice"])
        self.assertEqual(d["query_ref"]["start_time"], "2026-02-10 09:00:00")

    def test_fault_diagnosis_partial_outside_support(self):
        d = main.tool_fault_diagnosis("校园", "2026-01-07 23:00:00", "2026-01-08 01:00:00")
        self.assertEqual(d["query_ref"]["end_time"], "2026-01-08 01:00:00")
        self.assertEqual(d["effective_window"], {"start": "2026-01-07 23:00:00", "end": "2026-01-07 23:59:00"})
        self.assertEqual(d["data_range"]["end"], "2026-01-07 23:59:00")
        self.assertIn("裁剪", d["range_notice"])
        self.assertEqual(d["detail"]["range_notice"], d["range_notice"])
        self.assertEqual(d["data_status"], "ok")

    def test_fault_diagnosis_fully_outside_support(self):
        d = main.tool_fault_diagnosis("校园", "2026-01-20 09:00:00", "2026-01-20 10:00:00")
        self.assertIsNone(d["effective_window"])
        self.assertEqual(d["data_status"], "no_data")
        self.assertIn("超出支撑范围", d["range_notice"])
        self.assertEqual(d["detail"]["range_notice"], d["range_notice"])
        self.assertIn("超出数据范围", d["detail"]["reason"])
        self.assertEqual(d["detail"]["data_range"], d["data_range"])

    def test_fault_diagnosis_no_sample_branch_keeps_range_fields(self):
        d = main.tool_fault_diagnosis("校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00",
                                      user_id="UE-99")
        self.assertEqual(d["data_status"], "no_data")
        self.assertEqual(d["detail"]["data_range"], d["data_range"])
        self.assertEqual(d["detail"]["range_notice"], "")
        self.assertIn("无采样", d["detail"]["reason"])


if __name__ == "__main__":
    unittest.main()