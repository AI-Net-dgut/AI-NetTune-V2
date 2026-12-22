import unittest
from agent_v2.forecast_compare import GOALS, attach, compare, objective
from agent_v2.presentation import _plan_from_v1


class TestCompare(unittest.TestCase):
    def setUp(self):
        self.hist={"start":"2026-01-02 13:12:00","end":"2026-01-02 14:12:00"}
        w={"start":self.hist["end"],"end":"2026-01-02 17:12:00"}
        self.d=dict(forecast_id="f",scenario="校园",history_window=self.hist,
                    forecast_window=w,target_window=w,
                    risk={"alerts":[dict(target="AP-03",type="weak_coverage",**w)]})
        self.raw=[]
        for i in (1,2):
            scope=dict(scenario="校园",**self.hist)
            m=[dict(key=key,objectId="AP-03",before=10,after=10) for key,_,_,_ in GOALS.values()]
            m[0].update(before=-93,after=-93+i)
            m[2]["after"]=14-i
            m[3]["after"]=10-i
            sim=dict(metrics=m,parameterValues={"tilt":i},status="completed",scope=scope,
                     subject={"type":"ap","id":"AP-03"})
            self.raw.append(dict(id=str(i),name=f"方案{i}",scope=scope,origin="forecast",
                objectIds=["AP-03"],configRevision=1,basis=dict(forecastId="f",risk=dict(ap="AP-03",**w),
                basisWindow=self.hist),simulation=sim,parameters=[dict(key="tilt",unit="°",
                currentValue=5,suggestedValue=i,objectId="AP-03")],tradeoffs=["复核干扰"]))
        self.cards=self.render()

    def render(self):
        return [dict(_plan_from_v1(p,"E001"),source="forecast") for p in self.raw]

    def result(self,q="推荐方案"):
        return compare(q,self.d,self.raw,self.cards)[1]

    def test_coverage(self):
        self.assertEqual(self.result()["recommended_id"],"2")

    def test_throughput(self):
        self.assertEqual(self.result("弱覆盖场景，优先吞吐量，怎么选方案")["recommended_id"],"1")

    def test_delay(self):
        self.assertEqual(self.result("按时延推荐方案")["recommended_id"],"2")

    def test_cost(self):
        for q in ["兼顾功耗和覆盖推荐方案","成本最低的方案","比较时延和吞吐量方案"]:
            self.assertIsNone(self.result(q)["recommended_id"])

    def test_tie_or_worse(self):
        for after in [-91,-95]:
            for p in self.raw:
                p["simulation"]["metrics"][0]["after"]=after
            self.cards=self.render()
            self.assertIsNone(self.result()["recommended_id"])

    def test_one(self):
        self.assertIsNone(compare("推荐方案",self.d,self.raw[:1],self.cards[:1])[1]["recommended_id"])

    def test_empty(self):
        self.assertEqual(compare("推荐方案",self.d,[],[])[1]["status"],"empty")

    def test_other_query(self):
        self.assertEqual(self.result("风险如何")["status"],"not_requested")

    def test_param(self):
        self.raw[0]["simulation"]["parameterValues"]["tilt"]=4
        self.assertEqual(self.result()["status"],"invalid")

    def test_object(self):
        self.raw[0]["simulation"]["metrics"][0]["objectId"]="AP-02"
        self.assertEqual(self.result()["status"],"invalid")

    def test_card(self):
        self.cards[0]["effects"][0]["delta"]=99
        self.assertEqual(self.result()["status"],"invalid")

    def test_snapshot(self):
        self.raw[1]["basis"]["forecastId"]="stale"
        self.assertEqual(self.result()["status"],"invalid")

    def test_baseline(self):
        self.raw[0]["simulation"]["metrics"][0]["before"]=-103
        self.cards=self.render()
        self.assertEqual(self.result()["status"],"invalid")

    def test_revision(self):
        self.raw[0]["configRevision"]=2
        self.assertEqual(self.result()["status"],"invalid")

    def test_bad_window(self):
        self.raw[0]["scope"]["end"]="2026-01-02 14:11:00"
        self.assertEqual(self.result()["status"],"invalid")

    def test_card_order(self):
        view={}
        text,info=attach(view,self.cards,"推荐方案",self.d,self.raw)
        self.assertEqual([p["plan_id"] for p in view["recommendations"]],["1","2"])
        self.assertIn("优先复核",view["recommendations"][1]["detail"])
        self.assertIn("+2 dB",text)
        self.assertIn("复核干扰",text)
