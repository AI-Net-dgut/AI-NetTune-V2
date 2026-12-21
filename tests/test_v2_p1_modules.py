"""V2 P1 模块测试：统计方法、方案仿真排序、用户影响、历史案例。"""
import os
import tempfile
import unittest
from unittest.mock import patch

from agent_v2.case_repository import (
    CaseRepository,
    NOTICE,
    retrieve_cases,
    review_case,
    save_case,
)
from agent_v2.plan_simulation import simulate_plan_candidates
from agent_v2.statistics import compare_windows, compute_metric_stats
from agent_v2.user_impact import analyze_user_impact, classify_user_impact


def make_rows(n, ap="AP-01", user="UE-01", rsrp=-100.0, sinr=2.0, thr=50.0,
              latency=20.0, loss=1.0, prb=60.0):
    return [{
        "timestamp": f"2026-01-03 09:0{i}:00",
        "ap_id": ap, "user_id": user,
        "rsrp": rsrp, "sinr": sinr, "throughput": thr,
        "latency": latency, "packet_loss": loss, "prb_usage": prb,
        "network_status": "normal",
    } for i in range(n)]


class TestStatistics(unittest.TestCase):
    def test_descriptive_stats_keeps_missing_values_out(self):
        rows = [{"rsrp": -100}, {"rsrp": -90}, {"rsrp": None}, {"rsrp": ""}, {"rsrp": -80}]
        stats = compute_metric_stats(rows, "rsrp")
        self.assertEqual(stats["sample_count"], 5)
        self.assertEqual(stats["valid_count"], 3)
        self.assertEqual(stats["missing_count"], 2)
        self.assertEqual(stats["mean"], -90.0)
        self.assertEqual(stats["median"], -90.0)
        self.assertEqual(stats["p95"], -81.0)

    def test_compare_windows_returns_mean_median_quantiles(self):
        current = make_rows(4, rsrp=-95.0)
        baseline = make_rows(4, rsrp=-105.0)
        with patch("main.filter_rows", side_effect=[current, baseline]), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = compare_windows(
                "校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00",
                "2026-01-03 07:00:00", "2026-01-03 08:00:00", ap_id="AP-01")
        self.assertEqual(result["data_status"], "ok")
        self.assertEqual(result["current_window"]["sample_count"], 4)
        self.assertEqual(result["baseline_window"]["sample_count"], 4)
        rsrp = result["comparison"]["rsrp"]
        self.assertEqual(rsrp["mean_delta"], 10.0)
        self.assertEqual(rsrp["median_delta"], 10.0)
        self.assertEqual(result["method"]["quantile_method"], "linear")

    def test_rows_with_all_missing_metric_are_insufficient_data(self):
        current = make_rows(4, rsrp=None)
        baseline = make_rows(4, rsrp=None)
        with patch("main.filter_rows", side_effect=[current, baseline]), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = compare_windows(
                "校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00",
                "2026-01-03 07:00:00", "2026-01-03 08:00:00", metric="rsrp")
        self.assertEqual(result["data_status"], "insufficient_data")
        self.assertEqual(result["current_window"]["sample_count"], 4)
        self.assertIsNone(result["comparison"]["rsrp"]["mean_delta"])
        self.assertIn("缺少有效值", result["range_notice"])

    def test_scenario_without_samples_reports_coverage(self):
        with patch("main.filter_rows", return_value=[]), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}), \
             patch("main._DATA_SCENARIOS", ("校园",)):
            result = compare_windows(
                "商场", "2026-01-03 09:00:00", "2026-01-03 10:00:00",
                "2026-01-03 07:00:00", "2026-01-03 08:00:00")
        self.assertEqual(result["data_status"], "no_data")
        self.assertIn("当前没有采样数据", result["range_notice"])
        self.assertIn("校园", result["range_notice"])


class TestPlanSimulation(unittest.TestCase):
    def test_ranking_is_deterministic_and_invalid_rejected(self):
        rows = make_rows(5, rsrp=-100.0, prb=60.0)
        candidates = [
            {"id": "A", "name": "降下倾角", "parameters": {"tilt": 4.0}},
            {"id": "B", "name": "提功率", "parameters": {"tx_power": 36.0}},
            {"id": "C", "name": "非法倾角", "parameters": {"tilt": 20.0}},
            {"id": "D", "name": "扩容", "parameters": {"capacity": "one_carrier"}},
        ]
        with patch("main.filter_rows", return_value=rows):
            first = simulate_plan_candidates(
                "校园", "AP-01", candidates,
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
            second = simulate_plan_candidates(
                "校园", "AP-01", candidates,
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        self.assertEqual([x["candidate_id"] for x in first["ranking"]],
                         [x["candidate_id"] for x in second["ranking"]])
        scores = [x["benefit_score"] for x in first["ranking"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        by_id = {x["candidate_id"]: x for x in first["ranking"]}
        self.assertEqual(by_id["A"]["effects"]["rsrp_db"], 4.8)
        self.assertEqual(by_id["A"]["score_components"]["rsrp_gain_db"], 4.8)
        self.assertEqual(len(first["rejected"]), 1)
        self.assertEqual(first["rejected"][0]["candidate_id"], "C")
        self.assertIn("tilt", first["rejected"][0]["error"])

    def test_no_samples_returns_no_data(self):
        with patch("main.filter_rows", return_value=[]), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = simulate_plan_candidates(
                "校园", "AP-01", [{"parameters": {"tilt": 5.0}}],
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        self.assertEqual(result["data_status"], "no_data")
        self.assertEqual(result["ranking"], [])

    def test_rows_without_modeled_metrics_are_insufficient_data(self):
        rows = make_rows(5, rsrp=None, prb=None)
        with patch("main.filter_rows", return_value=rows), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = simulate_plan_candidates(
                "校园", "AP-01", [{"parameters": {"tilt": 5.0}}],
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        self.assertEqual(result["data_status"], "insufficient_data")
        self.assertEqual(result["ranking"], [])
        self.assertIn("缺少 rsrp/prb_usage", result["range_notice"])


class TestUserImpact(unittest.TestCase):
    def test_four_buckets(self):
        before, after = [], []
        # UE-01 全面改善
        before += make_rows(5, user="UE-01", rsrp=-108, sinr=1, thr=40, latency=30, loss=2, prb=60)
        after += make_rows(5, user="UE-01", rsrp=-102, sinr=3, thr=50, latency=28, loss=1, prb=55)
        # UE-02 全面退化
        before += make_rows(5, user="UE-02", rsrp=-100, sinr=3, thr=50, latency=20, loss=1, prb=50)
        after += make_rows(5, user="UE-02", rsrp=-104, sinr=2, thr=45, latency=23, loss=2, prb=56)
        # UE-03 无明显变化
        before += make_rows(5, user="UE-03", rsrp=-95, sinr=5, thr=80, latency=15, loss=0.5, prb=40)
        after += make_rows(5, user="UE-03", rsrp=-95, sinr=5, thr=80, latency=15, loss=0.5, prb=40)
        # UE-04 样本不足
        before += make_rows(2, user="UE-04", rsrp=-100, sinr=2, thr=50, latency=20, loss=1, prb=60)
        after += make_rows(2, user="UE-04", rsrp=-98, sinr=2.5, thr=55, latency=19, loss=0.8, prb=58)

        result = classify_user_impact(before, after)
        self.assertEqual(result["benefited_ues"], ["UE-01"])
        self.assertEqual(result["degraded_ues"], ["UE-02"])
        self.assertEqual(result["unchanged_ues"], ["UE-03"])
        self.assertEqual(result["unknown_ues"], ["UE-04"])
        self.assertEqual(result["counts"], {"benefited": 1, "degraded": 1,
                                            "unknown": 1, "unchanged": 1})

    def test_conflicting_metrics_tie_is_unknown(self):
        before = make_rows(5, user="UE-05", rsrp=-100, sinr=2, thr=50, latency=20, loss=1, prb=60)
        after = make_rows(5, user="UE-05", rsrp=-97, sinr=2, thr=50, latency=22, loss=1, prb=60)
        result = classify_user_impact(before, after)
        self.assertEqual(result["unknown_ues"], ["UE-05"])
        self.assertIn("冲突", result["per_ue"]["UE-05"]["reason"])

    def test_all_ue_short_samples_are_insufficient_data(self):
        rows = make_rows(2, user="UE-01")
        with patch("main.filter_rows", return_value=rows), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = analyze_user_impact(
                "校园", "AP-01", {"tilt": 5.0},
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        self.assertEqual(result["data_status"], "insufficient_data")
        self.assertEqual(result["counts"]["unknown"], 1)
        self.assertIn("样本不足", result["range_notice"])

    def test_rows_without_user_id_are_insufficient_data(self):
        rows = make_rows(5, user="")
        with patch("main.filter_rows", return_value=rows), \
             patch("main._network_data_range", return_value={
                 "start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:59"}):
            result = analyze_user_impact(
                "校园", "AP-01", {"tilt": 5.0},
                "2026-01-03 09:00:00", "2026-01-03 10:00:00")
        self.assertEqual(result["data_status"], "insufficient_data")
        self.assertEqual(result["per_ue"], {})
        self.assertIn("user_id", result["range_notice"])


class TestCaseRepository(unittest.TestCase):
    def test_save_retrieve_review_and_versioning(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = CaseRepository(os.path.join(tmp, "cases.json"))
            record = repo.save({
                "title": "AP-01 弱覆盖处理案例",
                "scenario": "校园",
                "summary": "下调倾角后 RSRP 改善",
                "ap_id": "AP-01",
                "symptoms": "弱覆盖",
                "tags": ["弱覆盖", "倾角"],
                "source": "manual",
            })
            case_id = record["case_id"]
            self.assertEqual(record["version"], 1)
            self.assertEqual(record["review_status"], "pending")
            result = repo.retrieve(query="弱覆盖")
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["cases"][0]["case_id"], case_id)
            self.assertIn("参考线索", result["notice"])

            reviewed = repo.review(case_id, "approved", reviewer="组长",
                                   note="可复用", expected_version=1)
            self.assertEqual(reviewed["version"], 2)
            self.assertEqual(reviewed["review_status"], "approved")
            self.assertEqual(repo.get(case_id, version=1)["review_status"], "pending")
            self.assertEqual(len(repo.get(case_id)["review_history"]), 1)
            self.assertEqual(repo.retrieve(review_status="approved")["total"], 1)
            self.assertEqual(repo.retrieve(review_status="pending")["total"], 0)
            with self.assertRaises(ValueError):
                repo.review(case_id, "rejected", expected_version=1)

    def test_tool_wrappers_respect_env_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tool_cases.json")
            with patch.dict(os.environ, {"NETTUNE_V2_CASES_PATH": path}):
                saved = save_case(title="工具案例", scenario="校园", summary="测试保存")
                case_id = saved["case"]["case_id"]
                reviewed = review_case(case_id, "approved", reviewer="tester")
                fetched = retrieve_cases(query="工具案例")
            self.assertEqual(saved["data_status"], "ok")
            self.assertEqual(reviewed["case"]["version"], 2)
            self.assertEqual(fetched["total"], 1)
            self.assertEqual(fetched["notice"], NOTICE)