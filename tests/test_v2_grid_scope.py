from unittest import TestCase
from unittest.mock import patch
from agent_v2.metric_validator import check_metrics
from agent_v2.llm_planner import create_llm_planner


class TestGridScope(TestCase):
    def check(self, text, ok, count=1, **changes):
        d = dict(metric="rsrp",unit="dBm",value_stats=dict(grid_count=504),
                 summary=dict(weak_grid_count=0,sampled_grid_count=504))
        d.update(changes)
        row = dict(evidence_id="E001",tool_name="get_heatmap",status="success",data=d)
        r = check_metrics(text+" E001。",[row])
        self.assertEqual(r["checked"],count,r)
        self.assertEqual(not r["violations"],ok,r)
        return r

    def test_mixed(self):
        r = self.check("共有504个网格，其中0个网格为弱覆盖",True,2)
        self.assertEqual({c["sources"][0] for c in r["checks"]},
                         {"E001.value_stats.grid_count","E001.summary.weak_grid_count"})

    def test_wording(self):
        for s in ("弱覆盖网格为0个","弱覆盖网格数：0","弱覆盖共0个网格","0个弱覆盖网格"):
            self.check(s,True)

    def test_wrong_subset(self):
        self.check("弱覆盖网格为504个",False)

    def test_wrong_total(self):
        self.check("共0个网格",False)

    def test_no_source(self):
        self.check("弱覆盖网格为0个",False,summary=None)

    def test_inconsistent(self):
        self.check("弱覆盖网格为0个",False,summary=dict(weak_grid_count=0,sampled_grid_count=500))

    def test_metric(self):
        self.check("弱覆盖网格为0个",False,metric="sinr")

    def test_nonzero(self):
        self.check("弱覆盖网格为12个",True,summary=dict(weak_grid_count=12,sampled_grid_count=504))

    def test_unit(self):
        self.check("弱覆盖网格为0条",False)

    def test_planner(self):
        for question, expected in [("分析 AP-03 的方案",True),("比较 AP-01 与 AP-03",False),
                                   ("分析 AP-03 和邻区",False),("分析 AP-01 的方案",False)]:
            payload=dict(user_request=question, context={}, evidence=[dict(
                evidence_id="E003",tool_name="simulate_plan_candidates",status="success",data=dict(query_ref={"ap_id":"AP-03"}, data_status="ok", ranking=[dict(rank=1,status="valid")]))])
            with patch("agent_v2.llm_planner.call_llm_chat",return_value='{"type":"final","answer":"完成"}') as call:
                create_llm_planner()(payload)
            text=call.call_args.kwargs["user_message"]
            self.assertEqual("plan_answer_scope" in text,expected)
            if expected:
                self.assertIn("[仿真对比 E003]",text)
            self.assertEqual(payload["context"],{})
