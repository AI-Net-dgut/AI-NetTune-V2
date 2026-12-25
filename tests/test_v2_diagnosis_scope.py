"""固定 C01/C02 数据和真实原错误的离线回归。"""
import json
import unittest
from unittest.mock import patch
from agent_v2.api import AnalysisRequest, analyze
from agent_v2.registry import create_default_registry
from agent_v2.diagnosis_scope import scope_problems, RSRP_SCOPE, SAMPLE_SCOPE

REQUEST = "分析 AP-01 当前性能问题的原因，区分弱覆盖和拥塞，并说明依据与限制。"
WINDOWS = {"C01": ("2026-01-03 09:00:00", "2026-01-03 10:00:00"),
           "C02": ("2026-01-03 07:00:00", "2026-01-03 08:00:00")}


class DiagnosisScope(unittest.TestCase):
    def test_source(self):
        import main
        for name,(start,end) in WINDOWS.items():
            with patch.object(main, "ENABLE_LLM", False):
                data=main.tool_fault_diagnosis("校园",start,end,ap_id="AP-01")
            self.assertEqual(data["data_status"],"ok")
            self.assertEqual(data["sample_count"],183 if name=="C01" else 74)
            self.assertNotIn("无线环境良好",json.dumps(data["detail"]["candidates"],ensure_ascii=False))
            if name=="C01":
                self.assertEqual(data["detail"]["anomaly_type"],"网络拥塞")
                self.assertIn("仅说明该项未越阈",json.dumps(data["detail"]["candidates"],ensure_ascii=False))
            else:
                row=next(x for x in data["detail"]["alarm_history"]
                         if x["time"]=="2026-01-03 08" and x["ap_id"]=="AP-01")
                self.assertIn("08 时分组",row["cause"])
                self.assertIn("仅 2 条采样",row["cause"])
                self.assertNotIn("本窗口仅",row["cause"])

    def execute(self,name,mode="correct"):
        start,end=WINDOWS[name]
        req=AnalysisRequest(message=REQUEST,window_start=start,window_end=end,include_debug=True)
        observed=[]
        def planner(p):
            rows=p["evidence"]
            if not rows:
                return dict(type="tool_call",tool="fault_diagnosis",arguments=dict(ap_id="AP-01"))
            if len(rows)<3:
                return dict(type="tool_call",tool="run_registered_test",arguments=dict(
                            test_id="congestion" if len(rows)==1 else "weak_coverage",ap_id="AP-01"))
            lines=[f'{h["hypothesis_id"]} AP-01 {h["test_name"]} 状态为 {h["status"]} {h["evidence_id"]} 。'
                   for item in rows[1:] for h in [item["data"]["hypothesis"]]]
            correction=p["context"].get("answer_correction")
            header=("AP-01 RSRP 均值 -90.7 dBm 未达到弱覆盖判据 E001 。" if name=="C01"
                    else "AP-01 本窗口共有 74 条采样 E001 。")
            wrong=("AP-01 RSRP 均值 -90.7 dBm 正常，无线环境良好 E001 。" if name=="C01"
                   else "AP-01 本窗口仅 2 条采样（少于 5 条） E001 。")
            if not correction or mode=="repeat":
                header=wrong
            if correction:
                observed.append(correction)
                if mode=="omit":
                    lines=lines[:-1]
                self.assertEqual(p["available_tools"],[])
            return dict(type="final",answer="\n".join([header,*lines]))
        resp=analyze(req,create_default_registry(),planner)
        return (json.loads(resp.body) if hasattr(resp,"body") else resp), observed

    def test_repair(self):
        for name,error in (("C01",RSRP_SCOPE),("C02",SAMPLE_SCOPE)):
            with self.subTest(name=name):
                resp, trace=self.execute(name)
                self.assertEqual(resp["code"],0,resp)
                self.assertEqual(resp["data"]["retry_count"],1)
                self.assertIn(error,resp["data"]["initial_violations"])
                self.assertEqual(trace[0]["kind"],"diagnosis_scope")
                self.assertEqual(len(trace),1)
                self.assertEqual(len(resp["data"]["hypotheses"]),2)

    def test_no_bypass(self):
        for mode in ("repeat","omit"):
            resp, trace=self.execute("C02",mode)
            self.assertEqual(resp["code"],40901,resp)
            self.assertIsNone(resp["data"]["answer"])

    def test_boundaries(self):
        row={"status":"success","evidence_id":"E001","tool_name":"fault_diagnosis","data":{
            "data_status":"ok","query_ref":{"ap_id":"AP-01"},"sample_count":74,
            "detail":{"kpi_evidence":[{"metric":"sinr","status":"异常"}]}}}
        for good in (
            "AP-01 本窗口共有 74 条采样 E001。",
            "AP-01 08 时分组仅 2 条采样 E001。",
            "不能因为 AP-01 RSRP 均值 -90.7 dBm 正常，无线环境良好 E001。",
            "AP-02 本窗口仅 2 条采样 E001。",
        ):
            self.assertEqual(scope_problems(good,[row]),[],good)
        self.assertEqual(scope_problems("AP-01 本窗口仅 2 条采样 E001。",[row]),[SAMPLE_SCOPE])
        self.assertEqual(scope_problems("AP-01 RSRP 均值 -90.7 dBm 正常，无线环境良好 E001。",[row]),[RSRP_SCOPE])


if __name__=="__main__":
    unittest.main()
