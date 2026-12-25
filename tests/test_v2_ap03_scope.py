"""AP-03 三份报告的等价回归：实际工具与数据，模型草稿由测试桩构造。"""
import copy
import json
import unittest
from agent_v2.api import AnalysisRequest, analyze
from agent_v2.hypothesis import run_registered_test
from agent_v2.metric_validator import check_metrics
from agent_v2.registry import create_default_registry

START, END = "2026-01-02 13:16:12", "2026-01-02 14:16:12"
QUESTION = "分析 AP-03 当前性能问题的原因，给出处理方案并比较仿真预计效果"
WHOLE = ("AP-03 RSRP 均值 -94.7 dBm E001。AP-03 SINR 均值 0.0 dB E001。"
         "AP-03 PRB 均值 33.4 % E001。")
HOUR = ("AP-03 RSRP 均值 -99.1 dBm E001。AP-03 SINR 均值 -6.4 dB E001。"
        "AP-03 PRB 均值 27.0 % E001。")
PRECISE = ("AP-03 SINR 均值 0.035 dB E002。AP-03 RSRP 均值 -94.732 dBm E002。"
           "AP-03 PRB 均值 33.39 % E002。")
ROUNDED = "AP-03 SINR 均值 0.0 dB E002。AP-03 RSRP 均值 -94.7 dBm E002。"
HOUR_ERRORS = ["RSRP -99.1dBm：证据值为 -94.7dBm", "SINR -6.4dB：证据值为 0.0dB",
               "PRB 27.0%：证据值为 33.4%"]


class AP03Scope(unittest.TestCase):
    def replay(self, extra, revised="", omit=None, question=QUESTION):
        req = AnalysisRequest(message=question, scenario="校园", window_start=START,
                              window_end=END, include_debug=True)
        trace = []
        def planner(p):
            rows = p["evidence"]
            if not rows:
                return dict(type="tool_call", tool="fault_diagnosis", arguments=dict(ap_id="AP-03"))
            if len(rows) == 1:
                return dict(type="tool_call", tool="run_registered_test",
                            arguments=dict(ap_id="AP-03", test_id="interference"))
            if len(rows) == 2:
                return dict(type="tool_call", tool="simulate_plan_candidates",
                            arguments=dict(ap_id="AP-03", candidates=[
                                dict(id="A", name="调整配置", parameters={"tilt":5, "tx_power":36}),
                                dict(id="B", name="调整倾角", parameters={"tilt":5})]))
            d = rows[0]["data"]
            self.assertEqual(d["sample_count"], 92)
            h = rows[1]["data"]["hypothesis"]
            self.assertEqual(h["status"], "supported")
            self.assertEqual(h["metrics"]["sinr_avg"], 0.035)
            self.assertEqual(h["metrics"]["rsrp_avg"], -94.732)
            bucket = next(b for b in d["detail"]["hourly_trend"] if b["hour"] == "2026-01-02 14")
            self.assertEqual([bucket[k] for k in ("rsrp_avg", "sinr_avg", "prb_avg")],[-99.1,-6.4,27.0])
            state = f'{h["hypothesis_id"]} AP-03 干扰主导检验 {h["status"]} E002。'
            comp = "[仿真对比 E003]"
            whole = WHOLE
            additional = extra
            correction = p["context"].get("answer_correction")
            if correction:
                trace.append(correction)
                self.assertEqual(p["available_tools"], [])
                additional = revised
                if omit == "hypothesis":
                    state = "E002"
                elif omit == "simulation":
                    comp = "E003"
                elif omit == "whole":
                    whole = "AP-03 RSRP 均值 -94.7 dBm E001。"
            return dict(type="final", answer="\n".join([whole, additional, state, comp]))
        result = analyze(req, create_default_registry(), planner)
        return (json.loads(result.body) if hasattr(result,"body") else result), trace

    def assert_success(self, result, retry):
        self.assertEqual(result["code"], 0, result)
        d = result["data"]
        self.assertEqual(d["retry_count"], retry)
        self.assertEqual(d["tool_calls"], 3)
        self.assertTrue(d["answer_validation"]["ok"])
        self.assertEqual(d["presentation"]["verdict"]["target"],"AP-03")
        self.assertGreaterEqual(len(d["plans"]),2)
        checks = d["answer_validation"]["metrics"]["checks"]
        self.assertTrue(all(m["ok"] and m["sources"] for m in checks))
        self.assertEqual(sum(m["period"].startswith("simulation_") for m in checks),12)

    def test_report_01_and_11_rounding(self):
        for text in (ROUNDED+PRECISE, PRECISE+"AP-03 SINR 0.0 dB E002。"):
            with self.subTest(text=text):
                result, trace = self.replay(text)
                self.assert_success(result,0)
                self.assertFalse(trace)

    def test_report_03_hour_scope_retry(self):
        result, trace = self.replay(HOUR)
        self.assert_success(result,1)
        self.assertEqual(result["data"]["initial_violations"],HOUR_ERRORS)
        self.assertEqual(trace[0]["kind"],"diagnosis_hour_scope")
        self.assertEqual(trace[0]["hour_group"],"2026-01-02 14")
        self.assertNotIn("-99.1",result["data"]["answer"])

    def test_unknown_value_and_hourly_question_not_rewritten(self):
        for wrong,q in [(HOUR.replace("-99.1","-99.2"),QUESTION),
                        (HOUR.replace("AP-03","AP-02"),QUESTION),
                        (HOUR,QUESTION+"并逐小时给出指标")]:
            with self.subTest(wrong=wrong,q=q):
                result,trace = self.replay(wrong,question=q)
                self.assertEqual(result["code"],40901,result)
                self.assertFalse(trace)

    def test_retry_cannot_drop_required_evidence_or_keep_bad_hour(self):
        for omit,revised in [("hypothesis",""),("simulation",""),("whole",""),(None,HOUR)]:
            with self.subTest(omit=omit,revised=revised):
                result,trace = self.replay(HOUR,revised,omit)
                self.assertEqual(result["code"],40901,result)
                self.assertEqual(len(trace),1)
                self.assertIsNone(result["data"]["answer"])

    def test_rounding_only_for_same_unambiguous_verified_registered_mean(self):
        d = run_registered_test("校园",START,END,test_id="interference",ap_id="AP-03")
        e = dict(evidence_id="E002",tool_name="run_registered_test",status="success",data=d)
        cases = [
            ("AP-03 SINR 均值 0.0 dB E002。", True),
            ("AP-03 RSRP 均值 -94.73 dBm E002。", True),
            ("AP-03 SINR 0.1 dB E002。",False),
            ("AP-03 SINR 0.00 dB E002。",False),
            ("AP-03 RSRP -94.8 dBm E002。",False),
            ("AP-02 SINR 0.0 dB E002。",False),
            ("SINR 0.0 dB E002。",False),
            ("AP-03 历史 SINR 0.0 dB E002。",False),
            ("AP-03 SINR 最大值 0.0 dB E002。",False),
            ("AP-03 SINR 0.0 dBm E002。",False),
            ("AP-03 RSRP -95 dBm E002。",False),
        ]
        for sentence,ok in cases:
            with self.subTest(sentence=sentence):
                actual=check_metrics(sentence,[e])
                self.assertEqual(actual["status"],"passed" if ok else "failed",actual)
        for part,key,value in [("hypothesis","verifiable",False),("hypothesis","object","AP-02"),
                               ("query_ref","user_id","UE-01"),("hypothesis","window",{}),
                               ("effective_window","start","2026-01-02 13:30:00")]:
            bad=copy.deepcopy(e)
            bad["data"][part][key]=value
            with self.subTest(part=part,key=key):
                self.assertEqual(check_metrics("AP-03 SINR 0.0 dB E002。",[bad])["status"],"failed")

if __name__=="__main__":
    unittest.main()
