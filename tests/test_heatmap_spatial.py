"""热力图空间估计新字段与降级原因测试。"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import spatial_model


def _rows(n=64, base_x=40.0, base_y=40.0, metric="rsrp"):
    rows = []
    side = 8
    for i in range(n):
        ix, iy = i % side, i // side
        rows.append({
            "ue_x": base_x + ix * 35.0,
            "ue_y": base_y + iy * 35.0,
            metric: -90.0 - (i % 10) * 2.0,  # 含 -90 ~ -108，覆盖弱覆盖阈值
        })
    return rows


def test_build_spatial_kriging_has_variance_and_meta():
    rows = _rows()
    out = spatial_model.build_spatial(rows, "rsrp")
    assert out["method"] == "kriging", out
    assert out["fallback_reason"] is None
    assert out["min_samples"] == 30
    assert out["variance_unit"] == "dBm^2"
    assert out["grid"] == {
        "x_min": 20.0, "x_max": 480.0,
        "y_min": 20.0, "y_max": 430.0, "cell_size": 20.0,
    }
    assert len(out["values"]) == len(out["variance"]) > 0
    assert [v[:2] for v in out["values"]] == [v[:2] for v in out["variance"]]


def test_build_spatial_kriging_unavailable_reason():
    with patch.object(spatial_model, "_HAS_PYKRIGE", False):
        out = spatial_model.build_spatial(_rows(), "rsrp")
    assert out["method"] == "grid_mean"
    assert out["variance"] is None
    assert out["fallback_reason"] == "kriging_unavailable"
    assert out["min_samples"] == 30


def test_build_spatial_insufficient_samples_reason():
    with patch.object(spatial_model, "_HAS_PYKRIGE", True):
        out = spatial_model.build_spatial(_rows(n=29), "rsrp")
    assert out["method"] == "grid_mean"
    assert out["fallback_reason"] == "insufficient_samples"


def test_build_spatial_fit_failed_reason():
    def _boom(*args, **kwargs):
        raise RuntimeError("fit failed")

    with patch.object(spatial_model, "_HAS_PYKRIGE", True), \
         patch.object(spatial_model, "OrdinaryKriging", side_effect=_boom):
        out = spatial_model.build_spatial(_rows(), "rsrp")
    assert out["method"] == "grid_mean"
    assert out["fallback_reason"] == "fit_failed"


def test_heatmap_uncached_kriging_fields_and_summary():
    rows = _rows()
    with patch.object(main, "filter_rows", return_value=rows):
        resp = main._get_heatmap_uncached(
            "校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00", "rsrp")
    assert resp["code"] == 0
    d = resp["data"]
    assert d["method"] == "kriging"
    assert d["fallback_reason"] is None
    assert d["min_samples"] == 30
    assert d["variance_unit"] == "dBm^2"
    assert d["variance"] and len(d["variance"]) == len(d["values"])
    assert d["grid"]["cell_size"] == 20.0
    assert d["grid"]["x_min"] == 20.0 and d["grid"]["y_max"] == 430.0
    s = d["summary"]
    assert s["weak_threshold_dbm"] == -105.0
    assert s["sampled_grid_count"] == len(d["values"])
    assert s["weak_grid_count"] == sum(1 for v in d["values"] if v[2] < -105.0)
    assert s["weak_grid_ratio"] == round(s["weak_grid_count"] / len(d["values"]), 4)


def test_heatmap_uncached_grid_mean_fields_and_summary():
    rows = _rows(n=10)
    with patch.object(main, "filter_rows", return_value=rows), \
         patch.object(spatial_model, "_HAS_PYKRIGE", False):
        resp = main._get_heatmap_uncached(
            "校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00", "rsrp")
    d = resp["data"]
    assert d["method"] == "grid_mean"
    assert d["variance"] is None
    assert d["fallback_reason"] == "kriging_unavailable"
    assert d["sample_points"] == 10
    assert len(d["values"]) > 0 and d["grid_count"] == len(d["values"])
    assert d["summary"]["sampled_grid_count"] == len(d["values"])
    assert d["summary"]["weak_threshold_dbm"] == -105.0


def test_heatmap_uncached_empty_rows_fields():
    with patch.object(main, "filter_rows", return_value=[]):
        resp = main._get_heatmap_uncached(
            "校园", "2026-01-03 09:00:00", "2026-01-03 10:00:00", "rsrp")
    d = resp["data"]
    assert d["method"] == "grid_mean"
    assert d["variance"] is None
    assert d["fallback_reason"] == "insufficient_samples"
    assert d["min_samples"] == 30
    assert d["summary"] == {
        "weak_threshold_dbm": -105.0,
        "weak_grid_count": 0,
        "weak_grid_ratio": 0.0,
        "sampled_grid_count": 0,
    }


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
        print("PASS", fn.__name__)
    print(f"全部通过 ({len(tests)})")