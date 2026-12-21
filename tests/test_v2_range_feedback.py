"""区分数据支持范围与请求窗口，并验证重复指标修订不得改变事实。"""
import unittest
from agent_v2.answer_validator import AnswerValidator
from agent_v2.metric_validator import validate_final
from agent_v2.window_validator import validate_window
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry
from agent_v2.retry import correction_request

A = "2026-01-03 09:00:00"
B = "2026-01-03 10:00:00"
LO = "2026-01-01 00:00:00"
HI = "2026-01-30 23:59:00"
SHORT = "2026-01-07 23:59:00"
CTX = {"win_start": A, "win_end": B}
H = "网格 RSRP 均值 -90.7526 dBm，证据E001。"
D = "诊断 SINR均值1.54dB E001 。弱覆盖检验 RSRP均值-90.693dBm E002 。"
DUP = "总结 SINR均值1.54dB，RSRP均值-90.693dBm。"


def record(tool, ref, end, **data):
    return dict(status="success", tool_name=tool, evidence_id=ref, data=dict(
        data_status="ok", query_ref={"start_time": A, "end_time": B},
        effective_window={"start": A, "end": B}, data_range={"start": LO, "end": end}, **data))


def validate(text, rows):
    return validate_window(validate_final(text, rows, AnswerValidator()), text, rows, "", CTX)


class TestRangeFeedback(unittest.TestCase):
    def setUp(self):
        self.grid = [record("get_heatmap", "E001", HI, metric="rsrp", unit="dBm",
                            value_stats={"mean": -90.7526})]
        self.rows = [record("fault_diagnosis", "E001", SHORT,
                            detail={"kpi_evidence": [{"metric": "sinr", "avg_value": 1.54}]}),
                     record("run_registered_test", "E002", HI,
                            hypothesis={"status": "refuted", "metrics": {"rsrp_avg": -90.693}})]

    def test_heat_metadata(self):
        check = validate(H + f"数据覆盖范围为 {LO} 至 {HI} E001 。", self.grid)
        self.assertTrue(check["ok"], check)
        self.assertEqual(check["window"]["requested"], (A, B))
        self.assertEqual(len(check["window"]["verified_data_ranges"]), 1)

    def test_separate_sources(self):
        check = validate(D + f"数据范围 {LO} 至 {SHORT} E001 。data_range: {LO} ~ {HI} E002 。", self.rows)
        self.assertTrue(check["ok"], check)
        self.assertEqual(len(check["window"]["verified_data_ranges"]), 2)

    def test_wrong_source(self):
        self.assertFalse(validate(D + f"数据覆盖范围 {LO} 至 {SHORT} E002 。", self.rows)["ok"])

    def test_wrong_range(self):
        self.assertFalse(validate(H + f"数据覆盖范围 {LO} 至 {SHORT} E001 。", self.grid)["ok"])

    def test_no_local_ref(self):
        self.assertFalse(validate(H + f"数据范围 {LO} 至 {HI} 。", self.grid)["ok"])

    def test_cannot_use_as_window(self):
        self.assertFalse(validate(H + f"查询窗口 {LO} 至 {HI} E001 。", self.grid)["ok"])

    def test_label_cannot_launder_query(self):
        self.assertFalse(validate(H + f"数据覆盖范围 {A} 至 {B} E001 。", self.grid)["ok"])

    def test_clipped(self):
        self.grid[0]["data"]["range_notice"] = "裁剪"
        check = validate(H + f"数据覆盖范围 {LO} 至 {HI} E001 。", self.grid)
        self.assertFalse(check["ok"])
        self.assertIsNone(correction_request(H, self.grid, "", CTX, check))

    def test_invented_window_no_retry(self):
        text = H + f"窗口 {LO} 至 {SHORT} E001 。"
        self.assertIsNone(correction_request(text, self.grid, "", CTX, validate(text, self.grid)))

    def test_bad_value_no_retry(self):
        text = D + DUP.replace("1.54", "1.55")
        self.assertIsNone(correction_request(text, self.rows, "", CTX, validate(text, self.rows)))

    def simulate(self, rows, first, second):
        reg = ToolRegistry.from_mapping({r["tool_name"]: (lambda data=r["data"]: data) for r in rows})
        actions = [{"type": "tool_call", "tool": r["tool_name"]} for r in rows]
        actions += [{"type": "final", "answer": a} for a in (first, second)]
        def planner(payload):
            if payload["context"].get("answer_correction"):
                self.assertEqual(payload["available_tools"], [])
            return actions.pop(0)
        result = DynamicOrchestrator(reg, planner, retry_once=True, max_steps=5).run("分析", CTX)
        self.assertEqual(result["retry_count"], 1, result)
        self.assertEqual(result["tool_calls"], len(rows))
        return result

    def test_repair_range(self):
        r = self.simulate(self.grid, H + f"时间 {LO} 至 {HI} E001 。", H)
        self.assertEqual(r["status"], "success")

    def test_repair_both(self):
        r = self.simulate(self.rows, D + DUP + f"{LO} 至 {SHORT}。{LO} 至 {HI}。", D)
        self.assertEqual(r["answer"], D)
        self.assertTrue(r["initial_violations"])

    def test_drop_metric(self):
        r = self.simulate(self.rows, D + DUP, "诊断 SINR均值1.54dB E001 。已核查 E002 。")
        self.assertIsNone(r["answer"])

    def test_still_uncited(self):
        r = self.simulate(self.rows, D + DUP, D + DUP)
        self.assertEqual(r["status"], "validation_failed")
