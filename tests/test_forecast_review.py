"""同对象预测与历史核查回归。"""
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import tests.test_forecast_bridge as bridge
from agent_v2.forecast_api import claims
from agent_v2.forecast_review import investigate, extract, requested_aps
from agent_v2.registry import ToolRegistry

H = bridge.HIST
A = [{"target":"AP-03","type":"weak_coverage","start":bridge.BASE,"end":bridge.FULL["end"]}]


def fixture():
    return dict(query_ref=dict(scenario="校园",ap_id="AP-03",start_time=H["start"],end_time=H["end"]),
                effective_window=H,data_status="ok",
                metrics={"rsrp":dict(mean=-94.1,unit="dBm",valid_count=8)},
                statistics={"power_dbm":dict(mean=-87,valid_count=12)})


def registry(d, access="read"):
    def tool(scenario, ap_id, win_start, win_end):
        return d
    r=ToolRegistry()
    for name in ("query_kpi","query_spectrum"):
        r.register(name,tool,access=access)
    return r


def run(d, question="核查原因", call=None, alerts=A):
    return investigate(SimpleNamespace(message=question,scenario="校园"),alerts,H,call,registry(d))


class TestReview(unittest.TestCase):
    def test_filter(self):
        ms=[dict(object_id=x,label="功率",predicted_mean=-82,unit="dBm")
            for x in ("AP-01","校园","AP-03",None)]
        lines=claims(dict(risk=dict(alerts=A),metrics=ms),bridge.FULL,False,"预测风险")
        self.assertEqual(len(lines),2)
        self.assertTrue(all("AP-03" in s for s in lines))

    def test_normalize(self):
        self.assertEqual(requested_aps("ap3 和 AP-01"),{"AP-03","AP-01"})

    def test_out_of_scope(self):
        t=bridge.TestForecastBridge()
        t.setUp()
        self.assertEqual(t.go(message="核查 AP-01").status_code,400)
        t.b.forecast_plans.assert_not_called()

    def test_two(self):
        r=run(fixture())
        self.assertEqual([x["id"] for x in r["evidence"]],["E002","E003"])
        self.assertEqual(r["steps"][0]["arguments"]["win_end"],H["end"])

    def test_model(self):
        call=Mock(side_effect=["query_kpi","finish"])
        r=run(fixture(),call=call)
        self.assertEqual([x["tool"] for x in r["evidence"]],["query_kpi"])
        self.assertIn("-94.1",call.call_args.args[1])

    def test_force_both(self):
        r=run(fixture(),"核查 KPI 和频谱",Mock(side_effect=["query_kpi","finish"]))
        self.assertEqual(len(r["notes"]),2)

    def test_block_write(self):
        r=run(fixture(),call=Mock(return_value="save_case"))
        self.assertEqual([x["tool"] for x in r["steps"]],["query_spectrum","query_kpi"])

    def test_wrong_ap(self):
        d=fixture()
        d["query_ref"]["ap_id"]="AP-01"
        self.assertFalse(run(d)["notes"])

    def test_clipped(self):
        self.assertFalse(run(dict(fixture(),effective_window=bridge.FULL))["evidence"])

    def test_empty(self):
        self.assertFalse(run(dict(fixture(),data_status="no_data"))["evidence"])

    def test_bad_samples(self):
        d=fixture()
        d["metrics"]["rsrp"]["valid_count"]=0
        d["statistics"]["power_dbm"]["mean"]=float("nan")
        self.assertFalse(run(d)["notes"])

    def test_wrong_unit(self):
        d=fixture()
        d["metrics"]["rsrp"]["unit"]="dB"
        self.assertIsNone(extract("query_kpi",d,"AP-03",H,"校园"))

    def test_no_extra(self):
        self.assertFalse(run(fixture(),"有哪些风险")["steps"])
        self.assertFalse(run(fixture(),alerts=[])["steps"])
        self.assertFalse(run(fixture(),alerts=A+[dict(A[0],target="AP-02")])["steps"])

    def test_response(self):
        t=bridge.TestForecastBridge()
        t.setUp()
        with patch("agent_v2.forecast_review.create_default_registry",return_value=registry(fixture())):
            d=t.go(message="核查 AP-03 风险原因")["data"]
        self.assertEqual(len(d["evidence"]),3)
        self.assertNotIn("steps",d)
        self.assertIn("历史核查",d["answer"])
        self.assertIn("不能据此确认",d["answer"])
        self.assertEqual(d["evidence"][1]["window"],H)
