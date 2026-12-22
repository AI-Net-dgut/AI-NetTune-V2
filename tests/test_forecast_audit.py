"""三方联调前的反例与正例。全程离线。"""
import unittest
from tests import test_forecast_compare as fixtures
from tests import test_forecast_stability as replay
from agent_v2.forecast_compare import compare
from agent_v2.forecast_api import ForecastChat,analyze_forecast
from scripts.check_v2_forecast_stability import judge
from types import SimpleNamespace
from unittest.mock import Mock
from tests.test_forecast_bridge import summary, present


class TestForecastAudit(unittest.TestCase):
    def setUp(self):
        t=fixtures.TestCompare()
        t.setUp()
        self.d,self.raw,self.cards=t.d,t.raw,t.cards

    def run_case(self,message):
        d=self.d
        p=dict(id="f",scenario="校园",status="ready",baseTime=d["forecast_window"]["start"],
               history=d["history_window"],forecast=d["forecast_window"],
               alerts=[dict(d["risk"]["alerts"][0],id="a")])
        backend=SimpleNamespace(_FORECAST_CACHE={"f":p},ForecastPlanRequest=dict,
                                forecast_plans=Mock(return_value={"code":0,"data":{"plans":self.raw}}))
        def render(r,**kwargs):
            bundle=present(r,**kwargs)
            bundle["plans"]=self.cards
            bundle["presentation"]["recommendations"]=[{"detail":"未核实"}]
            return bundle
        return analyze_forecast(ForecastChat(message=message,forecast_id="f"),
                                backend,summary,None,render)["data"]

    def test_energy(self):
        for q in ["哪个方案能耗最低","选对邻区干扰最小的方案","我不想增加发射功率，推荐方案",
                  "优先保障可靠性，推荐哪个方案","以维护便利性为主，推荐方案"]:
            with self.subTest(q=q):
                text,info=compare(q,self.d,self.raw,self.cards)
                self.assertIsNone(info["recommended_id"])
                self.assertFalse(info["ranking"])
                self.assertNotIn("建议优先复核",text)

    def test_explicit_goal(self):
        self.assertIn("建议优先复核「方案1」",self.run_case("优先提升吞吐量，推荐方案")["answer"])

    def test_valid_cards_without_question(self):
        result=self.run_case("预测风险")
        self.assertEqual(result["plans"],self.cards)
        self.assertEqual(len(result["presentation"]["recommendations"]),2)
        self.assertNotIn("建议优先复核",result["answer"])

    def test_declined(self):
        result=self.run_case("只说风险，不要推荐方案")
        self.assertFalse(result["plans"])
        self.assertFalse(result["presentation"]["recommendations"])
        self.assertNotIn("候选方案",result["answer"])

    def test_wrong_delta_without_question(self):
        self.cards[0]["effects"][0]["delta"]=999
        result=self.run_case("未来风险如何")
        self.assertEqual(result["plans"],[])
        self.assertFalse(result["presentation"]["recommendations"])
        self.assertIn("未能核实",result["answer"])

    def test_stale_without_question(self):
        self.raw[0]["basis"]["forecastId"]="stale"
        self.assertFalse(self.run_case("历史风险")["plans"])

    def test_fake_probability(self):
        r=replay.sample("ap02")
        r["response"]["data"]["answer"]="AP-02 发生故障概率是99.99%。"
        self.assertTrue(judge(r))

    def test_fake_execution(self):
        r=replay.sample("ap02")
        r["response"]["data"]["answer"]="AP-02，已经修改配置。"
        self.assertTrue(judge(r))

    def test_negative(self):
        r=replay.sample("ap02")
        r["response"]["data"]["answer"]="AP-02 风险等级不代表发生概率，未修改配置。"
        self.assertFalse(judge(r))
