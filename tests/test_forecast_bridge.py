"""独立验证编排契约，不依赖模型或用户数据。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from pydantic import ValidationError
from agent_v2.forecast_api import ForecastChat, Window, analyze_forecast, choose

BASE = "2026-01-02 14:12:00"
FULL = dict(start=BASE, end="2026-01-02 17:12:00")
HIST = dict(start="2026-01-02 13:12:00", end=BASE)


def summary(p, *, plans_payload, target_window):
    return dict(status=p["status"], data_status="ok" if p["status"] == "ready" else "insufficient_data",
                scenario=p["scenario"], forecast_id=p["id"], forecast_window=p["forecast"],
                history_window=p["history"], target_window=target_window, base_time=p["baseTime"],
                risk={"alerts": p["alerts"]}, plans=(plans_payload or {}).get("plans", []),
                metrics=[dict(object_id="AP-03", label="吞吐量", unit="Mbps", predicted_mean=40)])


def present(r, **kwargs):
    d = r["evidence"][0]["data"]
    status = ("insufficient_data" if d["status"] != "ready" else
              "performance_warning" if d["risk"]["alerts"] else "normal")
    return dict(presentation=dict(verdict=dict(status=status, summary="研判摘要"), facts=[{}]),
                charts=[{"series": {}}], plans=d["plans"], evidence_meta=[{"id":"E001","title":"预测"}])


class TestForecastBridge(unittest.TestCase):
    def setUp(self):
        self.p = dict(id="f", scenario="校园", history=HIST, forecast=FULL, baseTime=BASE,
                      status="ready", alerts=[dict(id="a", target="AP-03", start="2026-01-02 14:33:00",
                                                  end=FULL["end"], type_label="弱覆盖风险")])
        self.b = SimpleNamespace(_FORECAST_CACHE={"f":self.p}, ForecastPlanRequest=dict,
                                 forecast_plans=Mock(return_value={"code":0,"data":{"plans":[1,2]}}))
        self.args = dict(message="预测风险", forecast_id="f")

    def go(self, fn=summary, call=None, **kw):
        return analyze_forecast(ForecastChat(**{**self.args, **kw}), self.b, fn, call, present)

    def test_snapshot(self):
        d = self.go()["data"]
        # 旧桩只有整数，不能成为已核实的方案。完整正例见 test_forecast_audit。
        self.assertEqual(d["plans"], [])
        self.assertIn("未能核实", d["plan_absent_reason"])
        self.assertEqual(d["evidence"][0]["window"], FULL)
        self.assertNotIn("steps",d)
        self.assertIn("40 Mbps",d["answer"])
        self.assertEqual(self.b.forecast_plans.call_args.args[0]["forecast"],FULL)

    @patch.dict("os.environ", NETTUNE_V2_DEBUG_ENABLED="1")
    def test_debug(self):
        d = self.go(include_debug=True,call=lambda *a,**k:"[0]")["data"]
        self.assertEqual(d["answer_validation"]["mode"],"llm")
        self.assertNotIn("40 Mbps",d["answer"])

    def test_expired(self):
        self.assertEqual(self.go(forecast_id="other").status_code,409)

    def test_unknown_alert(self):
        self.assertEqual(self.go(alert_id="x").status_code,400)

    def test_outside(self):
        self.assertEqual(self.go(target_window=HIST).status_code,400)

    def test_subwindow(self):
        self.b.forecast_plans.return_value["data"]["plans"]=[]
        t = dict(start=BASE,end="2026-01-02 14:20:00")
        self.assertEqual(self.go(target_window=t,alert_id="a").status_code,400)
        d=self.go(target_window=t)["data"]
        self.assertEqual(d["presentation"]["facts"],[])
        self.assertNotIn("40 Mbps",d["answer"])

    def test_empty(self):
        self.p.update(status="insufficient_data",alerts=[])
        d=self.go()
        self.assertEqual(d["code"],0)
        self.assertEqual(d["data"]["presentation"]["verdict"]["status"],"insufficient_data")
        self.assertEqual(d["data"]["charts"],[])
        self.b.forecast_plans.assert_not_called()

    def test_no_module(self):
        self.assertEqual(self.go(None).status_code,503)

    def test_cross_snapshot(self):
        self.assertEqual(self.go(lambda *a,**kw:{**summary(*a,**kw),"forecast_id":"x"}).status_code,502)

    def test_changed(self):
        def change(*a,**kw):
            self.b._FORECAST_CACHE.clear()
            return summary(*a,**kw)
        self.assertEqual(self.go(change).status_code,409)

    def test_strict(self):
        with self.assertRaises(ValidationError):
            ForecastChat(**self.args,base_time=BASE)
        with self.assertRaises(ValidationError):
            Window(start=BASE,end=BASE)

    def test_invalid_model_output(self):
        for s in ("[true]","[-1]","[0,0]","[2]","999 dBm"):
            self.assertEqual(choose("?",["a"],Mock(return_value=s)),([0],1,"rules"))

    def test_retry(self):
        self.assertEqual(choose("?",["a"],Mock(side_effect=["xx","[0]"])),([0],1,"llm"))
