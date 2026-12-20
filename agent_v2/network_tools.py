"""V2 P2 网络状态分析工具：频谱查询、拓扑摘要、热力摘要。

三个工具统一返回 V2 窗口字段（query_ref / effective_window / data_range /
data_status / range_notice），并带方法版本，供编排器证据链和回答校验使用。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

SPECTRUM_VERSION = "spectrum-v1"
TOPOLOGY_VERSION = "topology-v1"
HEATMAP_VERSION = "heatmap-v1"

HEATMAP_METRICS = ("rsrp", "sinr", "throughput", "latency", "prb_usage")
HEATMAP_UNITS = {
    "rsrp": "dBm",
    "sinr": "dB",
    "throughput": "Mbps",
    "latency": "ms",
    "prb_usage": "%",
}


def _parse_time(value: str, label: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        raise ValueError(f"{label} 格式应为 YYYY-MM-DD HH:MM:SS，收到 {value!r}") from None


def _resolve_window(main, scenario: str, win_start: str | None,
                    win_end: str | None) -> tuple[str, str]:
    if scenario not in getattr(main, "VALID_SCENARIOS", ("校园", "商场", "体育馆")):
        raise ValueError(f"scenario 仅支持 {'/'.join(main.VALID_SCENARIOS)}")
    if not win_start or not win_end:
        default_start, default_end = main._default_window(scenario)
        win_start = win_start or default_start
        win_end = win_end or default_end
    start_dt = _parse_time(win_start, "win_start")
    end_dt = _parse_time(win_end, "win_end")
    if start_dt > end_dt:
        raise ValueError("开始时间不能晚于结束时间")
    return win_start, win_end


def _network_window(main, scenario: str, win_start: str | None,
                    win_end: str | None) -> dict[str, Any]:
    start, end = _resolve_window(main, scenario, win_start, win_end)
    data_range = main._network_data_range()
    eff_start, eff_end, clipped, outside = main._window_against_range(start, end, data_range)
    notices: list[str] = []
    if outside:
        notices.append(f"查询窗口超出网络数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif clipped:
        notices.append(f"查询窗口已裁剪为 {eff_start} ~ {eff_end}")
    return {
        "win_start": start, "win_end": end, "data_range": data_range,
        "effective_window": None if outside else {"start": eff_start, "end": eff_end},
        "clipped": clipped, "outside": outside, "range_notice": "；".join(notices),
    }


# ---------------- 频谱查询 ----------------
def _numeric_stats(series) -> dict[str, Any]:
    s = series.dropna()
    if s.empty:
        return {
            "sample_count": 0, "valid_count": 0, "mean": None, "median": None,
            "p50": None, "p90": None, "p95": None, "min": None, "max": None,
        }
    return {
        "sample_count": int(len(series)),
        "valid_count": int(len(s)),
        "mean": round(float(s.mean()), 4),
        "median": round(float(s.quantile(0.5)), 4),
        "p50": round(float(s.quantile(0.5)), 4),
        "p90": round(float(s.quantile(0.9)), 4),
        "p95": round(float(s.quantile(0.95)), 4),
        "min": round(float(s.min()), 4),
        "max": round(float(s.max()), 4),
    }


def query_spectrum(
    scenario: str,
    win_start: str | None = None,
    win_end: str | None = None,
    ap_id: str | None = None,
    band_id: str | None = None,
) -> dict[str, Any]:
    """查询原始频谱：统计功率/占用率，按频段汇总，并给出 AP 频谱维度判定。"""
    import main as _main
    import pandas as _pd

    scenario_ok = scenario in getattr(_main, "VALID_SCENARIOS", ("校园", "商场", "体育馆"))
    if not scenario_ok:
        raise ValueError(f"scenario 仅支持 {'/'.join(_main.VALID_SCENARIOS)}")
    start, end = _resolve_window(_main, scenario, win_start, win_end)

    ap_filter = None
    if ap_id:
        ap_filter = _main._normalize_ap(ap_id)
        if not isinstance(ap_filter, str) or not re.fullmatch(r"AP-\d{2}", ap_filter):
            raise ValueError(f"ap_id 格式应为 AP-xx，收到 {ap_id!r}")

    bands_meta = list(_main._SPEC.get("bands") or [])
    band_ids = {str(b.get("band_id")) for b in bands_meta}
    band_filter = None
    if band_id:
        band_filter = str(band_id).strip()
        if band_filter not in band_ids:
            raise ValueError(
                f"band_id 不存在：{band_filter}；可选范围 band-0 ~ band-{len(band_ids) - 1}")

    query_ref = {
        "scenario": scenario, "start_time": start, "end_time": end,
        "ap_id": ap_filter, "band_id": band_filter,
    }
    scope = {
        "scenario": scenario, "ap_id": ap_filter, "band_id": band_filter,
        "window": {"start": start, "end": end},
    }
    method = {
        "name": "频谱原始采样统计",
        "version": SPECTRUM_VERSION,
        "notes": [
            "功率与占用率按查询窗口内全部频谱行直接统计，缺失值不补 0",
            "越阈口径与预测预警一致：功率低于 ALERT_WEAK_POWER_DBM，占用率高于 ALERT_CONGESTION_OCC_PCT",
            "有效窗口采用闭区间（含结束分钟）",
        ],
    }

    spec = getattr(_main, "_SPEC", {}) or {}
    if spec.get("df") is None or spec.get("max_ts") is None or spec.get("min_ts") is None:
        return {
            "reply": "频谱数据未加载，暂无法查询频谱统计。",
            "intent": "query_spectrum",
            "query_ref": query_ref,
            "effective_window": None,
            "data_range": None,
            "data_status": "no_data",
            "range_notice": "频谱数据未加载",
            "scope": scope,
            "method": method,
        }

    data_range = {
        "start": spec["min_ts"].strftime("%Y-%m-%d %H:%M:%S"),
        "end": spec["max_ts"].strftime("%Y-%m-%d %H:%M:%S"),
    }
    eff_start, eff_end, clipped, outside = _main._window_against_range(start, end, data_range)
    notices: list[str] = []
    if outside:
        notices.append(f"查询窗口超出频谱数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif clipped:
        notices.append(f"查询窗口已裁剪为 {eff_start} ~ {eff_end}")

    by_ap = spec.get("by_ap") or {}
    if ap_filter and ap_filter not in by_ap:
        return {
            "reply": f"频谱数据中没有 {ap_filter} 的记录。",
            "intent": "query_spectrum",
            "query_ref": query_ref,
            "effective_window": None if outside else {"start": eff_start, "end": eff_end},
            "data_range": data_range,
            "data_status": "no_data",
            "range_notice": "；".join([*notices, f"频谱数据不包含 {ap_filter}"]),
            "scope": scope,
            "method": method,
        }

    frames = []
    target_aps = [ap_filter] if ap_filter else sorted(str(a) for a in by_ap.keys())
    if not outside and eff_start and eff_end:
        for ap in target_aps:
            part = _main.spectrum_window(ap, eff_start, eff_end, inclusive_end=True)
            if part is None or part.empty:
                continue
            if "scenario" in part.columns:
                part = part[part["scenario"].astype(str) == scenario]
            if part.empty:
                continue
            frames.append(part)

    if not frames:
        return {
            "reply": f"{ap_filter or scenario} 在 {start} ~ {end} 没有频谱采样。",
            "intent": "query_spectrum",
            "query_ref": query_ref,
            "effective_window": None if outside else {"start": eff_start, "end": eff_end},
            "data_range": data_range,
            "data_status": "no_data",
            "range_notice": "；".join(notices + ["查询窗口内没有有效频谱采样"]),
            "scope": {**scope, "samples": 0},
            "method": method,
        }

    frame = _pd.concat(frames, ignore_index=True)
    if band_filter:
        frame = frame[frame["band_id"].astype(str) == band_filter]
        if frame.empty:
            return {
                "reply": f"{ap_filter or scenario} 在 {start} ~ {end} 的 {band_filter} 没有频谱采样。",
                "intent": "query_spectrum",
                "query_ref": query_ref,
                "effective_window": {"start": eff_start, "end": eff_end},
                "data_range": data_range,
                "data_status": "no_data",
                "range_notice": "；".join(notices + ["该频段窗口内没有有效频谱采样"]),
                "scope": {**scope, "samples": 0},
                "method": method,
            }

    weak_thr = float(getattr(_main, "ALERT_WEAK_POWER_DBM", -95.0))
    occ_thr = float(getattr(_main, "ALERT_CONGESTION_OCC_PCT", 80.0))
    all_band_count = len(bands_meta) or int(frame["band_id"].nunique())
    min_bands = int(_main._min_crossing_bands(all_band_count))
    min_minutes = int(getattr(_main, "ALERT_MIN_CROSSING_MINUTES", 3))

    power_stats = _numeric_stats(_pd.to_numeric(frame["power_dbm"], errors="coerce"))
    occ_stats = _numeric_stats(_pd.to_numeric(frame["occupancy_pct"], errors="coerce"))
    weak_samples = int((frame["power_dbm"] < weak_thr).sum())
    congestion_samples = int((frame["occupancy_pct"] > occ_thr).sum())

    work = frame.assign(
        _weak=(frame["power_dbm"] < weak_thr).astype(int),
        _cong=(frame["occupancy_pct"] > occ_thr).astype(int),
    )
    grouped = work.groupby(
        ["band_id", "lower_mhz", "upper_mhz"], as_index=False, sort=True
    ).agg(
        sample_count=("power_dbm", "size"),
        power_mean=("power_dbm", "mean"),
        power_min=("power_dbm", "min"),
        power_max=("power_dbm", "max"),
        occupancy_mean=("occupancy_pct", "mean"),
        occupancy_max=("occupancy_pct", "max"),
        weak_samples=("_weak", "sum"),
        congestion_samples=("_cong", "sum"),
    ).sort_values(["lower_mhz", "band_id"], kind="stable")
    bands = []
    for row in grouped.to_dict("records"):
        bands.append({
            "band_id": str(row["band_id"]),
            "lower_mhz": float(row["lower_mhz"]),
            "upper_mhz": float(row["upper_mhz"]),
            "sample_count": int(row["sample_count"]),
            "power_mean": round(float(row["power_mean"]), 4),
            "power_min": round(float(row["power_min"]), 4),
            "power_max": round(float(row["power_max"]), 4),
            "occupancy_mean": round(float(row["occupancy_mean"]), 4),
            "occupancy_max": round(float(row["occupancy_max"]), 4),
            "weak_samples": int(row["weak_samples"]),
            "congestion_samples": int(row["congestion_samples"]),
        })

    per_ap = []
    for ap, part in frame.groupby("observation_id", sort=True):
        item = {
            "ap_id": str(ap),
            "sample_count": int(len(part)),
            "minute_count": int(part["timestamp"].nunique()),
            "power_mean": round(float(part["power_dbm"].mean()), 4),
            "occupancy_mean": round(float(part["occupancy_pct"].mean()), 4),
            "weak_samples": int((part["power_dbm"] < weak_thr).sum()),
            "congestion_samples": int((part["occupancy_pct"] > occ_thr).sum()),
        }
        verdict = _main._spec_verdict(str(ap), eff_start, eff_end)
        item["verdict"] = {
            key: verdict.get(key) for key in (
                "available", "weak", "cong", "max_power_bands",
                "max_occ_bands", "min_bands")
        }
        per_ap.append(item)

    weakest_band = min(bands, key=lambda b: b["power_mean"]) if bands else None
    busiest_band = max(bands, key=lambda b: b["occupancy_mean"]) if bands else None
    scope_out = {
        **scope,
        "samples": int(len(frame)),
        "minute_count": int(frame["timestamp"].nunique()),
        "ap_count": int(frame["observation_id"].nunique()),
        "band_count": int(frame["band_id"].nunique()),
    }
    reply = (
        f"{ap_filter or scenario} 在 {start} ~ {end}（实际 {eff_start} ~ {eff_end}）"
        f"共 {len(frame)} 条频谱采样：功率均值 {power_stats['mean']} dBm、"
        f"占用率均值 {occ_stats['mean']}%；功率低于 {weak_thr} dBm 共 {weak_samples} 条，"
        f"占用率高于 {occ_thr}% 共 {congestion_samples} 条。"
        + (f" 功率最低频段为 {weakest_band['band_id']}（均值 {weakest_band['power_mean']} dBm）；"
           if weakest_band else "")
        + (f" 占用率最高频段为 {busiest_band['band_id']}（均值 {busiest_band['occupancy_mean']}%）。"
           if busiest_band else "")
    )
    return {
        "reply": reply,
        "intent": "query_spectrum",
        "query_ref": query_ref,
        "effective_window": {"start": eff_start, "end": eff_end},
        "data_range": data_range,
        "data_status": "ok",
        "range_notice": "；".join(notices),
        "scope": scope_out,
        "thresholds": {
            "weak_power_dbm": weak_thr,
            "congestion_occupancy_pct": occ_thr,
            "min_crossing_bands": min_bands,
            "min_crossing_minutes": min_minutes,
        },
        "statistics": {"power_dbm": power_stats, "occupancy_pct": occ_stats},
        "threshold_counts": {
            "weak_power_samples": weak_samples,
            "congestion_occupancy_samples": congestion_samples,
        },
        "bands": bands,
        "weak_bands": [b["band_id"] for b in bands if b["weak_samples"] > 0],
        "congestion_bands": [b["band_id"] for b in bands if b["congestion_samples"] > 0],
        "per_ap": per_ap,
        "method": method,
    }


# ---------------- 拓扑摘要 ----------------
def get_topology(
    scenario: str,
    win_start: str | None = None,
    win_end: str | None = None,
    ap_id: str | None = None,
) -> dict[str, Any]:
    """返回 AP-UE 连接关系摘要（默认应用当前仿真配置，与 V1 拓扑口径一致）。"""
    import main as _main

    window = _network_window(_main, scenario, win_start, win_end)
    ap_filter = None
    if ap_id:
        ap_filter = _main._normalize_ap(ap_id)
        if not isinstance(ap_filter, str) or not re.fullmatch(r"AP-\d{2}", ap_filter):
            raise ValueError(f"ap_id 格式应为 AP-xx，收到 {ap_id!r}")

    eff = window["effective_window"]
    rows = []
    if not window["outside"] and eff:
        rows = _main.filter_rows(
            scenario, eff["start"], eff["end"],
            ap_id=ap_filter, apply_sim=True,
        )

    query_ref = {
        "scenario": scenario, "start_time": window["win_start"],
        "end_time": window["win_end"], "ap_id": ap_filter,
    }
    method = {
        "name": "AP-UE 连接关系去重统计",
        "version": TOPOLOGY_VERSION,
        "notes": ["按窗口内实际采样行去重生成连接；默认应用当前仿真配置（apply_sim=True）"],
    }
    if not rows:
        return {
            "reply": f"{ap_filter or scenario} 在 {window['win_start']} ~ {window['win_end']} 没有可用采样，无法生成拓扑。",
            "intent": "get_topology",
            "query_ref": query_ref,
            "effective_window": eff,
            "data_range": window["data_range"],
            "data_status": "no_data",
            "range_notice": window["range_notice"] or "窗口内没有网络采样",
            "scope": {"scenario": scenario, "ap_id": ap_filter, "samples": 0},
            "nodes": [], "links": [], "detail": {"node_count": 0, "link_count": 0},
            "method": method,
        }

    ap_set = sorted({str(r["ap_id"]) for r in rows})
    ue_set = sorted({str(r["user_id"]) for r in rows})
    links, seen = [], set()
    ue_per_ap: dict[str, set[str]] = {ap: set() for ap in ap_set}
    for row in rows:
        ap, ue = str(row["ap_id"]), str(row["user_id"])
        key = (ap, ue)
        if key not in seen:
            seen.add(key)
            links.append({"source": ap, "target": ue})
            ue_per_ap.setdefault(ap, set()).add(ue)
    links.sort(key=lambda x: (x["source"], x["target"]))
    nodes = [{"id": ap, "category": "AP"} for ap in ap_set] + [
        {"id": ue, "category": "UE"} for ue in ue_set
    ]
    per_ap = [
        {"ap_id": ap, "ue_count": len(ue_per_ap.get(ap, set())),
         "ue_ids": sorted(ue_per_ap.get(ap, set()))}
        for ap in ap_set
    ]
    reply = (
        f"{ap_filter or scenario} 在 {window['win_start']} ~ {window['win_end']}"
        f"（实际 {eff['start']} ~ {eff['end']}）共有 {len(ap_set)} 个 AP、"
        f"{len(ue_set)} 个 UE、{len(links)} 条连接。"
    )
    return {
        "reply": reply,
        "intent": "get_topology",
        "query_ref": query_ref,
        "effective_window": eff,
        "data_range": window["data_range"],
        "data_status": "ok",
        "range_notice": window["range_notice"],
        "scope": {"scenario": scenario, "ap_id": ap_filter, "samples": len(rows)},
        "nodes": nodes,
        "links": links,
        "detail": {
            "scenario": scenario, "ap_id": ap_filter,
            "ap_count": len(ap_set), "ue_count": len(ue_set),
            "node_count": len(nodes), "link_count": len(links),
            "per_ap": per_ap,
        },
        "method": method,
    }


# ---------------- 热力摘要 ----------------
def _values_stats(values: list[list[float]]) -> dict[str, Any]:
    nums = sorted(float(v[2]) for v in values if len(v) >= 3 and v[2] is not None)
    if not nums:
        return {"grid_count": 0, "min": None, "max": None, "mean": None, "median": None}
    n = len(nums)
    mid = n // 2
    median = nums[mid] if n % 2 else (nums[mid - 1] + nums[mid]) / 2.0
    return {
        "grid_count": n,
        "min": round(nums[0], 4),
        "max": round(nums[-1], 4),
        "mean": round(sum(nums) / n, 4),
        "median": round(median, 4),
    }


def get_heatmap(
    scenario: str,
    win_start: str | None = None,
    win_end: str | None = None,
    metric: str = "rsrp",
) -> dict[str, Any]:
    """返回热力图网格摘要（不返回整张 ECharts option，控制证据体积）。"""
    import main as _main

    if metric not in HEATMAP_METRICS:
        raise ValueError(f"metric 仅支持 {'/'.join(HEATMAP_METRICS)}（收到 {metric}）")
    window = _network_window(_main, scenario, win_start, win_end)
    start_dt = _parse_time(window["win_start"], "win_start")
    end_dt = _parse_time(window["win_end"], "win_end")
    if (end_dt - start_dt).total_seconds() > 24 * 3600:
        raise ValueError("热力图窗口最长 24 小时，请缩短窗口后重试")

    query_ref = {
        "scenario": scenario, "start_time": window["win_start"],
        "end_time": window["win_end"], "metric": metric,
    }
    unit = HEATMAP_UNITS[metric]
    method = {
        "name": "网格均值/Kriging 空间估计",
        "version": HEATMAP_VERSION,
        "unit": unit,
        "notes": [
            "复用主后端的 /api/data/heatmap 非缓存计算，保证与前端热力图同口径",
            "返回网格统计与最高/最低网格摘要，不返回完整网格矩阵",
        ],
    }
    eff = window["effective_window"]
    if window["outside"] or not eff:
        return {
            "reply": f"{scenario} 在 {window['win_start']} ~ {window['win_end']} 超出网络数据支持范围，无法生成热力图。",
            "intent": "get_heatmap",
            "query_ref": query_ref,
            "effective_window": None,
            "data_range": window["data_range"],
            "data_status": "no_data",
            "range_notice": window["range_notice"],
            "scope": {"scenario": scenario, "metric": metric, "samples": 0},
            "method": method,
        }

    raw = _main._get_heatmap_uncached(scenario, eff["start"], eff["end"], metric)
    payload = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(payload, dict) or raw.get("code") != 0:
        raise ValueError("热力图计算失败")
    values = payload.get("values") or []
    if not values:
        return {
            "reply": f"{scenario} 在 {eff['start']} ~ {eff['end']} 没有可用于热力图的采样。",
            "intent": "get_heatmap",
            "query_ref": query_ref,
            "effective_window": eff,
            "data_range": window["data_range"],
            "data_status": "no_data",
            "range_notice": window["range_notice"] or "窗口内没有有效采样",
            "scope": {"scenario": scenario, "metric": metric, "samples": 0},
            "method": method,
        }

    stats = _values_stats(values)
    ordered = sorted(values, key=lambda v: (float(v[2]), float(v[0]), float(v[1])))
    lowest = [{"x": v[0], "y": v[1], "value": v[2]} for v in ordered[:5]]
    highest = [{"x": v[0], "y": v[1], "value": v[2]} for v in reversed(ordered[-5:])]
    reply = (
        f"{scenario} 在 {eff['start']} ~ {eff['end']} 的 {metric} 热力图（{payload.get('method')}）"
        f"共 {stats['grid_count']} 个网格，均值 {stats['mean']} {unit}，"
        f"最低 {stats['min']} {unit}，最高 {stats['max']} {unit}。"
    )
    return {
        "reply": reply,
        "intent": "get_heatmap",
        "query_ref": query_ref,
        "effective_window": eff,
        "data_range": window["data_range"],
        "data_status": "ok",
        "range_notice": window["range_notice"],
        "scope": {
            "scenario": scenario, "metric": metric,
            "samples": int(payload.get("sample_points") or 0),
        },
        "metric": metric,
        "unit": unit,
        "method_name": payload.get("method"),
        "fallback_reason": payload.get("fallback_reason"),
        "variance_unit": payload.get("variance_unit"),
        "grid": payload.get("grid"),
        "summary": payload.get("summary"),
        "grid_count": stats["grid_count"],
        "sample_points": int(payload.get("sample_points") or 0),
        "value_stats": stats,
        "lowest_cells": lowest,
        "highest_cells": highest,
        "method": method,
    }