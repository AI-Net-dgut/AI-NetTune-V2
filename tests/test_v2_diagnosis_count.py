"""针对上传的 C01 失败记录和真实同窗数据；未留存原稿，构造等价违规。"""
import json
import unittest
from agent_v2.api import AnalysisRequest, analyze
from agent_v2.registry import create_default_registry
from agent_v2.metric_validator import check_metrics

START, END = "2026-01-03 09:00:00", "2026-01-03 10:00:00"
Q = "分析 AP-01 当前性能问题的原因，区分弱覆盖和拥塞，并说明依据与限制。"
SINR = "AP-01 SINR 均值 1.54 dB E001 。"
COUNT = "AP-01 占用率越阈频段最大数 50 个 E001 。"
BAD_SINR = "AP-01 SINR 1.54 dB。"
BAD_COUNT = "50 个频段 E001 。"
BAD_ERRORS = [
    "SINR 1.54dB：未找到同口径证据，请在本句标明来源及当前或基准窗口",
    "频段 50个：缺少同句、同对象的有效结构化证据",
]


class DiagnosisCount(unittest.TestCase):
    def execute(self, first, revised=(SINR, COUNT), omit=False):
        req = AnalysisRequest(message=Q, window_start=START, window_end=END, include_debug=True)
        corrections = []
        def planner(p):
            rows = p["evidence"]
            n = len(rows)
            if not n:
                return dict(type="tool_call", tool="fault_diagnosis", arguments=dict(ap_id="AP-01"))
            if n < 3:
                return dict(type="tool_call", tool="run_registered_test", arguments=dict(
                            test_id="congestion" if n==1 else "weak_coverage", ap_id="AP-01"))
            original = rows[0]["data"]
            self.assertEqual(original["sample_count"], 183)
            self.assertIn({"metric":"spectrum_occupancy_bands","avg_value":50,"threshold":40,"status":"异常"},
                          original["detail"]["kpi_evidence"])
            lines = [f'{h["hypothesis_id"]} AP-01 {h["test_name"]} 状态为 {h["status"]} {h["evidence_id"]} 。'
                     for r in rows[1:] for h in [r["data"]["hypothesis"]]]
            correction = p["context"].get("answer_correction")
            header = first
            if correction:
                corrections.append(correction)
                self.assertEqual(p["available_tools"], [])
                header = revised
                if omit:
                    lines = lines[:-1]
            return dict(type="final",answer="\n".join([*header,*lines]))
        r = analyze(req,create_default_registry(),planner)
        return (json.loads(r.body) if hasattr(r,"body") else r), corrections

    def test_report_reproduction_and_repair(self):
        r, trace = self.execute((BAD_SINR,BAD_COUNT))
        self.assertEqual(r["code"],0,r)
        d=r["data"]
        self.assertEqual(d["retry_count"],1)
        self.assertEqual(d["initial_violations"],BAD_ERRORS)
        self.assertEqual(trace[0]["kind"],"diagnosis_count_citations")
        self.assertEqual({h["status"] for h in d["hypotheses"]},{"supported","refuted"})
        checks=d["answer_validation"]["metrics"]["checks"]
        self.assertEqual({m["metric"] for m in checks},{"SINR","占用率越阈频段最大数"})
        self.assertTrue(all(m["ok"] and m["sources"] for m in checks))

    def test_count_only_and_missing_citation_only(self):
        for first in ((SINR,BAD_COUNT),(BAD_SINR,COUNT),(SINR,"占用率越阈频段最大数 50 个 E001 。")):
            with self.subTest(first=first):
                r,trace=self.execute(first)
                self.assertEqual(r["code"],0,r)
                self.assertEqual(len(trace),1)
                self.assertEqual(r["data"]["retry_count"],1)

    def test_no_retry_for_wrong_values(self):
        for first in ((SINR,"40个频段 E001 。"),
                      ("AP-02 SINR 1.54 dB。",BAD_COUNT),
                      ("AP-01 SINR 1.53 dB。",BAD_COUNT)):
            with self.subTest(first=first):
                r,trace=self.execute(first)
                self.assertEqual(r["code"],40901,r)
                self.assertIsNone(r["data"]["answer"])
                self.assertFalse(trace)

    def test_repaired_result_must_keep_both_claims_and_hypotheses(self):
        for revised,omit in (((SINR,),False),((SINR,COUNT),True),
                             ((SINR,"AP-01 占用率越阈频段最大数 40 个 E001 。"),False),
                             ((SINR,"50个频段 E001 。"),False)):
            with self.subTest(revised=revised,omit=omit):
                r,trace=self.execute((BAD_SINR,BAD_COUNT),revised,omit)
                self.assertEqual(r["code"],40901,r)
                self.assertIsNone(r["data"]["answer"])
                self.assertEqual(len(trace),1)

    def test_explicit_counts(self):
        d={"evidence_id":"E001","tool_name":"fault_diagnosis","status":"success","data":{
            "data_status":"ok","query_ref":{"ap_id":"AP-01"},"detail":{
                "anomaly_scope":"window","ap_filter":"AP-01","kpi_evidence":[
                    {"metric":"spectrum_occupancy_bands","avg_value":50,"threshold":40,"status":"异常"},
                    {"metric":"spectrum_power_bands","avg_value":42,"threshold":40,"status":"异常"}]}}}
        for text,ok in [
            (COUNT,True),
            ("AP-01 频谱占用越阈频段 50 个 E001。",True),
            ("AP-01 占用率越阈频段数为 50 个 E001。",True),
            ("AP-01 有 50 个占用率越阈频段 E001。",True),
            ("AP-01 功率越阈频段最大数 42 个 E001。",True),
            ("AP-01 功率越阈频段最大数 50 个 E001。",False),
            ("AP-01 占用率越阈频段最大数 40 个 E001。",False),
            ("AP-02 占用率越阈频段最大数 50 个 E001。",False),
            ("占用率越阈频段最大数 50 个 E001。",False),
            ("AP-01 共 50 个频段 E001。",False),
        ]:
            with self.subTest(text=text):
                r=check_metrics(text,[d])
                self.assertEqual(r["checked"],1,r)
                self.assertEqual(r["status"],"passed" if ok else "failed",r)
        d["data"]["detail"]["anomaly_scope"]="hour"
        self.assertEqual(check_metrics(COUNT,[d])["status"],"failed")

    def test_whole_network_unique_affected_ap(self):
        # 整网研判（未传 ap_id）的唯一异常对象是 AP-01 时，允许引用该 AP 的整窗越阈频段数。
        base = {"data_status":"ok","query_ref":{"ap_id":None},"detail":{
            "anomaly_scope":"window","ap_filter":None,"affected_aps":["AP-01"],
            "kpi_evidence":[{"metric":"spectrum_power_bands","avg_value":50,
                             "threshold":40,"status":"异常"}]}}
        row = {"evidence_id":"E001","tool_name":"fault_diagnosis","status":"success","data":base}
        text = "AP-01 功率越阈频段最大数 50 个 E001。"
        self.assertEqual(check_metrics(text,[row])["status"],"passed")
        # 句内对象与唯一异常 AP 不一致，仍拒绝。
        self.assertEqual(check_metrics("AP-02 功率越阈频段最大数 50 个 E001。",[row])["status"],"failed")
        # 多个 AP 同时异常时，不能把整网证据归到某一个 AP。
        base["detail"]["affected_aps"] = ["AP-01", "AP-02"]
        self.assertEqual(check_metrics(text,[row])["status"],"failed")
        # 带 ap_filter 却不是定向 query_ref，口径不一致，拒绝。
        base["detail"]["affected_aps"] = ["AP-01"]
        base["detail"]["ap_filter"] = "AP-01"
        self.assertEqual(check_metrics(text,[row])["status"],"failed")


if __name__=="__main__":
    unittest.main()
