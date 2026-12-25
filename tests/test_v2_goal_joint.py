import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from agent_v2.goal_interpretation import interpret,explain
from agent_v2.forecast_compare import GOALS
from agent_v2.current_goals import plan,display,target
from agent_v2.api import AnalysisRequest,analyze
from agent_v2.registry import create_default_registry
from agent_v2.response_view import response_view
from agent_v2.forecast_goal_impact import impact

QUESTION="AP-03 改善RSRP，不得提高发射功率，推荐方案"
SPEC=dict(goal_metric=["RSRP"],direction={"RSRP":"up"},soft_weights={"RSRP":"1"},
    hard_constraints=[dict(metric="发射功率",field="delta",op="<=",value="0",unit="dB")])
HIST=dict(start="2026-01-02 13:16:12",end="2026-01-02 14:16:12")

def model(prompt,payload,**kwargs):
    body=json.loads(payload)
    if "metrics" in body: return json.dumps(SPEC)
    return json.dumps(dict(recommended_id=body["recommended_id"],runner_up_id=body["runner_up_id"],
                           focus=["constraints","weighted_gain"]))

class GoalJoint(unittest.TestCase):
    def go(self,q=QUESTION,call=None):
        req=AnalysisRequest(message=q,window_start=HIST["start"],window_end=HIST["end"])
        reg=create_default_registry()
        planner,state=plan(req,reg,call)
        result=analyze(req,reg,planner)
        display(result,req,state,call)
        self.assertEqual(result["code"],0,result)
        return result
    def test_verified_model(self):
        spec,trace=interpret(QUESTION,GOALS,"AP-03",model)
        self.assertEqual(spec,SPEC)
        self.assertEqual(trace["selection"],"llm_verified")
    def test_wrong_model(self):
        _,trace=interpret(QUESTION,GOALS,"AP-03",lambda *a,**k:json.dumps({**SPEC,"hard_constraints":[]}))
        self.assertIn("disagreement",trace)
        self.assertEqual(trace["selection"],"rules")
    def test_equivalent_format(self):
        q="AP-03 比较方案，RSRP权重70%，吞吐量权重30%"
        model_spec=dict(goal_metric=["rsrp","throughputMbps"],direction={"rsrp":"maximize","throughputMbps":"increase"},
                        hard_constraints=[],soft_weights={"rsrp":"0.7","throughputMbps":"0.3"})
        spec,trace=interpret(q,GOALS,"AP-03",lambda *a,**k:json.dumps(model_spec))
        self.assertEqual(trace["selection"],"llm_verified")
        self.assertEqual(spec["soft_weights"],{"RSRP":"70","吞吐量":"30"})
        model_spec["soft_weights"]={"rsrp":"70%","throughputMbps":"30%"}
        self.assertEqual(interpret(q,GOALS,"AP-03",lambda *a,**k:json.dumps(model_spec))[1]["selection"],"llm_verified")
    def test_incompatible_semantics(self):
        for wrong in [
            {**SPEC,"direction":{"RSRP":"down"}},
            {**SPEC,"hard_constraints":[{**SPEC["hard_constraints"][0],"field":"after"}]},
            {**SPEC,"hard_constraints":[{**SPEC["hard_constraints"][0],"unit":"dBm"}]},
            {**SPEC,"hard_constraints":[{**SPEC["hard_constraints"][0],"op":"=="}]},
            {**SPEC,"hard_constraints":[{**SPEC["hard_constraints"][0],"value":"3"}]},
        ]:
            with self.subTest(wrong=wrong):
                spec,trace=interpret(QUESTION,GOALS,"AP-03",lambda *a,**k:json.dumps(wrong))
                self.assertEqual(spec,SPEC)
                self.assertEqual(trace["selection"],"rules")
                self.assertEqual(trace["attempts"],2)
    def test_wrong_weights(self):
        q="AP-03 比较方案，RSRP权重70%，吞吐量权重30%"
        model_spec=dict(goal_metric=["RSRP","吞吐量"],direction={"RSRP":"up","吞吐量":"up"},
                        hard_constraints=[],soft_weights={"RSRP":70,"吞吐量":40})
        _,trace=interpret(q,GOALS,"AP-03",lambda *a,**k:json.dumps(model_spec))
        self.assertEqual(trace["selection"],"rules")
        self.assertIn("soft_weights",trace["disagreement"])
    def test_repair_once(self):
        calls=[]
        def repair(prompt,payload,**kwargs):
            body=json.loads(payload)
            calls.append(body)
            if len(calls)==1:
                return json.dumps({**SPEC,"hard_constraints":[]})
            self.assertEqual(body["previous_issue"],"语义不一致字段: hard_constraints")
            self.assertNotIn("hard_constraints",body)  # 不能透传规则答案给模型
            return json.dumps(SPEC)
        _,trace=interpret(QUESTION,GOALS,"AP-03",repair)
        self.assertEqual(trace["selection"],"llm_verified")
        self.assertEqual(trace["attempts"],2)
    def test_transport_fallback(self):
        calls=[]
        def unavailable(*a,**k):
            calls.append(1)
            raise TimeoutError("no model")
        spec,trace=interpret(QUESTION,GOALS,"AP-03",unavailable)
        self.assertEqual(spec,SPEC)
        self.assertEqual(trace["selection"],"rules")
        self.assertEqual(len(calls),1)
    def test_unsupported(self):
        spec,trace=interpret(QUESTION+"，最低成本",GOALS,"AP-03",model)
        self.assertFalse(spec)
        self.assertEqual(trace["selection"],"unverified")
    def test_aliases(self):
        spec,_=interpret("AP-03改善RSRP，发射功率保持不变，推荐方案",GOALS,"AP-03")
        self.assertEqual(spec["hard_constraints"][0]["op"],"==")
    def test_route(self):
        self.assertEqual(target("对AP-03改善RSRP、不得提高发射功率，推荐方案"),"AP-03")
        self.assertIsNone(target("AP-03 查询RSRP低于阈值的比例"))
        self.assertIsNone(target("AP-01和AP-03改善RSRP，不得提高发射功率，推荐方案"))
    def test_actual_current(self):
        d=self.go(call=model)["data"]
        c=d["answer_validation"]["plan_comparison"]
        self.assertEqual(c["decision"],"recommend")
        self.assertEqual(c["recommended_id"],"tilt")
        self.assertEqual(c["goal_interpretation"]["selection"],"llm_verified")
        self.assertEqual(c["explanation"]["selection"],"llm_verified")
        self.assertTrue(c["candidates"])
        self.assertTrue(all(r.get("user_impact") for r in c["candidates"] if r["id"]!="__observe__"))
        self.assertEqual([p["plan_id"] for p in d["presentation"]["recommendations"]],["tilt"])
        self.assertTrue(all(x["ok"] for x in d["answer_validation"]["metrics"]["checks"]))
        self.assertIn("下调天线下倾角",d["presentation"]["verdict"]["summary"])
        self.assertEqual(d["plans"][0]["id"],"tilt")
        self.assertTrue(d["presentation"]["facts"])
    def test_infeasible(self):
        d=self.go("AP-03 改善RSRP，吞吐量至少提升1000Mbps，推荐方案")["data"]
        self.assertEqual(d["answer_validation"]["plan_comparison"]["decision"],"infeasible")
        self.assertFalse(d["presentation"]["recommendations"])
    def test_public(self):
        d=response_view(self.go())["data"]
        self.assertNotIn("plan_comparison",d["answer_validation"])
        self.assertTrue(d["presentation"]["recommendations"])
        self.assertIn("用户影响",d["answer"])
    def test_explanation_bad(self):
        info=dict(recommended_id="a",ranking=["a","b"],candidates=[dict(id="a",name="方案A"),dict(id="b",name="方案B")])
        text,trace=explain(info,lambda *a,**k:'{"recommended_id":"b","runner_up_id":"a","focus":["runner_up"]}')
        self.assertIn("disagreement",trace)
        self.assertIn("次选「方案B」",text)
    def test_forecast_impact(self):
        import main,plan_model
        ap="AP-03"
        rows=main.filter_rows("校园",HIST["start"],HIST["end"],ap_id=ap)
        raw=plan_model.build_plans(ap,"覆盖故障",rows,dict(scenario="校园",**HIST),{"tilt":8,"power":33})[0]
        data=dict(scenario="校园",history_window=HIST)
        out=impact(main,raw,data)
        self.assertTrue(out["per_ue"])
        raw["simulation"]["metrics"][0]["after"]+=1
        with self.assertRaises(ValueError): impact(main,raw,data)
