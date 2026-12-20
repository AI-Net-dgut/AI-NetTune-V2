import unittest
from agent_v2.window_validator import validate_window
from agent_v2.registry import ToolRegistry
from agent_v2.orchestrator import DynamicOrchestrator

A = "2026-01-03 10:00:00"
B = "2026-01-03 11:00:00"
C = "2026-01-03 12:00:00"


def item(start=A, end=B, ref="E001", **detail):
    return {"tool_name": "query_kpi" if ref == "E001" else "fault_diagnosis",
            "status": "success", "evidence_id": ref, "arguments": {},
            "data": {"query_ref": {"start_time": start, "end_time": end}, "detail": detail}}


def run_check(*items, request="", answer="", ctx=None, refs=None):
    ids = refs or [x["evidence_id"] for x in items]
    check = {"ok": True, "valid_evidence": ids, "cited_evidence": ids, "violations": []}
    return validate_window(check, answer, items, request, ctx)


class TestWindow(unittest.TestCase):
    def test_normalized(self):
        self.assertTrue(run_check(item(), request="2026-01-03 10:00 至 2026-01-03 11:00")["ok"])

    def test_prompt(self):
        self.assertFalse(run_check(item(), request=f"{A} 至 {C}")["ok"])

    def test_answer(self):
        self.assertFalse(run_check(item(), answer=f"{A} ~ {C}")["ok"])

    def test_args(self):
        e = item()
        e["arguments"]["win_end"] = C
        self.assertFalse(run_check(e)["ok"])

    def test_context(self):
        self.assertFalse(run_check(item(), ctx={"window_start": A, "window_end": C})["ok"])

    def test_reversed(self):
        self.assertFalse(run_check(item(B, A))["ok"])

    def test_bad_date(self):
        self.assertFalse(run_check(item("2026-02-30 12:00:00"))["ok"])

    def test_missing_end(self):
        self.assertFalse(run_check(item(A, None))["ok"])

    def test_no_time(self):
        self.assertEqual(run_check(item(None, None))["window"]["status"], "not_checked")

    def test_partial(self):
        e = item(A, C, "E002", data_range={"start": A, "end": B})
        self.assertFalse(run_check(e)["ok"])

    def test_outside(self):
        e = item(B, C, "E002", data_range={"start": A, "end": A})
        self.assertFalse(run_check(e)["ok"])

    def test_notice(self):
        self.assertFalse(run_check(item(ref="E002", range_notice="已裁剪"))["ok"])

    def test_effective(self):
        self.assertFalse(run_check(item(effective_window={"start": A, "end": C}))["ok"])

    def test_two_tools(self):
        self.assertFalse(run_check(item(), item(B, C, "E002"))["ok"])

    def test_uncited(self):
        self.assertTrue(run_check(item(), item(B, C, "E002"), refs=["E001"])["ok"])

    def test_no_samples(self):
        self.assertFalse(run_check(item(ref="E002", reason="该时间窗口无数据"))["ok"])

    def test_integration(self):
        registry = ToolRegistry.from_mapping({"query_kpi": lambda: item()["data"]})
        decisions = iter([{"type": "tool_call", "tool": "query_kpi", "arguments": {}},
                          {"type": "final", "answer": "查询完成，依据 E001 。"}])
        agent = DynamicOrchestrator(registry, lambda payload: next(decisions))
        result = agent.run("校园查询", context={"win_start": A, "win_end": C})
        self.assertEqual(result["status"], "validation_failed")
        self.assertEqual(result["answer_validation"]["window"]["status"], "failed")
        self.assertIsNone(result["answer"])


BASE_START = "2026-01-03 08:59:59"
BASE_END = "2026-01-03 09:59:59"
CTX = {"win_start": A, "win_end": B}


def single_item(tool, ref="E001", **extra):
    data = {
        "query_ref": {"start_time": A, "end_time": B},
        "effective_window": {"start": A, "end": B},
        "data_range": {"start": "2026-01-01 00:00:00", "end": "2026-01-31 23:59:00"},
        "data_status": "ok",
        "range_notice": "",
    }
    data.update(extra)
    return {"tool_name": tool, "status": "success", "evidence_id": ref,
            "arguments": {"win_start": A, "win_end": B}, "data": data}


def compare_item(ref="E001", **extra):
    data = {
        "query_ref": {"start_time": A, "end_time": B,
                      "baseline_start": BASE_START, "baseline_end": BASE_END},
        "effective_window": {"start": A, "end": B},
        "data_range": {"start": "2026-01-01 00:00:00", "end": "2026-01-31 23:59:00"},
        "data_status": "ok",
        "range_notice": "基准窗口未提供，按当前窗口之前紧邻的等长时段推断",
        "parameters": {"baseline_inferred": True},
        "current_window": {"requested": {"start": A, "end": B},
                           "effective": {"start": A, "end": B}},
        "baseline_window": {"requested": {"start": BASE_START, "end": BASE_END},
                            "effective": {"start": BASE_START, "end": BASE_END}},
    }
    data.update(extra)
    return {"tool_name": "compare_windows", "status": "success", "evidence_id": ref,
            "arguments": {"win_start": A, "win_end": B}, "data": data}


class TestExpandedWindowCoverage(unittest.TestCase):
    def test_p1_and_hypothesis_single_window_tools_pass(self):
        for tool in ("run_registered_test", "simulate_plan_candidates", "analyze_user_impact"):
            with self.subTest(tool=tool):
                result = run_check(single_item(tool), ctx=CTX,
                                   answer="分析完成，依据 E001 。")
                self.assertTrue(result["ok"], result["window"]["violations"])
                self.assertEqual(result["window"]["status"], "passed")
                self.assertEqual(result["window"]["checks"][0]["status"], "matched")

    def test_single_window_tool_wrong_window_still_fails(self):
        e = single_item("simulate_plan_candidates",
                        query_ref={"start_time": A, "end_time": C})
        self.assertFalse(run_check(e, ctx=CTX)["ok"])

    def test_compare_windows_inferred_baseline_passes(self):
        answer = f"当前 {A} 至 {B}，基准 {BASE_START} 至 {BASE_END}，依据 E001 。"
        result = run_check(compare_item(), ctx=CTX, answer=answer)
        self.assertTrue(result["ok"], result["window"]["violations"])
        self.assertEqual(result["window"]["status"], "passed")
        self.assertEqual(result["window"]["mode"], "dual_window")
        row = result["window"]["checks"][0]
        self.assertEqual(row["current_window"], {"start": A, "end": B})
        self.assertEqual(row["baseline_window"], {"start": BASE_START, "end": BASE_END})

    def test_compare_windows_accepts_request_mentioning_two_windows(self):
        request = f"比较 {A} 至 {B} 与 {BASE_START} 至 {BASE_END}"
        result = run_check(compare_item(), request=request, ctx=CTX,
                           answer="对比完成，依据 E001 。")
        self.assertTrue(result["ok"], result["window"]["violations"])

    def test_compare_windows_explicit_baseline_passes(self):
        e = compare_item()
        e["arguments"].update(baseline_start=BASE_START, baseline_end=BASE_END)
        e["data"]["range_notice"] = ""
        result = run_check(e, ctx=CTX, answer="对比完成，依据 E001 。")
        self.assertTrue(result["ok"], result["window"]["violations"])

    def test_compare_windows_wrong_inferred_baseline_fails(self):
        e = compare_item()
        e["data"]["query_ref"]["baseline_start"] = "2026-01-03 09:00:00"
        result = run_check(e, ctx=CTX)
        self.assertFalse(result["ok"])
        self.assertEqual(result["window"]["status"], "failed")

    def test_compare_windows_clipped_or_insufficient_fails(self):
        e = compare_item(data_status="insufficient_data")
        self.assertFalse(run_check(e, ctx=CTX)["ok"])
        e2 = compare_item(range_notice="基准窗口已裁剪为 2026-01-03 09:00:00 ~ 2026-01-03 09:59:59")
        e2["data"]["baseline_window"]["effective"] = {"start": "2026-01-03 09:00:00", "end": BASE_END}
        self.assertFalse(run_check(e2, ctx=CTX)["ok"])

    def test_compare_windows_answer_third_window_fails(self):
        answer = f"{A} 至 {C} 依据 E001 。"
        self.assertFalse(run_check(compare_item(), ctx=CTX, answer=answer)["ok"])

    def test_compare_windows_mixed_with_current_window_tool_passes(self):
        result = run_check(compare_item(), single_item("query_kpi", "E002"),
                           ctx=CTX, answer="对比完成，依据 E001、E002 。")
        self.assertTrue(result["ok"], result["window"]["violations"])
        self.assertEqual(result["window"]["mode"], "mixed")
