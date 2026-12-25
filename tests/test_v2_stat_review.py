import unittest
from types import SimpleNamespace
from unittest.mock import patch
from agent_v2.stat_review import plan,scope,display,independently,LABELS,checked,render
from agent_v2.api import AnalysisRequest,analyze,TOOLS
from agent_v2.registry import ToolRegistry
from agent_v2.response_view import response_view
from agent_v2.statistics import compute_metric_stats

Q="AP-01 吞吐量典型水平，请选择统计方法"
ROWS=[dict(throughput=x) for x in (1,2,3,100,None)]

def query(scenario:str,win_start:str,win_end:str,ap_id:str|None=None,user_id:str|None=None):
    return dict(reply="吞吐量均值26.5Mbps",query_ref=dict(scenario=scenario,start_time=win_start,
        end_time=win_end,ap_id=ap_id,user_id=user_id),data_status="ok",sample_count=5,
        effective_window=dict(start=win_start,end=win_end),metrics=dict(throughput=dict(mean=26.5)))

class ReviewTests(unittest.TestCase):
    def ask(self,question=Q,method="median",reason="consistent",rows=None,callback=None):
        req=AnalysisRequest(message=question,window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00",include_debug=True)
        reg=ToolRegistry.from_mapping(dict.fromkeys(TOOLS,query))
        self.stages=[]
        def fake(stage,body):
            self.stages.append(stage)
            if callback:
                return callback(stage,body)
            return dict(method=method) if stage=="choose" else dict(reason=reason)
        with patch.dict("sys.modules",main=SimpleNamespace(filter_rows=lambda *a,**kw:next(seq))):
            seq=iter(rows or [ROWS,ROWS])
            local,planner,state=plan(req,reg,fake)
            r=analyze(req,local,planner)
            display(r,state)
        self.assertIsInstance(r,dict)
        self.assertEqual(r["code"],0,r)
        return r["data"]

    def test_median(self):
        d=self.ask()
        self.assertEqual(self.stages,["choose","review"])
        self.assertEqual(d["tool_calls"],1)
        self.assertEqual(d["stat_review"]["observations"][0]["value"],2.5)
        self.assertEqual(d["stat_review"]["observations"][0]["missing_count"],1)
        self.assertEqual(d["presentation"]["facts"][0]["stat"],"median")

    def test_suspicious(self):
        d=self.ask(reason="spread")
        self.assertEqual(len(d["evidence"]),2)
        self.assertEqual(d["stat_review"]["review"],"confirmed")
        self.assertEqual(d["answer_validation"]["metrics"]["checked"],2)
        self.assertEqual(self.stages,["choose","review"])

    def test_forced(self):
        d=self.ask("AP-01 吞吐量 P95 并复核")
        self.assertEqual(self.stages,["review"])
        self.assertEqual(d["stat_review"]["observations"][1]["value"],85.45)

    def test_changed(self):
        d=self.ask(reason="precision",rows=[ROWS,[dict(throughput=4)]])
        self.assertEqual(d["stat_review"]["review"],"uncertain")
        self.assertFalse(d["presentation"]["facts"])
        self.assertIn("仍有疑问",d["answer"])

    def test_bad_method(self):
        d=self.ask(method="eval",reason="??")
        self.assertEqual(d["stat_review"]["selection"],"fallback")
        self.assertEqual(d["tool_calls"],2)

    def test_no_injected_number(self):
        d=self.ask(callback=lambda stage,b: dict(method="mean",value=123456))
        self.assertNotIn("123456",d["answer"])
        self.assertEqual(d["stat_review"]["selection"],"fallback")

    def test_no_samples(self):
        d=self.ask(rows=[[]])
        self.assertEqual(d["presentation"]["verdict"]["status"],"insufficient_data")
        self.assertEqual(self.stages,["choose"])

    def test_public(self):
        d=self.ask()
        public=response_view(dict(code=0,message="完成",data=d))["data"]
        self.assertNotIn("stat_review",public)
        self.assertIn("极端值",public["answer"])
        self.assertTrue(public["presentation"]["limitations"])

    def test_scope(self):
        for q in ["预测 AP-01 的时延 P95","对比 AP-01 吞吐量中位数","当前 RSRP 均值","AP-01 和 AP-02 时延 P95",
                  "吞吐量和时延 P95","吞吐量 P99","热力图 RSRP 中位数","AP-01 SINR 故障原因及统计方法"]:
            self.assertIsNone(scope(q),q)

    def test_methods(self):
        for m in LABELS:
            self.assertEqual(independently(ROWS,"throughput",m),compute_metric_stats(ROWS,"throughput")[m])
            self.assertEqual(independently(ROWS[:1],"throughput",m),1)

    def test_false_claim(self):
        o=self.ask()["stat_review"]["observations"][0]
        rows=[dict(evidence_id="E001",tool_name="query_kpi",status="success",object="AP-01",arguments=dict(ap_id="AP-01"),data=dict(stat_observation=o))]
        for s in ("AP-02","9.8","E002"):
            self.assertEqual(checked(render(rows).replace({"AP-02":"AP-01","9.8":"2.5","E002":"E001"}[s],s),rows)["status"],"failed")
