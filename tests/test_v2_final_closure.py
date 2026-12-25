"""固定对照三项失败的回归：原稿未留存，构造同一违规的可复现答复。"""
import unittest
import json
from agent_v2.api import AnalysisRequest, analyze
from agent_v2.registry import create_default_registry
from agent_v2.plan_simulation import simulate_plan_candidates
from agent_v2.simulation_claims import planner_simulations, simulation_checks
from agent_v2.hypothesis_refs import MISSING

C01 = ("AP-01", "2026-01-03 09:00:00", "2026-01-03 10:00:00")
C03 = ("AP-02", "2026-01-01 10:30:00", "2026-01-01 11:30:00")
C04 = ("AP-03", "2026-01-02 13:16:12", "2026-01-02 14:16:12")

def body(result):
    return json.loads(result.body) if hasattr(result, "body") else result

class FinalClosure(unittest.TestCase):
    def execute(self, case, defect, mode="good"):
        ap, start, end = case
        request = AnalysisRequest(message=f"分析 {ap} 当前性能下降是否由弱覆盖或容量拥塞造成，并给出数据依据与限制。",
                                  window_start=start, window_end=end, include_debug=True)
        observed = []
        def planner(p):
            n = len(p["evidence"])
            if n == 0:
                return dict(type="tool_call",tool="fault_diagnosis",arguments=dict(ap_id=ap))
            if n < 3:
                return dict(type="tool_call",tool="run_registered_test",
                            arguments=dict(test_id="congestion" if n==1 else "weak_coverage",ap_id=ap))
            correction = p["context"].get("answer_correction")
            h = [e["data"]["hypothesis"] for e in p["evidence"] if e["tool_name"]=="run_registered_test"]
            lines = [f'{x["hypothesis_id"]} {ap} {x["test_name"]} 状态为 {x["status"]} {x["evidence_id"]} 。'
                     for x in h]
            if ap=="AP-01":
                head = f"{ap} SINR 均值 1.54 dB E001 。"
            else:
                head = f"{ap} SINR 均值 -17.36 dB E001 。"
            draft = head+"\n"+"\n".join(lines)+"\n当前结果为核查线索，不等于现场确认根因。"
            if not correction:
                if defect=="hypothesis":
                    draft += "\n总结：supported 与 refuted。"
                elif defect=="precision":
                    draft += "\nSINR 均值 -17.359 dB E001 。"
                elif defect=="wrong_numeric":
                    draft += "\nSINR 均值 -17.999 dB E001 。"
                elif defect=="wrong_ap":
                    draft += "\nAP-03 SINR 均值 -17.359 dB E001 。"
            else:
                observed.append(correction)
                self.assertEqual(p["available_tools"],[])
                if mode=="omit":
                    draft = draft.replace(lines[-1], f"已完成检验 {h[-1]['evidence_id']} 。")
                if mode=="wrong":
                    draft = draft.replace(h[-1]["status"], "supported" if h[-1]["status"]=="refuted" else "refuted")
                if mode=="drop_metric":
                    draft = draft.replace(head,"诊断见 E001 。")
            return dict(type="final",answer=draft)
        response = body(analyze(request, create_default_registry(), planner))
        return response, observed

    def test_c01_missing_reference(self):
        response, trace = self.execute(C01,"hypothesis")
        self.assertEqual(response["code"],0,response)
        d=response["data"]
        self.assertEqual((d["tool_calls"],d["retry_count"]),(3,1))
        self.assertEqual(trace[0]["kind"],"hypothesis_citations")
        self.assertIn(MISSING,d["initial_violations"])
        self.assertEqual({h["status"] for h in d["hypotheses"]},{"supported","refuted"})

    def test_c01_no_dropping_hypothesis(self):
        for mode in ("omit","wrong","drop_metric"):
            with self.subTest(mode=mode):
                response, trace = self.execute(C01,"hypothesis",mode)
                self.assertEqual(response["code"],40901,response)
                self.assertIsNone(response["data"]["answer"])
                self.assertEqual(len(trace),1)

    def test_c03_duplicate_precision(self):
        response, trace = self.execute(C03,"precision")
        self.assertEqual(response["code"],0,response)
        self.assertEqual(response["data"]["retry_count"],1)
        self.assertEqual(len(trace),1)
        self.assertNotIn("-17.359",response["data"]["answer"])

    def test_c03_wrong_metric_or_ap_still_rejected(self):
        for defect in ("wrong_numeric","wrong_ap"):
            response, trace = self.execute(C03,defect)
            self.assertEqual(response["code"],40901,response)
            self.assertEqual(len(trace),0)

    def test_c03_no_dropping_hypothesis(self):
        response, trace = self.execute(C03,"precision","omit")
        self.assertEqual(response["code"],40901,response)
        self.assertEqual(len(trace),1)

    def test_c04_names_and_effects(self):
        ap,start,end=C04
        candidates=[
            dict(id="c2",name="提升发射功率 3 dBm",parameters={"tx_power":23}),
            dict(id="up",name="提升发射功率 3 dBm",parameters={"tx_power":36}),
            dict(id="power",name="提升发射功率",parameters={"tx_power":36}),
            dict(id="multi",name="提升功率",parameters={"tx_power":23,"tilt":5}),
            dict(id="same",name="改善覆盖",parameters={"tx_power":33}),
        ]
        d=simulate_plan_candidates("校园",ap,candidates,start,end)
        ranks={r["candidate_id"]:r for r in d["ranking"]}
        r=ranks["c2"]
        self.assertIn("降低发射功率",r["name"])
        self.assertEqual(r["changed_parameters"]["tx_power"],{"from":33.0,"to":23.0})
        self.assertEqual(r["effects"]["rsrp_db"],-10)
        self.assertEqual(r["after"]["throughput"],25.019)
        self.assertIn("提高发射功率",ranks["up"]["name"])
        self.assertEqual(ranks["up"]["after"]["throughput"],38.958)
        self.assertEqual(ranks["power"]["name"],"提升发射功率")
        self.assertIn("降低发射功率",ranks["multi"]["name"])
        self.assertIn("降低天线下倾角",ranks["multi"]["name"])
        self.assertIn("无参数变化",ranks["same"]["name"])
        row=dict(evidence_id="E003",status="success",tool_name="simulate_plan_candidates",
                 arguments=dict(ap_id=ap,candidates=candidates),data=d)
        original=json.dumps(row,ensure_ascii=False,sort_keys=True)
        payload=dict(evidence=[row],history=[dict(tool="simulate_plan_candidates",
                    evidence_id="E003",arguments=row["arguments"],result={"data":d})])
        ev,hist=planner_simulations(payload)
        self.assertNotIn("candidates",ev[0]["arguments"])
        self.assertNotIn("candidates",hist[0]["arguments"])
        self.assertEqual(json.dumps(row,ensure_ascii=False,sort_keys=True),original)
        self.assertEqual(simulation_checks("「提升发射功率 3 dBm」收益为负 E003",{"E003":row})[1],
                         ["仿真方案名称须以实际配置变化核实后的名称为准"])
        self.assertIsNone(simulation_checks(f'「{r["name"]}」收益为负 E003',{"E003":row}))
