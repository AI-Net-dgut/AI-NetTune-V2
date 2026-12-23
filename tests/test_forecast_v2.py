import unittest

import forecast_model
from agent_v2 import presentation


def _preview(*, with_alerts=True, with_spectra=True, status="ready", samples=183):
    bands = [f"B{i}" for i in range(5)]
    power_hist = [
        {"start": f"2026-01-02 12:0{i}:00", "values": [-88.0 - i] * 5} for i in range(4)
    ]
    power_pred = [
        {"start": f"2026-01-02 12:0{i + 4}:00", "values": [[-97.0, -100.0, -102.0, -104.0][i]] * 5} for i in range(4)
    ]
    occ_hist = [
        {"start": f"2026-01-02 12:0{i}:00", "values": [55.0 + 2.0 * i] * 5} for i in range(4)
    ]
    occ_pred = [
        {"start": f"2026-01-02 12:0{i + 4}:00", "values": [65.0 + 2.0 * i] * 5} for i in range(4)
    ]
    spectra = []
    if with_spectra:
        spectra = [
            {
                "id": "AP-03-power", "observationId": "AP-03", "metric": "power",
                "unit": "dBm", "bands": bands, "history": power_hist, "predicted": power_pred,
            },
            {
                "id": "AP-03-occupancy", "observationId": "AP-03", "metric": "occupancy",
                "unit": "%", "bands": bands, "history": occ_hist, "predicted": occ_pred,
            },
        ]
    alerts = []
    if with_alerts:
        alerts = [{
            "id": "ALT-AP-03-weak", "target": "AP-03", "severity": "high",
            "type": "weak_coverage", "type_label": "弱覆盖风险",
            "spectrumId": "AP-03-power", "start": "2026-01-02 12:06:00",
            "end": "2026-01-02 12:08:00", "riskState": "predicted",
            "title": "AP-03 弱覆盖风险", "summary": "AP-03 连续越阈 3 分钟",
        }]
    impacts = [{
        "id": "sinr", "label": "SINR 均值", "unit": "dB", "targetLabel": "全网",
        "history": [{"time": f"2026-01-02 12:0{i}:00", "value": 18.0 + i} for i in range(4)],
        "predicted": [
            {"time": "2026-01-02 12:04:00", "value": 15.0, "lower": 13.0, "upper": 18.0},
            {"time": "2026-01-02 12:05:00", "value": 16.0, "lower": 14.0, "upper": 19.0},
            {"time": "2026-01-02 12:06:00", "value": 15.0, "lower": 13.0, "upper": 17.0},
            {"time": "2026-01-02 12:07:00", "value": 16.0, "lower": 14.0, "upper": 18.0},
        ],
    }]
    return {
        "id": "forecast-001", "scenario": "campus", "baseTime": "2026-01-02 12:04:00",
        "history": {"start": "2026-01-02 12:00:00", "end": "2026-01-02 12:04:00"},
        "forecast": {"start": "2026-01-02 12:04:00", "end": "2026-01-02 12:34:00"},
        "horizonMinutes": 30, "status": status, "sample_count": samples,
        "spectra": spectra, "impacts": impacts, "alerts": alerts,
    }


def _plans_payload():
    return {
        "plans": [{
            "id": "plan-1", "name": "AP-03 下调发射功率",
            "objectIds": ["AP-03"],
            "parameters": [{"key": "tx_power", "currentValue": 20,
                            "suggestedValue": 17, "unit": "dBm"}],
            "simulation": {"metrics": [
                {"key": "rsrpDbm", "before": -91.0, "after": -87.5},
            ]},
            "description": "降低越区覆盖与干扰",
        }],
        "basis": {"window": "2026-01-02 11:04:00~2026-01-02 12:04:00"},
        "basisWindow": {"start": "2026-01-02 11:04:00", "end": "2026-01-02 12:04:00"},
        "disclaimer": "方案效果为历史窗口等效测算，不代表未来实测。",
    }


def _row(summary):
    return {
        "evidence_id": "E001", "step": 1, "tool_name": "forecast",
        "arguments": {}, "status": "success", "error": None, "data": summary,
    }


class ForecastSummaryTests(unittest.TestCase):
    def test_summary_ready_structure(self):
        summary = forecast_model.build_forecast_summary(_preview())
        self.assertEqual(summary["status"], "ready")
        self.assertEqual(summary["forecast_id"], "forecast-001")
        self.assertEqual(summary["horizon_minutes"], 30)
        self.assertEqual(summary["risk"]["level"], "high")
        self.assertEqual(summary["risk"]["alert_count"], 1)
        self.assertEqual(summary["risk"]["criteria"]["weak_power_dbm"], -95.0)
        self.assertEqual(summary["uncertainty"]["probability_available"], False)
        self.assertTrue(summary["uncertainty"]["impact_interval_available"])
        self.assertFalse(summary["uncertainty"]["spectrum_interval_available"])
        self.assertEqual(len(summary["series"]), 3)
        kinds = [s["kind"] for s in summary["series"]]
        self.assertEqual(kinds[0], "forecast_coverage")
        self.assertEqual(kinds.count("forecast_trend"), 1)
        power = next(s for s in summary["series"] if s["source"] == "spectrum:power")
        self.assertEqual(power["priority"], 0)
        self.assertEqual(power["threshold"]["value"], -95.0)
        self.assertEqual(power["related_alert_ids"], ["ALT-AP-03-weak"])
        impact = next(s for s in summary["series"] if s["source"] == "impact")
        self.assertTrue(impact["has_interval"])
        self.assertEqual(len(impact["predicted"]), 4)
        dq = summary["data_quality"]
        self.assertEqual(dq["effective_window"]["start"], "2026-01-02 12:00:00")
        self.assertEqual(dq["sample_count"], 183)
        self.assertEqual(dq["history_frame_count"], 4)
        self.assertEqual(dq["predicted_frame_count"], 4)
        self.assertEqual(dq["band_count"], 5)
        self.assertIn("不是未来实测", " ".join(summary["limitations"]))

    def test_summary_downsample_and_no_risk(self):
        preview = _preview(with_alerts=False)
        summary = forecast_model.build_forecast_summary(preview, max_points=3)
        self.assertEqual(summary["risk"]["level"], "none")
        self.assertEqual(summary["plan_absent_reason"], "预测窗口未命中越阈风险，按规则不生成处置方案。")
        power = next(s for s in summary["series"] if s["source"] == "spectrum:power")
        self.assertEqual(len(power["history"]), 3)
        self.assertEqual(len(power["predicted"]), 3)
        self.assertEqual(power["history"][0]["time"], "2026-01-02 12:00:00")
        self.assertEqual(power["history"][-1]["time"], "2026-01-02 12:03:00")
        self.assertEqual(power["predicted"][0]["time"], "2026-01-02 12:04:00")
        self.assertEqual(power["predicted"][-1]["time"], "2026-01-02 12:07:00")

    def test_summary_stats_use_full_frames_not_downsampled(self):
        """预测统计量必须按全帧计算，max_points 只影响图表展示序列。"""
        preview = _preview(with_alerts=False)
        power_spec = next(s for s in preview["spectra"] if s["metric"] == "power")
        # max_points=3 会采样索引 0,2,3，故意把被跳过的第 1 帧设为唯一越阈低谷。
        for frame, value in zip(power_spec["predicted"], [-90.0, -130.0, -90.0, -90.0]):
            frame["values"] = [value] * 5
        summary = forecast_model.build_forecast_summary(preview, max_points=3)
        power = next(s for s in summary["series"] if s["source"] == "spectrum:power")
        self.assertEqual(len(power["predicted"]), 3)
        self.assertEqual(power["predicted"][0]["value"], -90.0)
        power_metric = next(m for m in summary["metrics"] if m["key"] == "spectrum_power")
        self.assertEqual(power_metric["predicted_mean"], -100.0)
        self.assertEqual(power_metric["predicted_min"], -130.0)
        self.assertEqual(power_metric["predicted_max"], -90.0)
        self.assertEqual(power_metric["predicted_peak_breach_ratio"], 1.0)

        impact = next(s for s in summary["series"] if s["source"] == "impact")
        self.assertEqual(len(impact["predicted"]), 3)
        impact_metric = next(m for m in summary["metrics"] if m["key"] == "sinr")
        self.assertEqual(impact_metric["predicted_mean"], 15.5)
        self.assertEqual(impact_metric["predicted_min"], 15.0)
        self.assertEqual(impact_metric["predicted_max"], 16.0)

    def test_summary_insufficient(self):
        summary = forecast_model.build_forecast_summary({
            "id": "forecast-empty", "scenario": "campus", "status": "insufficient_data",
            "spectra": [], "impacts": [], "alerts": [],
        })
        self.assertEqual(summary["status"], "insufficient_data")
        self.assertEqual(summary["data_status"], "insufficient_data")
        self.assertEqual(summary["risk"]["level"], "unknown")
        self.assertEqual(summary["series"], [])
        self.assertEqual(summary["plans"], [])
        self.assertEqual(summary["plan_absent_reason"], "预测数据不足，未生成处置方案。")
        self.assertIn("预测数据不足", " ".join(summary["limitations"]))

    def test_summary_plans_and_target_window(self):
        target = {"start": "2026-01-02 12:10:00", "end": "2026-01-02 12:20:00"}
        summary = forecast_model.build_forecast_summary(
            _preview(), plans_payload=[_plans_payload()["plans"][0]], target_window=target)
        self.assertEqual(summary["target_window"], target)
        self.assertEqual(len(summary["plans"]), 1)
        self.assertEqual(summary["plans"][0]["id"], "plan-1")
        self.assertIsNone(summary["plan_basis"])
        self.assertIn("不是未来时段实测结果", " ".join(summary["limitations"]))

    def test_summary_plans_payload_dict(self):
        summary = forecast_model.build_forecast_summary(_preview(), plans_payload=_plans_payload())
        self.assertEqual(len(summary["plans"]), 1)
        self.assertIn("window", summary["plan_basis"])
        self.assertEqual(summary["plan_disclaimer"], "方案效果为历史窗口等效测算，不代表未来实测。")
        self.assertIn("11:04:00", " ".join(summary["limitations"]))

    def test_summary_missing_data_without_status(self):
        summary = forecast_model.build_forecast_summary({"id": "x", "spectra": [], "impacts": []})
        self.assertEqual(summary["status"], "insufficient_data")
        self.assertEqual(summary["risk"]["level"], "unknown")


class ForecastPresentationTests(unittest.TestCase):
    def test_verdict_facts_plans_charts(self):
        summary = forecast_model.build_forecast_summary(_preview(), plans_payload=_plans_payload())
        result = {"evidence": [_row(summary)]}
        pres = presentation.build_presentation(result)
        payload = presentation.build_presentation_payload(result)

        verdict = pres["verdict"]
        self.assertEqual(verdict["status"], "performance_warning")
        self.assertEqual(verdict["severity"], "high")
        self.assertEqual(verdict["label"], "AP-03 预计弱覆盖风险")
        self.assertEqual(verdict["target"], "AP-03")
        self.assertIn("预测窗口 2026-01-02 12:04:00~2026-01-02 12:34:00", verdict["summary"])

        facts = pres["facts"]
        self.assertEqual(len(facts), 3)
        power_fact = facts[0]
        self.assertEqual(power_fact["value"], "-104")
        self.assertEqual(power_fact["stat"], "min")
        self.assertEqual(power_fact["assessment"], "critical")
        self.assertEqual(power_fact["period"], "forecast_window")
        self.assertEqual(power_fact["threshold"], {"value": "-95", "operator": "lt", "label": "弱覆盖阈值"})
        self.assertEqual(power_fact["window"]["start"], "2026-01-02 12:04:00")
        self.assertEqual(power_fact["evidence_ids"], ["E001"])
        impact_fact = next(f for f in facts if "预测均值" in f["label"])
        self.assertEqual(impact_fact["assessment"], "not_judged")
        self.assertEqual(impact_fact["value"], "15.5")

        plans = payload["plans"]
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["source"], "forecast")
        self.assertEqual(plans[0]["target_ap"], "AP-03")
        self.assertTrue(any("发射功率" in p["name"] or "功率" in p["label"] for p in plans[0]["parameters"]))
        effect = plans[0]["effects"][0]
        self.assertEqual(effect["metric"], "RSRP")
        self.assertEqual(effect["delta"], 3.5)
        self.assertEqual(plans[0]["evidence_ids"], ["E001"])

        charts = payload["charts"]
        self.assertEqual(len(charts), 3)
        self.assertEqual([c["kind"] for c in charts].count("forecast_coverage"), 2)
        self.assertEqual([c["kind"] for c in charts].count("forecast_trend"), 1)
        coverage = next(c for c in charts if c["kind"] == "forecast_coverage")
        self.assertEqual(len(coverage["series"]["history"]), 4)
        self.assertEqual(len(coverage["series"]["predicted"]), 4)
        self.assertEqual(coverage["threshold"]["value"], -95.0)
        self.assertEqual(coverage["forecast_window"]["end"], "2026-01-02 12:34:00")

        dq = pres["data_quality"]
        self.assertEqual(dq["effective_window"]["start"], "2026-01-02 12:00:00")
        self.assertEqual(dq["sample_count"], 183)
        self.assertEqual(dq["data_status"], "ok")
        self.assertIn("不是未来实测", " ".join(pres["limitations"]))
        self.assertIn("不代表发生概率", " ".join(pres["limitations"]))

        meta = payload["evidence_meta"][0]
        self.assertEqual(meta["title"], "AP-03 预测研判")
        self.assertEqual(meta["window"]["start"], "2026-01-02 12:04:00")
        self.assertIn("预测窗口", meta["summary"])
        self.assertIn("频谱功率", meta["targets"][0]["metric"] if meta["targets"] else "")

    def test_presentation_normal_no_plans(self):
        summary = forecast_model.build_forecast_summary(_preview(with_alerts=False))
        result = {"evidence": [_row(summary)]}
        pres = presentation.build_presentation(result)
        payload = presentation.build_presentation_payload(result)
        self.assertEqual(pres["verdict"]["status"], "normal")
        self.assertEqual(pres["verdict"]["severity"], "none")
        self.assertEqual(payload["plans"], [])
        self.assertIn("未命中越阈风险", payload["plan_absent_reason"])

    def test_presentation_insufficient(self):
        summary = forecast_model.build_forecast_summary({
            "id": "forecast-empty", "scenario": "campus", "status": "insufficient_data",
            "spectra": [], "impacts": [], "alerts": [],
        })
        result = {"evidence": [_row(summary)]}
        pres = presentation.build_presentation(result)
        payload = presentation.build_presentation_payload(result)
        self.assertEqual(pres["verdict"]["status"], "insufficient_data")
        self.assertEqual(pres["verdict"]["label"], "预测数据不足")
        self.assertEqual(pres["facts"], [])
        self.assertEqual(payload["plans"], [])
        self.assertEqual(payload["charts"], [])
        self.assertIn("当前历史采样不足以支撑预测", " ".join(pres["limitations"]))

    def test_new_chart_series(self):
        result = {"evidence": [
            {"evidence_id": "E2", "tool_name": "query_spectrum", "status": "success",
             "data": {"data_status": "ok", "query_ref": {"scenario": "campus", "ap_id": "AP-03"},
                      "bands": [{"band_id": "B1"}], "thresholds": {"occupancy_pct": 80},
                      "threshold_counts": {"occupancy": 1}, "scope": {"samples": 10},
                      "effective_window": {"start": "2026-01-02 12:00:00", "end": "2026-01-02 12:04:00"}}},
            {"evidence_id": "E3", "tool_name": "analyze_user_impact", "status": "success",
             "data": {"data_status": "ok", "query_ref": {"scenario": "campus", "ap_id": "AP-03"},
                      "per_ue": [{"user_id": "U1"}], "effects": {"sinr": 1.2},
                      "effective_window": {"start": "2026-01-02 12:00:00", "end": "2026-01-02 12:04:00"}}},
            {"evidence_id": "E4", "tool_name": "run_registered_test", "status": "success",
             "data": {"data_status": "ok", "query_ref": {"scenario": "campus", "ap_id": "AP-03"},
                      "hypothesis": {"hypothesis_id": "H1", "title": "同频干扰",
                                     "status": "supported", "metrics": {"sinr": 8},
                                     "support_evidence": [{"metric": "sinr"}],
                                     "window": {"start": "2026-01-02 12:00:00", "end": "2026-01-02 12:04:00"}}}},
        ]}
        charts = presentation.build_charts(result)
        by_kind = {c["kind"]: c for c in charts}
        self.assertIn("spectrum", by_kind)
        self.assertEqual(len(by_kind["spectrum"]["series"]["bands"]), 1)
        self.assertIn("user_impact", by_kind)
        self.assertEqual(by_kind["user_impact"]["series"]["per_ue_total"], 1)
        self.assertEqual(by_kind["user_impact"]["series"]["counts"]["benefited"], 0)
        self.assertIn("hypothesis", by_kind)
        self.assertEqual(by_kind["hypothesis"]["series"]["hypothesis_id"], "H1")
        self.assertEqual(len(by_kind["hypothesis"]["series"]["support_evidence"]), 1)


if __name__ == "__main__":
    unittest.main()
