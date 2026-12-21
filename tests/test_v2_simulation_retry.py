"""三次工具调用、十五个已核对值、三处额外仿真数字的回归。"""
import unittest
from unittest.mock import patch
from copy import deepcopy
from agent_v2.api import analyze, AnalysisRequest, TOOLS
from agent_v2.registry import ToolRegistry
from agent_v2.llm_planner import create_llm_planner
from agent_v2.simulation_claims import SIM_FORMAT_ERROR

A,B = "2026-01-02 13:16:12","2026-01-02 14:16:12"
D,S = "fault_diagnosis","simulate_plan_candidates"
BASE = dict(query_ref=dict(start_time=A,end_time=B,ap_id="AP-03"), data_status="ok",
            effective_window=dict(start=A,end=B))
DIAG = dict(BASE,detail={"ap_filter":"AP-03","ap_comparison":[
    {"ap_id":f"AP-0{i}","rsrp_avg":-90-i} for i in (1,2,3)]})
SIM = dict(BASE,ranking=[dict(rank=i,name=f"方案{i}",candidate_id=str(i),status="valid",
    before=dict(throughput=35.741,rsrp=-93,sinr=1),
    after=dict(throughput=40.88+i,rsrp=-91,sinr=3)) for i in (1,2)])
GOOD = "AP-01 RSRP -91dBm，AP-02 RSRP -92dBm，AP-03 RSRP -93dBm E001 。复核完成 E002 。\n[仿真对比 E003]"
BAD = GOOD+"\n仿真吞吐量 35.741 Mbps E003 。预计 RSRP -91 dBm E003 。预计 SINR 3 dB E003 。"


def run_case(revised, first=BAD):
    def diag(scenario,win_start,win_end):
        return DIAG
    def sim(scenario,win_start,win_end):
        return SIM
    registry=ToolRegistry.from_mapping({name:sim if name==S else diag for name in TOOLS})
    def planner(p):
        if p["step"]<=3:
            return dict(type="tool_call",tool=(D,D,S)[p["step"]-1],arguments={})
        if p["step"]==4:
            return dict(type="final",answer=first)
        assert not p["available_tools"]
        return revised if isinstance(revised,dict) else dict(type="final",answer=revised)
    return analyze(AnalysisRequest(message="比较 AP-03 仿真效果",window_start=A,window_end=B),registry,planner)


class TestSimulationRetry(unittest.TestCase):
    def test_repair(self):
        r=run_case(GOOD)
        d=r["data"]
        self.assertEqual(r["code"],0)
        self.assertEqual((d["tool_calls"],d["retry_count"]),(3,1))
        self.assertEqual(d["initial_violations"],[SIM_FORMAT_ERROR]*3)
        self.assertEqual(d["answer_validation"]["metrics"]["checked"],15)
        self.assertEqual(len(d["plans"]),2)

    def test_no_second_retry(self):
        r=run_case(BAD)
        self.assertEqual(r["code"],40901)
        self.assertIsNone(r["data"]["answer"])
        self.assertEqual(r["data"]["retry_count"],1)

    def test_drop_sim(self):
        self.assertEqual(run_case(GOOD.replace("[仿真对比 E003]","仿真 E003 。"))["code"],40901)

    def test_drop_real(self):
        self.assertEqual(run_case(GOOD.split("，",1)[1])["code"],40901)

    def test_wrong_ap(self):
        self.assertEqual(run_case(GOOD.replace("AP-01","AP-04"))["code"],40901)

    def test_no_new_call(self):
        r=run_case(dict(type="tool_call",tool=S,arguments={}))
        self.assertEqual((r["code"],r["data"]["tool_calls"]),(40901,3))

    def test_mixed_failure(self):
        r=run_case(GOOD,BAD.replace("-91dBm","-999dBm"))
        self.assertEqual((r["code"],r["data"]["retry_count"]),(40901,0))

    def test_clean(self):
        self.assertEqual(run_case(BAD,GOOD)["data"]["retry_count"],0)

    def test_model_view(self):
        row=dict(evidence_id="E003",tool_name=S,status="success",data=SIM)
        payload=dict(history=[dict(tool=S,result=dict(data=SIM),evidence_id="E003")],
                     evidence=[row],context=dict(answer_correction=dict(kind="simulation_format",
                     verified_metrics=[{"value":"35.741"}])))
        saved=deepcopy(payload)
        with patch("agent_v2.llm_planner.call_llm_chat",return_value='{"type":"final","answer":"ok"}') as call:
            create_llm_planner()(payload)
            text=call.call_args.kwargs["user_message"]
            self.assertNotIn("35.741",text)
            self.assertIn("[仿真对比 E003]",text)
            self.assertEqual(saved,payload)
