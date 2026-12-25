import unittest
from tests import test_forecast_compare as fixtures
from tests import test_forecast_audit as audit
from agent_v2.forecast_compare import attach


class Constraints(unittest.TestCase):
    def setUp(self):
        self.t=fixtures.TestCompare()
        self.t.setUp()

    def test_hard_first(self):
        self.assertEqual(self.t.result("按RSRP推荐方案")["recommended_id"],"2")
        r=self.t.result("AP-03 改善 RSRP，吞吐量至少提升 3 Mbps、不得提高发射功率，推荐方案")
        self.assertEqual(r["ranking"],["1"])
        self.assertEqual(r["recommended_id"],"1")
        self.assertEqual(len(r["candidates"]),3)
        self.assertFalse(r["candidates"][1]["checks"][0]["ok"])

    def test_no_feasible(self):
        r=self.t.result("推荐方案，改善RSRP，吞吐量至少提升4 Mbps")
        self.assertEqual(r["decision"],"infeasible")
        self.assertIsNone(r["recommended_id"])

    def test_power(self):
        p=self.t.raw[1]
        p["parameters"][0].update(key="tx_power",currentValue=33,suggestedValue=36,unit="dBm")
        p["simulation"]["parameterValues"]={"tx_power":36}
        self.t.cards=self.t.render()
        r=self.t.result("改善RSRP，推荐方案，不得提高发射功率")
        self.assertEqual(r["recommended_id"],"1")
        self.assertEqual(r["candidates"][1]["checks"][0]["actual"],"3")

    def test_direction_and_strict(self):
        self.assertEqual(self.t.result("降低时延，吞吐量大于12Mbps，推荐方案")["recommended_id"],"1")
        self.assertEqual(self.t.result("降低时延，吞吐量不低于12Mbps，推荐方案")["recommended_id"],"2")

    def test_observe(self):
        for p in self.t.raw:
            p["simulation"]["metrics"][0]["after"]=-99
        self.t.cards=self.t.render()
        r=self.t.result("改善RSRP，不得提高发射功率，推荐方案")
        self.assertEqual(r["decision"],"observe")
        self.assertIsNone(r["recommended_id"])

    def test_weights(self):
        for a,b,best in [(70,30,"2"),(20,80,"1")]:
            r=self.t.result(f"比较方案，RSRP权重{a}%，吞吐量权重{b}%")
            self.assertEqual(r["recommended_id"],best)

    def test_bad_inputs(self):
        for term in ("时延不超过4Mbps","功耗不超过3W","吞吐量至少提升4%","成本最低",
                     "吞吐量至少提升4Mbps且不得影响UE-01","吞吐量至少提升4,000Mbps","时延降低至少-3ms",
                     "吞吐量权重-1","AP-02发射功率不得提高"):
            with self.subTest(term=term):
                self.assertIsNone(self.t.result("按RSRP推荐方案，"+term)["recommended_id"])

    def test_decline(self):
        r=self.t.result("比较方案，不推荐，改善RSRP，吞吐量至少提升3Mbps")
        self.assertTrue(r["compare_only"])
        self.assertFalse(r["ranking"])

    def test_cards(self):
        c=audit.TestForecastAudit()
        c.setUp()
        d=c.run_case("按RSRP推荐方案，吞吐量至少提升3Mbps")
        self.assertEqual(len(d["plans"]),2)
        self.assertEqual([a["plan_id"] for a in d["presentation"]["recommendations"]],["1"])
        d=c.run_case("按RSRP推荐方案，吞吐量至少提升5Mbps")
        self.assertFalse(d["presentation"]["recommendations"])
        self.assertIn("没有候选",d["answer"])

    def test_baseline(self):
        self.t.raw[0]["simulation"]["metrics"][1]["before"]=22
        self.assertEqual(self.t.result("按RSRP推荐方案，吞吐量至少提升3Mbps")["status"],"invalid")
