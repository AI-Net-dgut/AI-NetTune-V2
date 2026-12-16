"""唐苗在组长 agent_v2 骨架上补齐的 P0/P1/多假设核查单元测试（不依赖 main / 真实数据）。"""
import unittest

from agent_v2.evidence import EvidenceManager
from agent_v2.executor import ToolExecutor
from agent_v2.hypothesis import (
    CRITERIA_VERSION,
    HypothesisStore,
    TEST_REGISTRY,
    available_tests,
    evaluate_test,
    test_ids,
)
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.registry import ToolRegistry
from agent_v2.tool_specs import RUN_REGISTERED_TEST_SCHEMA, TOOL_SCHEMA_OVERRIDES


def make_rows(n, rsrp, sinr, thr, prb, loss, status="normal"):
    return [{"rsrp": rsrp, "sinr": sinr, "throughput": thr, "prb_usage": prb,
             "packet_loss": loss, "latency": 20, "network_status": status}
            for _ in range(n)]


class TestHypothesisVerification(unittest.TestCase):
    def test_weak_coverage_supported(self):
        rows = make_rows(10, -115, -5, 5, 50, 5, "weak_coverage")
        verdict = evaluate_test("weak_coverage", rows)
        self.assertEqual(verdict["status"], "supported")
        self.assertEqual(verdict["test_name"], "弱覆盖检验")
        self.assertTrue(verdict["support_evidence"])
        self.assertEqual(verdict["criteria_version"], CRITERIA_VERSION)

    def test_congestion_refuted_for_weak_rows(self):
        rows = make_rows(10, -115, -5, 5, 50, 5, "weak_coverage")
        verdict = evaluate_test("congestion", rows)
        self.assertEqual(verdict["status"], "refuted")
        self.assertTrue(verdict["refute_evidence"])

    def test_too_few_samples_inconclusive(self):
        rows = make_rows(4, -120, -8, 1, 30, 8, "weak_coverage")
        verdict = evaluate_test("weak_coverage", rows)
        self.assertEqual(verdict["status"], "inconclusive")
        self.assertIn("少于 5 条", verdict["missing_info"][0])
        self.assertEqual(verdict["metrics"]["sample_count"], 4)

    def test_unknown_test_inconclusive(self):
        verdict = evaluate_test("no_such_test", make_rows(10, -115, -5, 5, 50, 5))
        self.assertEqual(verdict["status"], "inconclusive")
        self.assertIn("未注册", verdict["missing_info"][0])

    def test_edge_user_requires_user_id(self):
        rows = make_rows(10, -110, 0, 10, 50, 1, "weak_coverage")
        missing = evaluate_test("edge_user", rows, {})
        self.assertEqual(missing["status"], "inconclusive")
        self.assertIn("user_id", missing["missing_info"][0])
        ok = evaluate_test("edge_user", rows, {"user_id": "UE-01"})
        self.assertEqual(ok["status"], "supported")

    def test_store_propose_verify_revise_supersede(self):
        store = HypothesisStore(run_id="test-run")
        rec = store.propose("AP-01 弱覆盖", "weak_coverage", {"ap_id": "AP-01"},
                            "AP-01", {"start": "a", "end": "b"})
        self.assertEqual(rec.status, "pending")
        store.verify(rec.hypothesis_id, make_rows(6, -112, -2, 3, 45, 6, "weak_coverage"))
        self.assertEqual(rec.status, "supported")
        self.assertEqual(len(rec.events), 1)
        new = store.revise(rec.hypothesis_id, statement="AP-01 拥塞", test_id="congestion")
        self.assertEqual(new.supersedes_id, rec.hypothesis_id)
        self.assertEqual(rec.superseded_by, new.hypothesis_id)
        self.assertEqual(rec.status, "supported")      # 旧记录结论保留，历史不可变
        self.assertEqual(len(store.to_dict()["records"]), 2)

    def test_registry_catalog(self):
        self.assertEqual(len(test_ids()), 6)
        self.assertEqual(len(available_tests()), 6)
        self.assertEqual(TEST_REGISTRY["weak_coverage"].criteria_version, CRITERIA_VERSION)


class TestSchemaAndEnvelope(unittest.TestCase):
    def test_schema_override_and_access(self):
        def fake_user_experience(scenario: str, user_id: str | None = None):
            return {}

        registry = ToolRegistry()
        registry.register(
            "user_experience", fake_user_experience,
            param_schema=TOOL_SCHEMA_OVERRIDES["user_experience"]["param_schema"],
            access="read",
        )
        spec = registry.get_spec("user_experience")
        schema = spec.to_json_schema()
        self.assertEqual(spec.access, "read")
        self.assertEqual(schema["required"], ["scenario", "user_id"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["scenario"]["enum"], ["校园", "商场", "体育馆"])
        self.assertEqual(schema["properties"]["user_id"]["pattern"], r"^UE-\d{2}$")

    def test_all_v1_tools_have_override_and_run_tool_schema(self):
        self.assertEqual(
            set(TOOL_SCHEMA_OVERRIDES),
            {"query_kpi", "fault_diagnosis", "user_experience",
             "get_heatmap", "get_topology", "forecast", "chat"},
        )
        self.assertEqual(RUN_REGISTERED_TEST_SCHEMA["required"], ["scenario", "test_id"])
        self.assertEqual(RUN_REGISTERED_TEST_SCHEMA["properties"]["test_id"]["enum"], test_ids())

    def test_executor_enforces_schema_required(self):
        def fake_ue(scenario: str, user_id: str | None = None):
            return {}

        registry = ToolRegistry()
        registry.register(
            "user_experience", fake_ue,
            param_schema=TOOL_SCHEMA_OVERRIDES["user_experience"]["param_schema"],
        )
        result = ToolExecutor(registry).execute("user_experience", {"scenario": "校园"})
        self.assertEqual(result.status, "error")
        self.assertIn("缺少必填参数：user_id", result.error)

    def test_envelope_keeps_raw_and_flattens_fields(self):
        registry = ToolRegistry.from_mapping({
            "query_kpi": lambda scenario: {"reply": "ok", "detail": {"x": 1},
                                           "chart": {"series": [1, 2]}},
        })
        result = ToolExecutor(registry).execute("query_kpi", {"scenario": "校园"})
        self.assertEqual(result.status, "success")
        envelope = result.to_dict()["envelope"]
        self.assertEqual(envelope["schema_version"], "v2.1")
        self.assertEqual(envelope["tool"], "query_kpi")
        self.assertEqual(envelope["data_status"], "ok")
        self.assertEqual(envelope["access"], "read")
        self.assertEqual(envelope["reply"], "ok")
        self.assertEqual(envelope["data"], result.data)
        self.assertEqual(envelope["detail"], {"x": 1})
        self.assertEqual(envelope["chart"], {"series": [1, 2]})
        self.assertEqual(envelope["meta"]["args"], {"scenario": "校园"})

    def test_error_envelope(self):
        registry = ToolRegistry.from_mapping({"query_kpi": lambda scenario: {}})
        result = ToolExecutor(registry).execute("query_kpi", {})
        envelope = result.to_dict()["envelope"]
        self.assertEqual(result.status, "error")
        self.assertEqual(envelope["data_status"], "failed")
        self.assertTrue(envelope["error"])
        self.assertIsNone(envelope["data"])


class TestEvidenceFiveFields(unittest.TestCase):
    def test_ap_metric_fields(self):
        manager = EvidenceManager()
        record = manager.add_tool_result(
            1, "query_kpi",
            {"scenario": "校园", "ap_id": "AP-01", "metric": "rsrp",
             "win_start": "2026-01-01 10:00:00", "win_end": "2026-01-01 12:00:00"},
            {"status": "success", "data": {"reply": "x"}},
        )
        self.assertEqual(record["object"], "AP-01")
        self.assertEqual(record["window"], {"start": "2026-01-01 10:00:00",
                                            "end": "2026-01-01 12:00:00"})
        self.assertEqual(record["metric"], "rsrp")
        self.assertEqual(record["unit"], "dBm")
        self.assertEqual(record["caliber"], "query_kpi")
        self.assertEqual(record["metadata"]["ap_id"], "AP-01")

    def test_user_object_priority_and_query_ref(self):
        manager = EvidenceManager()
        record = manager.add_tool_result(
            1, "user_experience", {"user_id": "UE-01"},
            {"status": "success", "data": {"query_ref": {
                "scenario": "校园", "user_id": "UE-01",
                "start_time": "a", "end_time": "b"}}},
        )
        self.assertEqual(record["object"], "UE-01")
        self.assertEqual(record["window"], {"start": "a", "end": "b"})
        self.assertIsNone(record["metric"])
        self.assertIsNone(record["unit"])

    def test_whole_network_default_object(self):
        manager = EvidenceManager()
        record = manager.add_tool_result(
            1, "get_topology", {"scenario": "校园"},
            {"status": "success", "data": {"query_ref": {
                "scenario": "校园", "start_time": "a", "end_time": "b"}}},
        )
        self.assertEqual(record["object"], "整网")
        self.assertEqual(record["window"], {"start": "a", "end": "b"})


class TestOrchestratorContextDefaults(unittest.TestCase):
    def test_context_fills_missing_window_and_schema_in_tools(self):
        observed = []

        def planner(payload):
            observed.append(payload)
            if payload["step"] == 1:
                return {"type": "tool_call", "tool": "query_kpi",
                        "arguments": {"scenario": "校园"}}
            return {"type": "final", "answer": "完成"}

        def fake_kpi(scenario: str, win_start: str | None = None,
                     win_end: str | None = None):
            return {"scenario": scenario, "win_start": win_start, "win_end": win_end,
                    "metric": "rsrp", "value": -95}

        registry = ToolRegistry()
        registry.register(
            "query_kpi", fake_kpi,
            param_schema=TOOL_SCHEMA_OVERRIDES["query_kpi"]["param_schema"],
        )
        orchestrator = DynamicOrchestrator(registry, planner)
        result = orchestrator.run(
            "查询校园 RSRP",
            context={"scenario": "校园",
                     "window_start": "2026-01-01 10:00:00",
                     "window_end": "2026-01-01 12:00:00"},
        )
        self.assertEqual(result["status"], "success")
        args = result["steps"][0]["arguments"]
        self.assertEqual(args["win_start"], "2026-01-01 10:00:00")
        self.assertEqual(args["win_end"], "2026-01-01 12:00:00")
        tool_meta = observed[0]["available_tools"][0]
        self.assertEqual(tool_meta["access"], "read")
        self.assertEqual(tool_meta["schema"]["required"], ["scenario"])
        envelope = result["steps"][0]["result"]["envelope"]
        self.assertEqual(envelope["schema_version"], "v2.1")
        self.assertEqual(envelope["metric"], "rsrp")


if __name__ == "__main__":
    unittest.main()