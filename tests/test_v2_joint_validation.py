"""联合校验回归。数值为测试夹具，不参与生产规则。"""
import unittest
from agent_v2.metric_validator import check_metrics
from agent_v2.window_validator import validate_window

A, B, C = ("2026-01-03 " + t for t in ("09:00:00", "09:18:00", "10:00:00"))
CTX = {"win_start": A, "win_end": C}
REF = {"start_time": A, "end_time": C}
CHECK = {"ok": True, "valid_evidence": ["E001"], "cited_evidence": ["E001"]}


def source(tool, **data):
    return {"status": "success", "tool_name": tool, "evidence_id": "E001",
            "data": {"query_ref": dict(REF), **data}}


def stats(v):
    return {"metrics": {"throughput": {"mean": v, "unit": "Mbps"}}}


class TestJointValidation(unittest.TestCase):
    def setUp(self):
        self.heat = source("get_heatmap", metric="rsrp", unit="dBm",
                           value_stats={"mean": -90.7526, "min": -110})
        self.compare = source("compare_windows", current_window=stats(29.1239),
                              baseline_window=stats(62.3784))
        self.compare["data"]["query_ref"].update(baseline_start="2026-01-03 07:59:59",
                                                 baseline_end="2026-01-03 08:59:59")
        self.fault = source("fault_diagnosis", detail={
            "kpi_evidence": [{"metric": "sinr", "avg_value": 1.54, "threshold": 5}],
            "ap_comparison": [{"ap_id": "AP-01", "rsrp_avg": -90.7, "sinr_avg": 1.5}],
            "anomaly_spans": [{"start": B, "end": C, "ap_id": "AP-01"}]})

    def verify(self, item, answer, ok=True):
        result = check_metrics(answer + " E001 。", [item])
        self.assertGreater(result["checked"], 0)
        self.assertEqual(result["status"], "passed" if ok else "failed", result)

    def test_grid_mean(self):
        self.verify(self.heat, "网格 RSRP 均值为 -90.7526 dBm")

    def test_grid_min_not_mean(self):
        self.verify(self.heat, "RSRP均值 -110dBm", False)

    def test_grid_unit(self):
        self.verify(self.heat, "RSRP均值 -90.7526dB", False)

    def test_no_data(self):
        self.heat["data"]["data_status"] = "no_data"
        self.verify(self.heat, "RSRP均值 -90.7526dBm", False)

    def test_diagnosis(self):
        self.verify(self.fault, "AP-01 SINR均值为1.54dB，RSRP均值-90.7dBm")

    def test_wrong_ap(self):
        self.verify(self.fault, "AP-02 RSRP均值-90.7dBm", False)

    def test_threshold(self):
        self.verify(self.fault, "SINR均值5dB", False)

    def test_hypothesis(self):
        self.verify(source("run_registered_test", hypothesis={"status": "refuted",
                    "metrics": {"rsrp_avg": -90.693}}), "RSRP均值-90.693dBm")

    def test_both(self):
        self.verify(self.compare, "当前窗口吞吐量均值29.1239Mbps，基准窗口吞吐量均值62.3784Mbps")

    def test_swap(self):
        self.verify(self.compare, "当前窗口吞吐量均值62.3784Mbps", False)

    def test_request(self):
        result = validate_window(CHECK, "对比结果 E001 。", [self.compare], "", CTX)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["window"]["requested"], (A, C))

    def span(self, text):
        return validate_window(CHECK, text, [self.fault], "", CTX)["ok"]

    def test_span(self):
        self.assertTrue(self.span(f"AP-01 异常时段为 {B} 至 {C} E001 。"))

    def test_invented(self):
        self.assertFalse(self.span(f"AP-01 异常时段为 2026-01-03 09:19:00 至 {C} E001 。"))

    def test_span_wrong_ap(self):
        self.assertFalse(self.span(f"AP-02 异常时段为 {B} 至 {C} E001 。"))

    def test_span_wrong_reference(self):
        self.assertFalse(self.span(f"研判 E001 。AP-01 异常时段为 {B} 至 {C} E002 。"))

    def test_span_as_query(self):
        self.assertFalse(self.span(f"查询窗口为 {B} 至 {C} E001 。"))
