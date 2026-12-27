"""注册检验为 inconclusive 时，metrics 中真实计算出的均值仍允许按原始精度引用。"""
import unittest
from agent_v2.metric_validator import check_metrics


class InconclusiveMetrics(unittest.TestCase):
    def test_inconclusive_metrics_allowed(self):
        row = {
            "evidence_id": "E003",
            "tool_name": "run_registered_test",
            "status": "success",
            "data": {
                "data_status": "ok",
                "query_ref": {"ap_id": "AP-03"},
                "hypothesis": {
                    "verifiable": True,
                    "status": "inconclusive",
                    "metrics": {"rsrp_avg": -98.094, "sinr_avg": -3.408},
                },
            },
        }
        for text in (
            "AP-03 RSRP -98.094 dBm E003。",
            "AP-03 SINR -3.408 dB E003。",
        ):
            with self.subTest(text=text):
                r = check_metrics(text, [row])
                self.assertEqual(r["status"], "passed", r)
                self.assertTrue(r["checks"][0]["ok"], r)

    def test_non_verifiable_still_rejected(self):
        row = {
            "evidence_id": "E003",
            "tool_name": "run_registered_test",
            "status": "success",
            "data": {
                "data_status": "ok",
                "query_ref": {"ap_id": "AP-03"},
                "hypothesis": {
                    "verifiable": False,
                    "status": "inconclusive",
                    "metrics": {"rsrp_avg": -98.094},
                },
            },
        }
        self.assertEqual(check_metrics("AP-03 RSRP -98.094 dBm E003。", [row])["status"], "failed")


if __name__ == "__main__":
    unittest.main()