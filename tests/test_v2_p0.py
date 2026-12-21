"""固定规划器回放，不访问外部模型。"""
import unittest
from agent_v2.api import analyze, AnalysisRequest, TOOLS
from agent_v2.registry import ToolRegistry
from agent_v2.metric_validator import check_metrics
from agent_v2.window_validator import validate_window

A, B = "2026-01-02 01:00:00", "2026-01-02 02:00:00"
REF = {"start_time": A, "end_time": B, "scenario": "校园"}
REQUEST = AnalysisRequest(message="查询", window_start=A, window_end=B)


def call(*data, answer="没有可用数据。", tool="query_kpi"):
    items = iter(data)
    def run(scenario, win_start, win_end):
        return {"query_ref": dict(REF), **next(items)}
    registry = ToolRegistry.from_mapping({name: run for name in TOOLS})
    def planner(p):
        if len(p["evidence"]) < len(data):
            return {"type": "tool_call", "tool": tool, "arguments": {}}
        return {"type": "final", "answer": answer}
    return analyze(REQUEST, registry, planner)


class TestUnavailable(unittest.TestCase):
    def test_no_data(self):
        r = call({"data_status": "no_data"})
        self.assertEqual(r["code"], 0)
        d = r["data"]
        self.assertEqual(d["status"], "success")
        self.assertEqual(d["presentation"]["verdict"]["status"], "insufficient_data")
        self.assertEqual(d["presentation"]["facts"], [])
        self.assertEqual(d["answer_validation"]["metrics"]["status"], "not_checked")
        self.assertFalse(d["evidence"][0]["cited"])

    def test_no_model_claims_exposed(self):
        d = call({"data_status": "no_data"}, answer="严重故障 RSRP -130dBm E001 。")["data"]
        self.assertNotIn("严重故障", str(d))
        self.assertNotIn("-130", str(d))

    def test_compare(self):
        r = call({"data_status":"insufficient_data"}, tool="compare_windows")
        self.assertIn("基准窗口", r["data"]["answer"])
        self.assertIsNone(r["data"]["presentation"]["data_quality"]["sample_count"])

    def test_registered_small_sample(self):
        h = {"status":"inconclusive", "metrics":{"sample_count": 2}, "verifiable":True}
        r = call({"data_status":"ok", "hypothesis":h}, tool="run_registered_test")
        self.assertEqual(r["data"]["presentation"]["verdict"]["status"], "insufficient_data")

    def test_external_not_missing(self):
        r = call({"data_status":"not_applicable"}, tool="run_registered_test")
        self.assertEqual(r["code"], 40901)

    def test_wrong_window(self):
        r = call({"data_status":"no_data", "query_ref":{**REF,"end_time":A}})
        self.assertEqual(r["code"], 40901)

    def test_wrong_scenario(self):
        self.assertEqual(call({"data_status":"no_data","query_ref":{**REF,"scenario":"商场"}})["code"], 40901)

    def test_not_masking_mixed(self):
        r = call({"data_status":"no_data"}, {"data_status":"ok"}, answer="均正常 E001 E002 。")
        self.assertEqual(r["code"], 40901)
        self.assertIsNone(r["data"]["answer"])

    def test_multiple_missing(self):
        r = call({"data_status":"no_data"}, {"data_status":"insufficient_data"})
        self.assertEqual(r["data"]["presentation"]["data_quality"]["data_status"], "insufficient_data")
        self.assertEqual(len(r["data"]["steps"]),2)

    def test_no_inference_from_text(self):
        self.assertEqual(call({"reply":"未找到采样"})["code"],40901)

    def test_tool_error(self):
        self.assertEqual(call({"data_status":"no_data", "status":"error"})["code"],40901)

    def test_budget(self):
        self.assertEqual(call(*[{"data_status":"no_data"}]*5)["code"],40902)


class TestAP(unittest.TestCase):
    def setUp(self):
        self.detail = {"ap_comparison":[{"ap_id":"AP-01","rsrp_avg":-92.3,"sinr_avg":6.5},
                                        {"ap_id":"AP-02","rsrp_avg":-90.6,"sinr_avg":8.5}]}
        self.row = {"tool_name":"fault_diagnosis", "status":"success","evidence_id":"E001",
                    "data":{"query_ref":REF, "detail":self.detail}}
        self.answer = "AP-01 RSRP均值-92.3dBm，SINR 6.5dB，AP-02 RSRP均值-90.6dBm E001 。"

    def test_multi(self):
        m = check_metrics(self.answer,[self.row])
        self.assertEqual(m["status"],"passed")
        self.assertEqual([x["ap_ids"] for x in m["checks"]],[["AP-01"],["AP-01"],["AP-02"]])

    def test_swapped(self):
        r = call({"detail": self.detail}, tool="fault_diagnosis",
                 answer="AP-01 RSRP -90.6dBm，AP-02 RSRP -92.3dBm E001 。")
        self.assertEqual(r["code"],40901)

    def test_api(self):
        self.assertEqual(call({"detail": self.detail}, tool="fault_diagnosis",answer=self.answer)["code"],0)

    def test_ambiguous(self):
        self.assertEqual(check_metrics("AP-01、AP-02 的 RSRP -92.3dBm E001 。",[self.row])["status"],"failed")

    def test_kpi_scope(self):
        self.row.update(tool_name="query_kpi", data={"query_ref":{**REF,"ap_id":"AP-01"},"reply":"RSRP -92.3dBm"})
        self.assertEqual(check_metrics("AP-02 RSRP -92.3dBm E001 。",[self.row])["status"],"failed")

    def test_precisions(self):
        self.detail.update(ap_filter="AP-01", kpi_evidence=[{"metric":"sinr","avg_value":6.54}])
        for value, expected in [(6.54,"passed"),(6.5,"passed"),(6.55,"failed")]:
            self.assertEqual(check_metrics(f"AP-01 SINR {value}dB E001 。",[self.row])["status"], expected)

    def test_intervals(self):
        mid = "2026-01-02 01:30:00"
        self.detail["anomaly_spans"] = [{"ap_id":"AP-01","start":A,"end":mid},
                                        {"ap_id":"AP-02","start":mid,"end":B}]
        s = f"AP-01 异常时段为 {A} 至 {mid}，AP-02 异常时段为 {mid} 至 {B} E001 。"
        for answer, expected in [(s, True),(s.replace("AP-02","AP-03"),False)]:
            r = validate_window({"ok":True,"valid_evidence":["E001"],"cited_evidence":["E001"]},
                                answer,[self.row],"",{"win_start":A,"win_end":B})
            self.assertEqual(r["ok"],expected)

    def test_unrelated_measurements(self):
        self.detail.update(ap_filter="AP-01", kpi_evidence=[{"metric":"sinr","avg_value":16.54}])
        self.assertEqual(check_metrics("AP-01 SINR 6.5dB E001 。",[self.row])["status"],"failed")

    def test_per_ap_sources(self):
        rows = [{"tool_name":"query_kpi","status":"success","evidence_id":f"E00{i}",
                 "data":{"query_ref":{**REF,"ap_id":f"AP-0{i}"},"reply":f"SINR {i}dB"}}
                for i in (1,2)]
        text = "AP-01 SINR 1dB E001 ，AP-02 SINR 2dB E002 。"
        self.assertEqual(check_metrics(text, rows)["status"], "passed")
        self.assertEqual(check_metrics(text.replace("E001","E002"), rows)["status"], "failed")
