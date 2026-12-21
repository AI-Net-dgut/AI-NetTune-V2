import unittest

from agent_v2.presentation import (
    build_charts,
    build_plans,
    build_presentation,
    build_presentation_payload,
    build_readable_evidence,
)


def _row(tool, data, evidence_id="E001", status="success"):
    return {
        "evidence_id": evidence_id,
        "step": 1,
        "tool_name": tool,
        "arguments": {},
        "status": status,
        "error": None,
        "data": data,
    }


def _fault_congestion_data():
    return {
        "reply": "AP-01 判定为网络拥塞",
        "intent": "fault_diagnosis",
        "data_status": "ok",
        "sample_count": 183,
        "effective_window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        "query_ref": {"scenario": "校园", "ap_id": "AP-01",
                      "start_time": "2026-01-03 09:00:00", "end_time": "2026-01-03 10:00:00"},
        "detail": {
            "is_anomaly": True,
            "anomaly_type": "网络拥塞",
            "level": "严重",
            "current_state": "fault_active",
            "affected_aps": ["AP-01"],
            "cause": "AP-01拥塞采样占比70%、PRB均值81.8%、频段最大越阈50/40，两维均越阈，判定为容量拥塞",
            "kpi_evidence": [
                {"metric": "sinr", "value": 1.54, "threshold": 5, "status": "异常"},
                {"metric": "congestion_ratio", "value": 0.699, "threshold": 0.25, "status": "异常"},
                {"metric": "spectrum_occupancy_bands", "value": 50, "threshold": 40, "status": "异常"},
            ],
            "ap_comparison": [
                {"ap_id": "AP-01", "rsrp_avg": -90.7, "sinr_avg": 1.5, "thr_avg": 29.1,
                 "prb_avg": 81.8, "weak_ratio": 0.0, "cong_ratio": 0.699,
                 "anomaly_type": "网络拥塞", "level": "严重"},
            ],
            "performance_hints": [],
            "hourly_trend": [{"hour": "09:00", "rsrp": -90.7}],
            "candidates": [
                {"rank": 1, "cause": "AP-01容量不足/接入用户过多导致拥塞", "confidence": 0.92,
                 "rule_score": 0.92,
                 "support_evidence": ["拥塞采样占比 70% > 阈值 25%"],
                 "against_evidence": ["RSRP均值-90.7dBm正常"],
                 "pending_checks": ["核查活跃用户数与容量规划"]},
            ],
        },
        "plans": [
            {
                "id": "PLAN-AP-01-offload",
                "name": "邻区负载均衡",
                "description": "把 15% 的业务分流到邻区，降低本区 PRB 占用。",
                "scope": {"scenario": "校园", "apId": "AP-01",
                          "start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
                "objectIds": ["AP-01"],
                "parameters": [{"key": "offload_pct", "label": "向邻区分流比例", "unit": "%",
                                "currentValue": 0, "suggestedValue": 15}],
                "conditions": ["邻区有剩余容量"],
                "tradeoffs": ["分流可能带来切换增加"],
                "simulation": {
                    "status": "completed",
                    "metrics": [
                        {"key": "throughputMbps", "objectId": "AP-01", "before": 29.12, "after": 36.11},
                        {"key": "resourceUtilizationPct", "objectId": "AP-01", "before": 81.76, "after": 69.76},
                    ],
                    "limitations": ["经验系数来自工程经验，不是本场景实测标定"],
                },
            },
        ],
    }


def _query_kpi_data():
    return {
        "reply": "截至2026-01-03 10:00:00，AP-01：本时段存在明显劣化：弱覆盖采样占比 0%、拥塞采样占比 70%……",
        "data_status": "ok",
        "effective_window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        "query_ref": {"scenario": "校园", "ap_id": "AP-01",
                      "start_time": "2026-01-03 09:00:00", "end_time": "2026-01-03 10:00:00"},
        "sample_count": 183,
        "metrics": {
            "rsrp": {"mean": -90.7, "unit": "dBm", "valid_count": 183, "sample_count": 183},
            "sinr": {"mean": 1.5, "unit": "dB", "valid_count": 183, "sample_count": 183},
            "throughput": {"mean": 29.1, "unit": "Mbps", "valid_count": 183, "sample_count": 183},
            "prb_usage": {"mean": 81.8, "unit": "%", "valid_count": 183, "sample_count": 183},
            "weak_coverage_ratio": {"mean": 0.0, "unit": "%", "display_value": "0%",
                                    "valid_count": 183, "sample_count": 183},
            "congestion_ratio": {"mean": 0.6995, "unit": "%", "display_value": "70%",
                                 "valid_count": 183, "sample_count": 183},
        },
        "thresholds": {"rsrp": -100.0, "sinr": 5.0, "weak_ratio": 0.05, "congestion_ratio": 0.05},
        "weak_ratio": 0.0,
        "congestion_ratio": 0.6995,
    }


def _spectrum_data():
    return {
        "reply": "AP-01 频谱统计",
        "data_status": "ok",
        "effective_window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        "query_ref": {"scenario": "校园", "ap_id": "AP-01",
                      "start_time": "2026-01-03 09:00:00", "end_time": "2026-01-03 10:00:00"},
        "scope": {"samples": 3050},
        "thresholds": {"weak_power_dbm": -95.0, "congestion_occupancy_pct": 80.0},
        "statistics": {
            "power_dbm": {"mean": -76.0176, "min": -94.82, "p95": -64.5},
            "occupancy_pct": {"mean": 73.643, "p95": 91.6955},
        },
        "threshold_counts": {"weak_power_samples": 0, "congestion_occupancy_samples": 2111},
        "per_ap": [{"ap_id": "AP-01", "verdict": {"available": True, "weak": False, "cong": True}}],
    }


def _heatmap_data(method="kriging"):
    return {
        "reply": "校园 RSRP 覆盖网格",
        "data_status": "ok",
        "effective_window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        "query_ref": {"scenario": "校园",
                      "start_time": "2026-01-03 09:00:00", "end_time": "2026-01-03 10:00:00"},
        "metric": "rsrp",
        "unit": "dBm",
        "method_name": method,
        "sample_points": 183,
        "grid_count": 504,
        "value_stats": {"mean": -90.7526, "min": -104.35, "max": -63.74},
        "summary": {"weak_threshold_dbm": -105.0, "weak_grid_count": 0,
                    "weak_grid_ratio": 0.0, "sampled_grid_count": 504},
        "variance": None if method == "grid_mean" else [1.0] * 504,
        "variance_unit": "dBm^2",
        "fallback_reason": "kriging_unavailable" if method == "grid_mean" else None,
    }


class TestPresentation(unittest.TestCase):
    def test_fault_payload_contract_and_target(self):
        payload = build_presentation_payload(
            {"evidence": [_row("fault_diagnosis", _fault_congestion_data())]},
            requested_window={"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        )
        pres = payload["presentation"]
        self.assertEqual(pres["verdict"]["status"], "fault")
        self.assertEqual(pres["verdict"]["target"], "AP-01")
        self.assertEqual(pres["verdict"]["current_state"], "fault_active")
        self.assertGreaterEqual(len(pres["facts"]), 3)
        for fact in pres["facts"]:
            self.assertEqual(fact["object_id"], "AP-01")
            self.assertIsInstance(fact["value"], str)
            self.assertTrue(fact["value"])
            self.assertIn(fact["assessment"], {"normal", "warning", "critical", "not_judged"})
            self.assertIn("threshold", fact)
        # 百分比展示与文案一致（70，而不是 69.9）
        cong = next(f for f in pres["facts"] if f["metric"] == "拥塞采样占比")
        self.assertEqual(cong["value"], "70")
        # 候选原因只能标 candidate，不能写成根因
        self.assertTrue(pres["causes"])
        self.assertTrue(all(c["status"] == "candidate" for c in pres["causes"]))
        # 方案和推荐来自 plans，带参数与效果
        self.assertEqual(len(payload["plans"]), 1)
        plan = payload["plans"][0]
        self.assertEqual(plan["name"], "邻区负载均衡")
        self.assertEqual(plan["parameters"][0]["suggested"], 15)
        self.assertTrue(plan["effects"])
        self.assertTrue(pres["recommendations"])
        self.assertEqual(pres["recommendations"][0]["plan_id"], plan["id"])
        # 图表、可读证据
        self.assertEqual(payload["charts"][0]["kind"], "trend")
        meta = payload["evidence_meta"][0]
        self.assertEqual(meta["id"], "E001")
        self.assertTrue(meta["title"])
        self.assertTrue(meta["summary"])
        self.assertTrue(meta["targets"])

    def test_no_data_is_insufficient_not_fake_plan(self):
        data = {
            "reply": "请求时段超出系统支撑范围，无可研判数据",
            "data_status": "no_data",
            "effective_window": None,
            "range_notice": "本次请求超出支撑范围",
            "query_ref": {"scenario": "校园", "ap_id": "AP-01",
                          "start_time": "2026-02-10 09:00:00", "end_time": "2026-02-10 10:00:00"},
            "detail": {"reason": "超出系统支撑范围", "ap_comparison": []},
            "plans": [],
        }
        payload = build_presentation_payload(
            {"evidence": [_row("fault_diagnosis", data)]},
            requested_window={"start": "2026-02-10 09:00:00", "end": "2026-02-10 10:00:00"},
        )
        pres = payload["presentation"]
        self.assertEqual(pres["verdict"]["status"], "insufficient_data")
        self.assertEqual(pres["facts"], [])
        self.assertEqual(payload["plans"], [])
        self.assertTrue(payload["plan_absent_reason"])
        self.assertEqual(payload["charts"], [])
        self.assertEqual(pres["data_quality"]["data_status"], "no_data")
        self.assertIsNone(pres["data_quality"]["effective_window"])
        self.assertIsNotNone(pres["data_quality"]["requested_window"])
        self.assertIn("samples", {x["key"] for x in pres["coverage"]["not_checked"]})
        self.assertTrue(pres["limitations"])

    def test_query_kpi_facts_use_structured_metrics_and_reply_precision(self):
        pres = build_presentation(
            {"evidence": [_row("query_kpi", _query_kpi_data())]},
            requested_window={"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        )
        self.assertEqual(pres["verdict"]["status"], "performance_warning")
        by_metric = {f["metric"]: f for f in pres["facts"]}
        self.assertEqual(by_metric["RSRP"]["value"], "-90.7")
        self.assertEqual(by_metric["SINR"]["assessment"], "warning")
        self.assertEqual(by_metric["拥塞采样占比"]["value"], "70")
        self.assertIn(by_metric["拥塞采样占比"]["assessment"], {"warning", "critical"})
        self.assertTrue(all(f["sample_count"] == 183 for f in pres["facts"]))

    def test_facts_deduped_by_object_metric_window(self):
        pres = build_presentation(
            {"evidence": [_row("query_spectrum", _spectrum_data())]},
            requested_window={"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        )
        self.assertEqual(pres["verdict"]["status"], "performance_warning")
        keys = [(f["object_id"], f["metric"], f["window"]["start"], f["window"]["end"])
                for f in pres["facts"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertGreaterEqual(len(pres["facts"]), 3)
        # 占用率 P95 越阈被保留，不再因为均值而去重丢失
        p95 = next(f for f in pres["facts"] if f["metric"] == "频谱占用率")
        self.assertEqual(p95["stat"], "p95")
        self.assertEqual(p95["assessment"], "critical")

    def test_heatmap_kriging_and_grid_mean_payloads(self):
        for method in ("kriging", "grid_mean"):
            payload = build_presentation_payload(
                {"evidence": [_row("get_heatmap", _heatmap_data(method))]},
                requested_window={"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
            )
            pres = payload["presentation"]
            self.assertEqual(pres["verdict"]["status"], "normal")
            self.assertGreaterEqual(len(pres["facts"]), 3)
            self.assertEqual(payload["charts"][0]["kind"], "coverage")
            self.assertEqual(payload["charts"][0]["object_id"], "校园")
            meta = payload["evidence_meta"][0]
            self.assertIn("覆盖热力", meta["title"])
    def test_hypothesis_refuted_uses_readable_statement(self):
        data = {
            "reply": "反驳",
            "data_status": "ok",
            "effective_window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
            "query_ref": {"scenario": "校园", "ap_id": "AP-01",
                          "start_time": "2026-01-03 09:00:00", "end_time": "2026-01-03 10:00:00"},
            "hypothesis": {
                "test_id": "weak_coverage", "test_name": "弱覆盖检验",
                "statement": "按「weak_coverage」检验该对象是否成立",
                "object": "AP-01", "status": "refuted",
                "window": {"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
                "refute_evidence": [
                    {"metric": "rsrp_avg", "value": -90.693, "threshold": -100, "relation": ">="},
                    {"metric": "weak_ratio", "value": 0.0, "threshold": 0.1, "relation": "<="},
                ],
                "support_evidence": [],
                "metrics": {"sample_count": 183},
                "limitations": ["反驳仅针对该条假设"],
            },
        }
        payload = build_presentation_payload(
            {"evidence": [_row("run_registered_test", data)]},
            requested_window={"start": "2026-01-03 09:00:00", "end": "2026-01-03 10:00:00"},
        )
        pres = payload["presentation"]
        self.assertEqual(pres["verdict"]["status"], "normal")
        self.assertIn("弱覆盖检验", pres["verdict"]["summary"])
        self.assertNotIn("weak_coverage", pres["verdict"]["summary"])
        self.assertEqual(pres["causes"][0]["status"], "refuted")
        self.assertNotIn("weak_coverage", pres["causes"][0]["statement"])

    def test_retrieve_cases_excluded_from_numeric_facts(self):
        data = {"total": 1, "displayed": 1, "cases": [{"case_id": "c1", "name": "历史案例"}],
                "reply": "检索到 1 条历史相似案例", "intent": "retrieve_cases"}
        payload = build_presentation_payload({"evidence": [_row("retrieve_cases", data)]})
        pres = payload["presentation"]
        self.assertEqual(pres["verdict"]["status"], "info")
        self.assertEqual(pres["facts"], [])
        self.assertEqual(payload["plans"], [])
        self.assertIn("历史案例", pres["limitations"][0])


if __name__ == "__main__":
    unittest.main()