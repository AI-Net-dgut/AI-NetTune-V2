"""展示层接入、定向多 AP、仿真和支持范围的正反例。"""
import unittest
from agent_v2.api import analyze, AnalysisRequest, TOOLS
from agent_v2.registry import ToolRegistry
from agent_v2.metric_validator import check_metrics
from agent_v2.simulation_claims import expand_comparisons
from agent_v2.window_validator import validate_window

A, B = "2026-01-02 13:16:12", "2026-01-02 14:16:12"
START, END = "2026-01-01 00:00:00","2026-01-07 23:59:00"
REF = {"start_time":A,"end_time":B,"scenario":"校园","ap_id":"AP-03"}
BASE = {"query_ref":REF,"data_status":"ok","data_range":{"start":START,"end":END},
        "effective_window":{"start":A,"end":B}}
DIAG = {**BASE, "detail":{"ap_filter":"AP-03","kpi_evidence":[{"metric":"sinr","avg_value":0.04}],
        "ap_comparison":[{"ap_id":"AP-01","rsrp_avg":-92.1},{"ap_id":"AP-02","rsrp_avg":-90.1},
                         {"ap_id":"AP-03","rsrp_avg":-94.7,"sinr_avg":0.0}]}}
RANK = {"candidate_id":"A","rank":1,"status":"valid","name":"候选A","before":{"throughput":35.741},
        "after":{"throughput":40.888}}
SIM = {**BASE, "ranking":[RANK,dict(RANK,rank=2,name="候选B",candidate_id="B",after={"throughput":39})]}
D, S = "fault_diagnosis","simulate_plan_candidates"
GOOD = "AP-01 RSRP -92.1dBm，AP-02 RSRP -90.1dBm，AP-03 RSRP -94.7dBm E001 。"
WRONG = "数据范围 2026-01-01 至 2026-01-30 E001 。"
PAIR = "AP-03 仿真排名第1，吞吐量 35.741 Mbps → 40.888 Mbps E002 。"


def row(name, eid, data):
    return {"tool_name":name,"evidence_id":eid,"status":"success","data":data}

ROWS=[row(D,"E001",DIAG),row(S,"E002",SIM)]


def request(answer, question="分析 AP-03 并比较仿真效果", diag=DIAG):
    def diagnosis(scenario,win_start,win_end):
        return diag
    def sim(scenario,win_start,win_end):
        return SIM
    reg=ToolRegistry.from_mapping({name:sim if name==S else diagnosis for name in TOOLS})
    q=iter([dict(type="tool_call",tool=name,arguments={}) for name in (D,S)]
           +[dict(type="final",answer=answer)])
    return analyze(AnalysisRequest(message=question,window_start=A,window_end=B),reg,lambda p:next(q))


class TestBridge(unittest.TestCase):
    def test_integration(self):
        d=request(GOOD+"[仿真对比 E002]")["data"]
        self.assertEqual(d["status"],"success")
        self.assertEqual(len(d["plans"]),2)
        self.assertIn("facts",d["presentation"])
        self.assertIn("charts",d)
        self.assertEqual(d["answer_validation"]["metrics"]["checked"],7)
        self.assertNotIn("[仿真对比",d["answer"])
        for e in d["evidence"]:
            self.assertTrue({"title","summary","targets","data_status","window","versions","cited"}<=set(e))

    def test_not_cited(self):
        d=request(GOOD)["data"]
        self.assertEqual(d["plans"],[])
        self.assertFalse(d["evidence"][1]["cited"])
        self.assertTrue(d["evidence"][1]["title"])

    def test_no_wrong_target(self):
        self.assertEqual(request(GOOD.replace("AP-01","AP-04"))["code"],40901)

    def test_swap(self):
        r=request(GOOD.replace("-92.1","-94.7"))
        self.assertEqual(r["code"],40901)
        self.assertIsNone(r["data"]["answer"])
        self.assertNotIn("presentation",r["data"])

    def test_no_primary_leak(self):
        self.assertEqual(request("AP-01 SINR 0.04dB E001 。")["code"],40901)

    def test_sim(self):
        self.assertEqual(check_metrics(PAIR,ROWS)["checked"],2)
        self.assertEqual(check_metrics(PAIR,ROWS)["status"],"passed")

    def test_sim_wrong_unit(self):
        self.assertEqual(request(PAIR.replace("Mbps","dBm"))["code"],40901)

    def test_sim_rank(self):
        self.assertEqual(request(PAIR.replace("第1","第2"))["code"],40901)

    def test_sim_reversed(self):
        self.assertEqual(request(PAIR.replace("35.741","40.888"))["code"],40901)

    def test_sim_scope(self):
        self.assertEqual(request(PAIR.replace("AP-03","AP-01"))["code"],40901)

    def test_sim_bad_cite(self):
        self.assertEqual(request(PAIR.replace("E002","E001"))["code"],40901)

    def test_sim_unknown(self):
        self.assertEqual(request(GOOD+"[仿真对比 E003]")["code"],40901)

    def test_sim_rejected(self):
        rows=[row(S,"E002",dict(SIM,ranking=[dict(RANK,status="rejected")]))]
        self.assertEqual(check_metrics(PAIR,rows)["status"],"failed")

    def test_sim_as_observation(self):
        self.assertEqual(request("AP-03 吞吐量 40.888 Mbps E002 。")["code"],40901)

    def test_range_cleaned(self):
        d=request(GOOD+WRONG+PAIR)["data"]
        self.assertEqual(d["retry_count"],1)
        self.assertEqual(d["answer_validation"]["revision_kind"],"range_cleanup")
        self.assertNotIn("01-30",d["answer"])

    def test_user_asked_range(self):
        self.assertEqual(request(GOOD+WRONG,"查询数据范围")["code"],40901)

    def test_not_masking(self):
        self.assertEqual(request(GOOD.replace("-92.1","-99")+WRONG)["code"],40901)

    def test_proper_bounds(self):
        d=request(GOOD+WRONG.replace("01-30","01-07"))["data"]
        self.assertEqual(d["retry_count"],0)
        self.assertEqual(len(d["answer_validation"]["window"]["verified_data_ranges"]),1)

    def test_time_bounds(self):
        bad=f"数据范围 {START} 至 2026-01-30 23:59:00 E001 。"
        self.assertEqual(request(GOOD+bad)["data"]["retry_count"],1)

    def test_clipping(self):
        r=request(GOOD+WRONG,diag=dict(DIAG,effective_window={"start":A,"end":A}))
        self.assertEqual(r["code"],40901)

    def test_missing(self):
        r=request("没有数据。",diag=dict(DIAG,data_status="no_data"))
        # 仿真仍有数值，不能将混合结果当作全部无数据。
        self.assertEqual(r["code"],40901)
