"""V2 P2 工具测试：query_spectrum / get_topology / get_heatmap / 版本信息。"""
import unittest
from unittest.mock import patch

import pandas as pd

from agent_v2.evidence import EvidenceManager
from agent_v2.network_tools import get_heatmap, get_topology, query_spectrum
from agent_v2.versions import VERSION_SCHEMA, _digest_data_version, collect_version_info
from agent_v2.window_validator import validate_window

A, B = "2026-01-03 09:00:00", "2026-01-03 10:00:00"


def spec_frame():
    rows = []
    for i, ts in enumerate(["2026-01-03 09:00:00", "2026-01-03 09:01:00"]):
        for b, lo, power, occ in (
            ("band-0", 3300, -100.0, 60.0),
            ("band-1", 3310, -80.0, 85.0),
        ):
            rows.append({
                "timestamp": pd.Timestamp(ts), "observation_id": "AP-01",
                "band_id": b, "lower_mhz": lo, "upper_mhz": lo + 10,
                "power_dbm": power - i, "occupancy_pct": occ + i,
                "network_status": "normal", "scenario": "校园",
            })
    return pd.DataFrame(rows)


class TestQuerySpectrum(unittest.TestCase):
    def setUp(self):
        self.frame = spec_frame()
        self.fake_spec = {
            "df": object(),
            "min_ts": pd.Timestamp("2026-01-01 00:00:00"),
            "max_ts": pd.Timestamp("2026-01-07 23:59:00"),
            "bands": [
                {"band_id": "band-0", "lower_mhz": 3300, "upper_mhz": 3310},
                {"band_id": "band-1", "lower_mhz": 3310, "upper_mhz": 3320},
            ],
            "by_ap": {"AP-01": object()},
        }

    def test_query_returns_stats_and_window_fields(self):
        with patch("main._SPEC", self.fake_spec), \
             patch("main.spectrum_window", return_value=self.frame), \
             patch("main._spec_verdict", return_value={
                 "available": True, "weak": False, "cong": True,
                 "max_power_bands": 1, "max_occ_bands": 1, "min_bands": 5}):
            r = query_spectrum("校园", A, B, ap_id="AP-01")
        self.assertEqual(r["data_status"], "ok")
        self.assertEqual(r["effective_window"], {"start": A, "end": B})
        self.assertEqual(r["query_ref"]["start_time"], A)
        self.assertEqual(r["scope"]["samples"], 4)
        self.assertEqual(r["statistics"]["power_dbm"]["mean"], -90.5)
        self.assertEqual(r["threshold_counts"]["weak_power_samples"], 2)
        self.assertEqual(r["threshold_counts"]["congestion_occupancy_samples"], 2)
        self.assertEqual(len(r["bands"]), 2)
        self.assertEqual(r["weak_bands"], ["band-0"])
        self.assertEqual(r["congestion_bands"], ["band-1"])
        self.assertEqual(r["per_ap"][0]["verdict"]["cong"], True)

    def test_query_band_filter_and_invalid_band(self):
        with patch("main._SPEC", self.fake_spec), \
             patch("main.spectrum_window", return_value=self.frame):
            r = query_spectrum("校园", A, B, ap_id="AP-01", band_id="band-1")
            self.assertEqual(r["scope"]["samples"], 2)
            self.assertEqual(r["query_ref"]["band_id"], "band-1")
            with self.assertRaises(ValueError):
                query_spectrum("校园", A, B, band_id="band-99")

    def test_query_no_spectrum_loaded(self):
        with patch("main._SPEC", {"df": None}):
            r = query_spectrum("校园", A, B)
        self.assertEqual(r["data_status"], "no_data")
        self.assertIn("未加载", r["range_notice"])


class TestNetworkTools(unittest.TestCase):
    def setUp(self):
        self.range = {"start": "2026-01-01 00:00:00", "end": "2026-01-30 23:59:00"}
        self.rows = [
            {"ap_id": "AP-01", "user_id": "UE-01"},
            {"ap_id": "AP-01", "user_id": "UE-02"},
            {"ap_id": "AP-02", "user_id": "UE-02"},
        ]

    def test_topology_returns_nodes_links_and_window(self):
        with patch("main._network_data_range", return_value=self.range), \
             patch("main.filter_rows", return_value=self.rows):
            r = get_topology("校园", A, B)
        self.assertEqual(r["data_status"], "ok")
        self.assertEqual(r["effective_window"], {"start": A, "end": B})
        self.assertEqual(r["detail"]["ap_count"], 2)
        self.assertEqual(r["detail"]["ue_count"], 2)
        self.assertEqual(r["detail"]["link_count"], 3)
        self.assertEqual(len(r["nodes"]), 4)
        self.assertEqual(r["links"][0], {"source": "AP-01", "target": "UE-01"})

    def test_topology_empty_returns_no_data(self):
        with patch("main._network_data_range", return_value=self.range), \
             patch("main.filter_rows", return_value=[]):
            r = get_topology("校园", A, B, ap_id="AP-03")
        self.assertEqual(r["data_status"], "no_data")
        self.assertEqual(r["links"], [])

    def test_heatmap_summary_and_validation(self):
        fake = {"code": 0, "data": {
            "metric": "rsrp", "method": "grid_mean", "grid_count": 3,
            "sample_points": 12, "variance": None,
            "values": [[10, 10, -90], [30, 10, -110], [50, 10, -100]],
        }}
        with patch("main._network_data_range", return_value=self.range), \
             patch("main._get_heatmap_uncached", return_value=fake):
            r = get_heatmap("校园", A, B, metric="rsrp")
        self.assertEqual(r["data_status"], "ok")
        self.assertEqual(r["grid_count"], 3)
        self.assertEqual(r["value_stats"]["min"], -110.0)
        self.assertEqual(r["value_stats"]["max"], -90.0)
        self.assertEqual(r["value_stats"]["mean"], -100.0)
        self.assertEqual(r["lowest_cells"][0], {"x": 30, "y": 10, "value": -110})
        self.assertEqual(r["highest_cells"][0], {"x": 10, "y": 10, "value": -90})
        self.assertEqual(r["query_ref"]["metric"], "rsrp")
        with self.assertRaises(ValueError):
            get_heatmap("校园", A, B, metric="bad")
        with self.assertRaises(ValueError):
            get_heatmap("校园", "2026-01-01 00:00:00", "2026-01-03 00:00:00")


class TestVersionsAndWindow(unittest.TestCase):
    def test_version_info_and_digest(self):
        info = collect_version_info()
        self.assertEqual(info["schema"], VERSION_SCHEMA)
        for key in ("data_version", "config_version", "config_revision", "data_source",
                    "criteria_version", "stats_version", "rank_version", "impact_version",
                    "spectrum_version", "topology_version", "heatmap_version", "case_schema"):
            self.assertIn(key, info)
        self.assertEqual(_digest_data_version((1.0, 2.0, 0)), _digest_data_version((1.0, 2.0, 0)))
        self.assertNotEqual(_digest_data_version((1.0, 2.0, 0)), _digest_data_version((1.0, 3.0, 0)))

    def test_evidence_contains_versions(self):
        record = EvidenceManager().add_tool_result(
            1, "query_spectrum", {"scenario": "校园"},
            {"status": "success", "data": {"reply": "ok"}},
        )
        self.assertEqual(record["versions"]["schema"], VERSION_SCHEMA)
        self.assertIn("data_version", record["versions"])

    def test_spectrum_window_validation_passes(self):
        check = {"ok": True, "valid_evidence": ["E001"], "cited_evidence": ["E001"],
                 "violations": []}
        item = {
            "evidence_id": "E001", "tool_name": "query_spectrum", "status": "success",
            "arguments": {"scenario": "校园", "win_start": A, "win_end": B},
            "data": {
                "reply": "ok", "data_status": "ok",
                "query_ref": {"scenario": "校园", "start_time": A, "end_time": B},
                "effective_window": {"start": A, "end": B},
                "data_range": {"start": "2026-01-01 00:00:00", "end": "2026-01-07 23:59:00"},
                "range_notice": "",
            },
        }
        result = validate_window(check, "依据 E001。", [item], "查询频谱",
                                 {"win_start": A, "win_end": B})
        self.assertTrue(result["ok"])
        self.assertEqual(result["window"]["status"], "passed")
        self.assertEqual(result["window"]["checks"][0]["status"], "matched")


if __name__ == "__main__":
    unittest.main()