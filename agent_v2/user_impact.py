"""V2 用户影响分析：基于同基线仿真前后结果划分四类 UE 集合。"""
from __future__ import annotations

import math
from typing import Any

IMPACT_VERSION = "impact-v1"
MIN_SAMPLES = 5
METRICS = ("rsrp", "sinr", "throughput", "latency", "packet_loss", "prb_usage")
UNITS = {"rsrp": "dBm", "sinr": "dB", "throughput": "Mbps", "latency": "ms",
         "packet_loss": "%", "prb_usage": "%"}

# 与 plan_model 的“确实发生变化”门槛保持同一量级，作为分类阈值（非实网 SLA）。
THRESHOLDS: dict[str, dict[str, Any]] = {
    "rsrp": {"kind": "abs", "value": 0.5, "unit": "dB", "better": "increase"},
    "sinr": {"kind": "abs", "value": 0.2, "unit": "dB", "better": "increase"},
    "throughput": {"kind": "pct", "value": 1.0, "unit": "%", "better": "increase"},
    "latency": {"kind": "pct", "value": 1.0, "unit": "%", "better": "decrease"},
    "packet_loss": {"kind": "abs", "value": 0.5, "unit": "pp", "better": "decrease"},
    "prb_usage": {"kind": "abs", "value": 0.5, "unit": "pp", "better": "decrease"},
}


def _finite(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean(rows: list[dict[str, Any]], field: str) -> float | None:
    values = [v for v in (_finite(row.get(field)) for row in rows) if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def _means(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    return {metric: _mean(rows, metric) for metric in METRICS}


def _group_by_user(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        user_id = str(row.get("user_id") or "").strip()
        if not user_id:
            continue
        grouped.setdefault(user_id, []).append(row)
    return grouped


def _classify_one(before: dict[str, Any], after: dict[str, Any],
                  min_samples: int) -> dict[str, Any]:
    before_n, after_n = len(before), len(after)
    before_means, after_means = _means(before), _means(after)
    if before_n < min_samples or after_n < min_samples:
        return {
            "status": "unknown",
            "reason": f"样本不足（前后样本数 {before_n}/{after_n}，最低要求 {min_samples}）",
            "before": before_means,
            "after": after_means,
            "deltas": {},
            "improved_metrics": [],
            "degraded_metrics": [],
        }

    improved: list[str] = []
    degraded: list[str] = []
    deltas: dict[str, dict[str, float | None]] = {}
    for metric, rule in THRESHOLDS.items():
        b, a = before_means.get(metric), after_means.get(metric)
        if b is None or a is None:
            continue
        if rule["kind"] == "abs":
            delta = round(a - b, 4)
            change_pct = None
        else:
            if b == 0:
                continue
            delta = round(a - b, 4)
            change_pct = round((a - b) / abs(b) * 100.0, 3)
        normalized = delta if rule["better"] == "increase" else -delta
        if rule["kind"] == "pct":
            normalized = (change_pct or 0.0) if rule["better"] == "increase" else -(change_pct or 0.0)
        deltas[metric] = {"before": b, "after": a, "delta": delta, "change_pct": change_pct}
        if normalized >= rule["value"]:
            improved.append(metric)
        elif normalized <= -rule["value"]:
            degraded.append(metric)

    if not deltas:
        status, reason = "unknown", "前后均缺少可比较指标"
    elif not improved and not degraded:
        status, reason = "unchanged", None
    elif improved and not degraded:
        status, reason = "benefited", None
    elif degraded and not improved:
        status, reason = "degraded", None
    elif len(improved) > len(degraded):
        status, reason = "benefited", "部分指标改善同时伴随少量指标退化，按净改善判定"
    elif len(degraded) > len(improved):
        status, reason = "degraded", "部分指标退化同时伴随少量指标改善，按净退化判定"
    else:
        status, reason = "unknown", "指标变化方向冲突，无法判定净影响"

    return {
        "status": status,
        "reason": reason,
        "before": before_means,
        "after": after_means,
        "deltas": deltas,
        "improved_metrics": improved,
        "degraded_metrics": degraded,
    }


def classify_user_impact(before_rows: list[dict[str, Any]], after_rows: list[dict[str, Any]],
                         min_samples: int = MIN_SAMPLES) -> dict[str, Any]:
    """按 user_id 汇总前后采样并分类；输出四类 UE 列表。"""
    before_groups = _group_by_user(before_rows)
    after_groups = _group_by_user(after_rows)
    all_users = sorted(set(before_groups) | set(after_groups))
    buckets = {"benefited": [], "degraded": [], "unknown": [], "unchanged": []}
    per_ue: dict[str, dict[str, Any]] = {}
    for user_id in all_users:
        detail = _classify_one(before_groups.get(user_id, []), after_groups.get(user_id, []),
                               min_samples)
        detail["user_id"] = user_id
        detail["sample_count"] = {
            "before": len(before_groups.get(user_id, [])),
            "after": len(after_groups.get(user_id, [])),
        }
        per_ue[user_id] = detail
        buckets[detail["status"]].append(user_id)
    return {
        "criteria_version": IMPACT_VERSION,
        "min_samples": min_samples,
        "thresholds": THRESHOLDS,
        "benefited_ues": buckets["benefited"],
        "degraded_ues": buckets["degraded"],
        "unknown_ues": buckets["unknown"],
        "unchanged_ues": buckets["unchanged"],
        "counts": {key: len(value) for key, value in buckets.items()},
        "per_ue": per_ue,
    }


def analyze_user_impact(
    scenario: str,
    ap_id: str,
    parameters: dict[str, Any],
    win_start: str | None = None,
    win_end: str | None = None,
    baseline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """对单个 AP 的候选参数做同基线仿真，并输出四类 UE 影响集合。"""
    import main as _main
    import plan_model
    import simulation_engine

    if scenario not in getattr(_main, "VALID_SCENARIOS", ("校园", "商场", "体育馆")):
        raise ValueError(f"scenario 仅支持 {'/'.join(_main.VALID_SCENARIOS)}")
    ap_norm = _main._normalize_ap(ap_id)
    if not ap_norm:
        raise ValueError("ap_id 不能为空")
    if not isinstance(parameters, dict) or not parameters:
        raise ValueError("parameters 必须是非空对象")
    if not win_start or not win_end:
        default_start, default_end = _main._default_window(scenario)
        win_start = win_start or default_start
        win_end = win_end or default_end
    try:
        start_dt = _main._parse_ts(win_start)
        end_dt = _main._parse_ts(win_end)
    except Exception:
        raise ValueError("win_start / win_end 格式应为 YYYY-MM-DD HH:MM:SS") from None
    if start_dt > end_dt:
        raise ValueError("win_start 不能晚于 win_end")

    try:
        baseline_valid = simulation_engine.validate_parameters(baseline or {})
        params_valid = simulation_engine.validate_parameters(parameters)
    except simulation_engine.ParamError as exc:
        raise ValueError(str(exc)) from None
    base_state = simulation_engine.normalize_target(None, baseline_valid)
    target_state = simulation_engine.normalize_target(params_valid, base_state)
    effects = simulation_engine.calculate_effects(base_state, target_state)
    d_rsrp = effects.get("rsrp", 0.0)
    d_prb = effects.get("prb_usage", 0.0)

    data_range = _main._network_data_range()
    eff_start, eff_end, clipped, outside = _main._window_against_range(
        win_start, win_end, data_range)
    rows = [] if outside else _main.filter_rows(
        scenario, eff_start, eff_end, ap_id=ap_norm, apply_sim=False)
    notices: list[str] = []
    if outside:
        notices.append(f"窗口超出网络数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif clipped:
        notices.append(f"窗口已裁剪为 {eff_start} ~ {eff_end}")
    if not rows:
        data_scenarios = tuple(getattr(_main, "_DATA_SCENARIOS", ()) or ())
        if data_scenarios and scenario not in data_scenarios:
            notices.append(
                f"场景「{scenario}」当前没有采样数据；数据集实际覆盖：{'、'.join(data_scenarios)}")
        notices.append(f"{ap_norm} 在该窗口没有采样，无法分析用户影响")
        impact = classify_user_impact([], [])
        data_status = "no_data"
        reply = f"{ap_norm} 在 {win_start} ~ {win_end} 没有采样，无法输出用户影响。"
    else:
        adjusted = plan_model.apply_deltas(rows, d_rsrp, d_prb, ap_norm)
        impact = classify_user_impact(rows, adjusted)
        counts = impact["counts"]
        classified = counts["benefited"] + counts["degraded"] + counts["unchanged"]
        if not impact["per_ue"]:
            data_status = "insufficient_data"
            notices.append("采样缺少有效 user_id，无法按 UE 分析影响")
        elif classified == 0:
            details = list(impact["per_ue"].values())
            min_n = impact["min_samples"]
            all_short = all(
                d["sample_count"]["before"] < min_n or d["sample_count"]["after"] < min_n
                for d in details
            )
            all_no_metric = all(d.get("reason") == "前后均缺少可比较指标" for d in details)
            if all_short or all_no_metric:
                data_status = "insufficient_data"
                notices.append(
                    f"所有 UE 样本不足（最低要求每 UE 前后各 {min_n} 条），无法判定用户影响"
                    if all_short else "前后均缺少可比较指标，无法判定用户影响"
                )
            else:
                data_status = "ok"
        else:
            data_status = "ok"
        reply = (f"{ap_norm} 同基线仿真用户影响：受益 {len(impact['benefited_ues'])}，"
                 f"受损 {len(impact['degraded_ues'])}，未知 {len(impact['unknown_ues'])}，"
                 f"未变化 {len(impact['unchanged_ues'])}。")
        if data_status == "insufficient_data":
            reply += f" 数据不足：{notices[-1]}。"

    return {
        "reply": reply,
        "intent": "analyze_user_impact",
        "query_ref": {"scenario": scenario, "start_time": win_start, "end_time": win_end,
                      "ap_id": ap_norm},
        "effective_window": None if outside else {"start": eff_start, "end": eff_end},
        "data_range": data_range,
        "data_status": data_status,
        "range_notice": "；".join(notices),
        "scope": {"scenario": scenario, "ap_id": ap_norm,
                  "window": {"start": win_start, "end": win_end}, "samples": len(rows)},
        "parameters": {"baseline": base_state, "target": target_state,
                       "validated_parameters": params_valid},
        "effects": {"rsrp_db": round(d_rsrp, 3), "prb_usage_pp": round(d_prb, 3)},
        "units": UNITS,
        "notice": "仅基于同一窗口、同一批采样与同一基线的仿真结果；UNKNOWN 表示样本不足或指标变化方向冲突。",
        **impact,
    }