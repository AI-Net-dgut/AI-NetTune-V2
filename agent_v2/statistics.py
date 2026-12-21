"""V2 统计方法管理：均值、中位数、分位数与历史时段对比。

口径说明：
- 统计对象是网络表采样行，缺失/非法值不补 0，只从有效样本中计算；
- 分位数使用线性插值（与 numpy/pandas 默认线性分位数口径一致）；
- 历史基准窗口默认取当前窗口之前紧邻的等长窗口，也可显式传入 baseline_start / baseline_end；
- 所有返回都带上方法、分位数口径、样本数和窗口信息，供证据链与回答校验复核。
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

STATS_VERSION = "stats-v1"
QUANTILE_METHOD = "linear"
DEFAULT_METRICS = ("rsrp", "sinr", "throughput", "latency", "packet_loss", "prb_usage")
METRIC_UNITS: dict[str, str] = {
    "rsrp": "dBm",
    "sinr": "dB",
    "throughput": "Mbps",
    "latency": "ms",
    "packet_loss": "%",
    "prb_usage": "%",
}


def _finite(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _quantile(values: list[float], q: float) -> float | None:
    """线性插值分位数；输入为空返回 None。"""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def compute_metric_stats(rows: list[dict[str, Any]], metric: str) -> dict[str, Any]:
    """对单指标计算均值、中位数和常用分位数；缺失值保留为 None。"""
    values = [v for v in (_finite(row.get(metric)) for row in rows) if v is not None]
    if not values:
        return {
            "metric": metric,
            "unit": METRIC_UNITS.get(metric),
            "sample_count": len(rows),
            "valid_count": 0,
            "missing_count": len(rows),
            "mean": None,
            "median": None,
            "p50": None,
            "p90": None,
            "p95": None,
            "min": None,
            "max": None,
        }
    mean = sum(values) / len(values)
    median = _quantile(values, 0.5)
    return {
        "metric": metric,
        "unit": METRIC_UNITS.get(metric),
        "sample_count": len(rows),
        "valid_count": len(values),
        "missing_count": len(rows) - len(values),
        "mean": round(mean, 4),
        "median": None if median is None else round(median, 4),
        "p50": None if median is None else round(median, 4),
        "p90": round(_quantile(values, 0.9), 4),
        "p95": round(_quantile(values, 0.95), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def _parse_time(value: str, label: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        raise ValueError(f"{label} 格式应为 YYYY-MM-DD HH:MM:SS，收到 {value!r}") from None


def _parse_window(start: str | None, end: str | None, label: str) -> tuple[str, str]:
    if not start or not end:
        raise ValueError(f"{label} 需要同时提供开始和结束时间")
    start_dt = _parse_time(start, f"{label}.start")
    end_dt = _parse_time(end, f"{label}.end")
    if start_dt > end_dt:
        raise ValueError(f"{label} 开始时间不能晚于结束时间")
    return start, end


def _window_stats(rows: list[dict[str, Any]], metrics: list[str]) -> dict[str, Any]:
    return {metric: compute_metric_stats(rows, metric) for metric in metrics}


def _compare_stats(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    cur_mean, base_mean = current.get("mean"), baseline.get("mean")
    cur_median, base_median = current.get("median"), baseline.get("median")
    cur_p95, base_p95 = current.get("p95"), baseline.get("p95")
    mean_delta = None if cur_mean is None or base_mean is None else round(cur_mean - base_mean, 4)
    median_delta = None if cur_median is None or base_median is None else round(cur_median - base_median, 4)
    p95_delta = None if cur_p95 is None or base_p95 is None else round(cur_p95 - base_p95, 4)
    mean_change_pct = None
    if mean_delta is not None and base_mean not in (None, 0):
        mean_change_pct = round(mean_delta / abs(base_mean) * 100.0, 2)
    return {
        "mean_delta": mean_delta,
        "median_delta": median_delta,
        "p95_delta": p95_delta,
        "mean_change_pct": mean_change_pct,
    }


def compare_windows(
    scenario: str,
    win_start: str | None = None,
    win_end: str | None = None,
    baseline_start: str | None = None,
    baseline_end: str | None = None,
    ap_id: str | None = None,
    user_id: str | None = None,
    metric: str | None = None,
) -> dict[str, Any]:
    """计算当前窗口统计，并与历史基准窗口对比（方法：均值/中位数/分位数）。"""
    import main as _main

    if scenario not in getattr(_main, "VALID_SCENARIOS", ("校园", "商场", "体育馆")):
        raise ValueError(f"scenario 仅支持 {'/'.join(_main.VALID_SCENARIOS)}")
    metrics = list(DEFAULT_METRICS) if not metric else [metric]
    unknown = [m for m in metrics if m not in METRIC_UNITS]
    if unknown:
        raise ValueError(f"不支持的指标：{unknown}；可选值：{', '.join(DEFAULT_METRICS)}")

    if not win_start or not win_end:
        default_start, default_end = _main._default_window(scenario)
        win_start = win_start or default_start
        win_end = win_end or default_end
    win_start, win_end = _parse_window(win_start, win_end, "当前窗口")

    inferred_baseline = False
    if bool(baseline_start) != bool(baseline_end):
        raise ValueError("baseline_start 和 baseline_end 必须同时提供或同时省略")
    if not baseline_start and not baseline_end:
        current_start = _parse_time(win_start, "当前窗口.start")
        current_end = _parse_time(win_end, "当前窗口.end")
        duration = current_end - current_start
        baseline_end_dt = current_start - timedelta(seconds=1)
        baseline_start_dt = baseline_end_dt - duration
        baseline_start = baseline_start_dt.strftime("%Y-%m-%d %H:%M:%S")
        baseline_end = baseline_end_dt.strftime("%Y-%m-%d %H:%M:%S")
        inferred_baseline = True
    else:
        baseline_start, baseline_end = _parse_window(baseline_start, baseline_end, "基准窗口")

    ap_filter = _main._normalize_ap(ap_id) if ap_id else None
    user_filter = _main._normalize_ue(user_id) if user_id else None
    data_range = _main._network_data_range()

    cur_eff_start, cur_eff_end, cur_clipped, cur_outside = _main._window_against_range(
        win_start, win_end, data_range)
    base_eff_start, base_eff_end, base_clipped, base_outside = _main._window_against_range(
        baseline_start, baseline_end, data_range)

    cur_rows = [] if cur_outside else _main.filter_rows(
        scenario, cur_eff_start, cur_eff_end, ap_id=ap_filter, user_id=user_filter)
    base_rows = [] if base_outside else _main.filter_rows(
        scenario, base_eff_start, base_eff_end, ap_id=ap_filter, user_id=user_filter)

    current_stats = _window_stats(cur_rows, metrics)
    baseline_stats = _window_stats(base_rows, metrics)
    comparison = {
        m: _compare_stats(current_stats[m], baseline_stats[m]) for m in metrics
    }
    # 行存在不等于指标有效：只有当前窗口和基准窗口同一个指标都至少有一个有效值，
    # 才能形成可比较的统计结论；否则必须如实标为 insufficient_data。
    comparable_metrics = [
        m for m in metrics
        if current_stats[m]["valid_count"] > 0 and baseline_stats[m]["valid_count"] > 0
    ]

    if cur_rows and base_rows and comparable_metrics:
        data_status = "ok"
    elif not cur_rows and not base_rows:
        data_status = "no_data"
    else:
        data_status = "insufficient_data"

    notices: list[str] = []
    data_scenarios = tuple(getattr(_main, "_DATA_SCENARIOS", ()) or ())
    if not cur_rows and not base_rows and data_scenarios and scenario not in data_scenarios:
        notices.append(
            f"场景「{scenario}」当前没有采样数据；数据集实际覆盖：{'、'.join(data_scenarios)}")
    if cur_outside:
        notices.append(f"当前窗口超出网络数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif cur_clipped:
        notices.append(f"当前窗口已裁剪为 {cur_eff_start} ~ {cur_eff_end}")
    if base_outside:
        notices.append(f"基准窗口超出网络数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif base_clipped:
        notices.append(f"基准窗口已裁剪为 {base_eff_start} ~ {base_eff_end}")
    if inferred_baseline:
        notices.append("基准窗口未提供，按当前窗口之前紧邻的等长时段推断")
    if data_status != "ok":
        if cur_rows and base_rows and not comparable_metrics:
            notices.append("所选指标在当前窗口或基准窗口缺少有效值，无法形成对比结论")
        else:
            notices.append("当前窗口或基准窗口缺少有效采样，对比结果只能作为不完整参考")

    if cur_rows and comparable_metrics:
        sample_metric = comparable_metrics[0]
        stats = current_stats[sample_metric]
        mean_text = "无有效值" if stats["mean"] is None else f"{stats['mean']} {stats['unit']}"
        median_text = "无有效值" if stats["median"] is None else f"{stats['median']} {stats['unit']}"
        reply = (f"{ap_filter or (user_filter or scenario)} 当前窗口共 {len(cur_rows)} 条采样，"
                 f"{sample_metric} 均值 {mean_text}、中位数 {median_text}；"
                 f"基准窗口共 {len(base_rows)} 条采样。")
    elif cur_rows and base_rows:
        reply = (f"{scenario} 当前窗口 {win_start} ~ {win_end} 与基准窗口均共有采样，"
                 f"但所选指标缺少有效值，无法完成对比。")
    else:
        reply = f"{scenario} 当前窗口 {win_start} ~ {win_end} 没有有效采样，无法计算统计量。"

    return {
        "reply": reply,
        "intent": "compare_windows",
        "query_ref": {
            "scenario": scenario,
            "start_time": win_start,
            "end_time": win_end,
            "baseline_start": baseline_start,
            "baseline_end": baseline_end,
            "ap_id": ap_filter,
            "user_id": user_filter,
        },
        "effective_window": (
            None if cur_outside else {"start": cur_eff_start, "end": cur_eff_end}
        ),
        "data_range": data_range,
        "data_status": data_status,
        "range_notice": "；".join(notices),
        "method": {
            "name": "descriptive_stats",
            "version": STATS_VERSION,
            "quantile_method": QUANTILE_METHOD,
            "quantiles": ["p50", "p90", "p95"],
        },
        "parameters": {
            "metrics": metrics,
            "scenario": scenario,
            "ap_id": ap_filter,
            "user_id": user_filter,
            "baseline_inferred": inferred_baseline,
        },
        "current_window": {
            "requested": {"start": win_start, "end": win_end},
            "effective": None if cur_outside else {"start": cur_eff_start, "end": cur_eff_end},
            "sample_count": len(cur_rows),
            "metrics": current_stats,
        },
        "baseline_window": {
            "requested": {"start": baseline_start, "end": baseline_end},
            "effective": None if base_outside else {"start": base_eff_start, "end": base_eff_end},
            "sample_count": len(base_rows),
            "metrics": baseline_stats,
        },
        "comparison": comparison,
    }