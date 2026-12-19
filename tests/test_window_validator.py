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
