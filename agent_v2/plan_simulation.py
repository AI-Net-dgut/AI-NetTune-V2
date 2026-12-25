"""V2 优化方案仿真与确定性排序。

能力：
- 校验每个候选方案的参数（范围、步长、枚举、未知参数）；
- 所有候选共享同一基线配置、同一时间窗口、同一批真实采样；
- 使用 simulation_engine 的唯一效果口径 + plan_model.apply_deltas 逐样本重算；
- 用固定公式计算收益分/风险分，并按「收益分降序 → 风险分升序 → 名称 → 输入顺序」排序，
  相同输入必然得到相同排名。
"""
from __future__ import annotations

import math
from typing import Any

RANK_VERSION = "rank-v1"
METRICS = ("rsrp", "sinr", "throughput", "latency", "packet_loss", "prb_usage")
UNITS = {"rsrp": "dBm", "sinr": "dB", "throughput": "Mbps", "latency": "ms",
         "packet_loss": "%", "prb_usage": "%"}
MAX_CANDIDATES = 20
WEAK_RSRP_DBM = -105.0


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
    return round(sum(values) / len(values), 3) if values else None


def _weak_ratio(rows: list[dict[str, Any]]) -> float | None:
    values = [v for v in (_finite(row.get("rsrp")) for row in rows) if v is not None]
    if not values:
        return None
    return round(sum(1 for v in values if v < WEAK_RSRP_DBM) / len(values), 4)


def _metric_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    deltas: dict[str, float | None] = {}
    for metric in METRICS:
        b, a = before.get(metric), after.get(metric)
        deltas[metric] = None if b is None or a is None else round(a - b, 3)
    tp_before, tp_after = before.get("throughput"), after.get("throughput")
    tp_pct = None
    if tp_before not in (None, 0) and tp_after is not None:
        tp_pct = round((tp_after - tp_before) / tp_before * 100.0, 2)
    latency_before, latency_after = before.get("latency"), after.get("latency")
    latency_pct = None
    if latency_before not in (None, 0) and latency_after is not None:
        latency_pct = round((latency_after - latency_before) / latency_before * 100.0, 2)
    return {
        "metrics": deltas,
        "throughput_change_pct": tp_pct,
        "latency_change_pct": latency_pct,
    }


def _score(before_weak: float | None, after_weak: float | None,
           deltas: dict[str, Any]) -> tuple[float, float, dict[str, float]]:
    """固定收益评分：1 dB RSRP、5pp PRB 降幅、5% 吞吐提升、5pp 弱覆盖下降各记 1 分。"""
    components: dict[str, float] = {}
    rsrp_delta = deltas["metrics"].get("rsrp")
    if rsrp_delta is not None:
        components["rsrp_gain_db"] = round(rsrp_delta, 4)
    prb_delta = deltas["metrics"].get("prb_usage")
    if prb_delta is not None:
        components["prb_reduction_pp"] = round(-prb_delta / 5.0, 4)
    tp_pct = deltas.get("throughput_change_pct")
    if tp_pct is not None:
        components["throughput_gain_pct"] = round(tp_pct / 5.0, 4)
    if before_weak is not None and after_weak is not None:
        components["weak_ratio_reduction_pp"] = round(-(after_weak - before_weak) * 100.0 / 5.0, 4)
    benefit_score = round(sum(components.values()), 4)
    risk_score = round(sum(-v for v in components.values() if v < 0), 4)
    return benefit_score, risk_score, components


def _candidate_title(plan_model, ap, candidate_id, name, params, baseline, changed):
    """以真实配置变化命名；仅允许完全匹配的注册模板保留既有名称。"""
    base = {"tilt": baseline["tilt"], "power": baseline["tx_power"]}
    for kind in ("覆盖故障", "网络拥塞", "边缘弱用户"):
        for t in plan_model._templates(ap, kind, base):
            if candidate_id != t["slug"] or name != t["name"]:
                continue
            expected = {x["id"]: x["suggestedValue"] for x in t["parameters"]}
            current = {x["id"]: x["currentValue"] for x in t["parameters"]}
            if params == expected and all(baseline.get(k) == v for k, v in current.items()):
                return name
    labels = {"tilt": ("天线下倾角", "°"), "tx_power": ("发射功率", "dBm"),
              "beam_gain": ("波束增益", "dB"), "offload_pct": ("分流比例", "%")}
    carrier = {"none": 0, "one_carrier": 1, "two_carriers": 2}
    parts = []
    for key, delta in changed.items():
        a, b = delta["from"], delta["to"]
        if key == "capacity":
            direction = "新增" if carrier[b] > carrier[a] else "减少"
            parts.append(f"{direction}载波（{carrier[a]}→{carrier[b]}）")
        elif key in labels:
            label, unit = labels[key]
            direction = "提高" if b > a else "降低"
            parts.append(f"{direction}{label}（{a:g}→{b:g} {unit}）")
    return " + ".join(parts) if parts else "维持基线配置（无参数变化）"


def simulate_plan_candidates(
    scenario: str,
    ap_id: str,
    candidates: list[dict[str, Any]],
    win_start: str | None = None,
    win_end: str | None = None,
    baseline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """对候选方案逐个做同基线仿真，返回确定性排序。"""
    import main as _main
    import plan_model
    import simulation_engine
    from .user_impact import classify_user_impact

    if scenario not in getattr(_main, "VALID_SCENARIOS", ("校园", "商场", "体育馆")):
        raise ValueError(f"scenario 仅支持 {'/'.join(_main.VALID_SCENARIOS)}")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("candidates 必须是非空数组")
    if len(candidates) > MAX_CANDIDATES:
        raise ValueError(f"candidates 最多支持 {MAX_CANDIDATES} 个候选方案")

    ap_norm = _main._normalize_ap(ap_id)
    if not ap_norm:
        raise ValueError("ap_id 不能为空")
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
    except simulation_engine.ParamError as exc:
        raise ValueError(f"baseline 非法：{exc}") from None
    base_state = simulation_engine.normalize_target(None, baseline_valid)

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
        notices.append(f"{ap_norm} 在该窗口没有采样，无法做同基线仿真")
        return {
            "reply": f"{ap_norm} 在 {win_start} ~ {win_end} 没有采样，无法仿真候选方案。",
            "intent": "simulate_plan_candidates",
            "query_ref": {"scenario": scenario, "start_time": win_start, "end_time": win_end,
                          "ap_id": ap_norm},
            "effective_window": None if outside else {"start": eff_start, "end": eff_end},
            "data_range": data_range,
            "data_status": "no_data",
            "range_notice": "；".join(notices),
            "scope": {"scenario": scenario, "ap_id": ap_norm,
                      "window": {"start": win_start, "end": win_end}, "samples": 0},
            "baseline": base_state,
            "ranking": [],
            "rejected": [],
            "method": {"name": "经验系数外推（非信道模型）", "version": RANK_VERSION,
                       "assumptions": list(plan_model.SIM_ASSUMPTIONS),
                       "limitations": list(plan_model.SIM_LIMITATIONS)},
        }

    # 仿真只建模 rsrp / prb_usage；采样行存在但这两个指标都缺失时，
    # 继续排序会得到一堆 0 分的“有效方案”，必须标为数据不足并停止输出排名。
    has_modeled_metric = any(
        _finite(row.get("rsrp")) is not None or _finite(row.get("prb_usage")) is not None
        for row in rows
    )
    if not has_modeled_metric:
        notices.append(f"采样缺少 rsrp/prb_usage 有效值，无法做同基线仿真（共 {len(rows)} 条采样）")
        return {
            "reply": (f"{ap_norm} 在窗口内共 {len(rows)} 条采样，但缺少 rsrp/prb_usage 有效值，"
                      f"无法仿真候选方案。"),
            "intent": "simulate_plan_candidates",
            "query_ref": {"scenario": scenario, "start_time": win_start, "end_time": win_end,
                          "ap_id": ap_norm},
            "effective_window": None if outside else {"start": eff_start, "end": eff_end},
            "data_range": data_range,
            "data_status": "insufficient_data",
            "range_notice": "；".join(notices),
            "scope": {"scenario": scenario, "ap_id": ap_norm,
                      "window": {"start": win_start, "end": win_end}, "samples": len(rows)},
            "baseline": base_state,
            "ranking": [],
            "rejected": [],
            "method": {"name": "经验系数外推（非信道模型）", "version": RANK_VERSION,
                       "assumptions": list(plan_model.SIM_ASSUMPTIONS),
                       "limitations": list(plan_model.SIM_LIMITATIONS)},
        }

    before = {metric: _mean(rows, metric) for metric in METRICS}
    before_weak = _weak_ratio(rows)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for index, raw in enumerate(candidates, 1):
        candidate_id = f"C{index:02d}"
        name = f"候选方案 {index}"
        if isinstance(raw, dict):
            candidate_id = str(raw.get("id") or candidate_id)
            name = str(raw.get("name") or name)
        if not isinstance(raw, dict) or not isinstance(raw.get("parameters"), dict):
            raise ValueError(f"候选方案 {candidate_id} 必须包含 parameters 对象")
        params = raw["parameters"]
        if not params:
            rejected.append({
                "candidate_id": candidate_id, "name": name, "status": "rejected",
                "error": "parameters 不能为空", "input_index": index,
            })
            continue
        try:
            validated = simulation_engine.validate_parameters(params)
            target_state = simulation_engine.normalize_target(validated, base_state)
            effects = simulation_engine.calculate_effects(base_state, target_state)
            d_rsrp = effects.get("rsrp", 0.0)
            d_prb = effects.get("prb_usage", 0.0)
        except (simulation_engine.ParamError, ValueError) as exc:
            rejected.append({
                "candidate_id": candidate_id, "name": name, "status": "rejected",
                "error": str(exc), "input_index": index,
            })
            continue

        adjusted = plan_model.apply_deltas(rows, d_rsrp, d_prb, ap_norm)
        after = {metric: _mean(adjusted, metric) for metric in METRICS}
        after_weak = _weak_ratio(adjusted)
        deltas = _metric_delta(before, after)
        benefit_score, risk_score, components = _score(before_weak, after_weak, deltas)
        changed = {
            key: {"from": base_state.get(key), "to": target_state.get(key)}
            for key in target_state
            if target_state.get(key) != base_state.get(key)
        }
        accepted.append({
            "candidate_id": candidate_id,
            "name": _candidate_title(plan_model, ap_norm, candidate_id, name, validated, base_state, changed),
            "status": "valid",
            "parameters": validated,
            "changed_parameters": changed,
            "effects": {"rsrp_db": round(d_rsrp, 3), "prb_usage_pp": round(d_prb, 3)},
            "before": before,
            "after": after,
            "user_impact": {k: v for k, v in classify_user_impact(rows, adjusted).items()
                            if k in ("criteria_version", "min_samples", "thresholds", "counts",
                                     "benefited_ues", "degraded_ues", "unknown_ues", "unchanged_ues")},
            "before_weak_ratio": before_weak,
            "after_weak_ratio": after_weak,
            "deltas": deltas,
            "benefit_score": benefit_score,
            "risk_score": risk_score,
            "score_components": components,
            "score_version": RANK_VERSION,
            "_input_index": index,
        })

    accepted.sort(key=lambda item: (
        -item["benefit_score"], item["risk_score"], item["name"], item["_input_index"]))
    ranking = []
    for rank, item in enumerate(accepted, 1):
        item.pop("_input_index", None)
        item["rank"] = rank
        ranking.append(item)
    rejected.sort(key=lambda item: item["input_index"])

    if ranking:
        top = ranking[0]
        reply = (f"{ap_norm} 共评估 {len(candidates)} 个候选方案，{len(ranking)} 个有效；"
                 f"排序第一为「{top['name']}」（收益分 {top['benefit_score']}，"
                 f"RSRP 变化 {top['effects']['rsrp_db']:+.2f} dB，PRB 变化 {top['effects']['prb_usage_pp']:+.2f} 个百分点）。")
    else:
        reply = f"{ap_norm} 的 {len(candidates)} 个候选方案均未通过参数校验，请检查 rejected 原因。"

    return {
        "reply": reply,
        "intent": "simulate_plan_candidates",
        "query_ref": {"scenario": scenario, "start_time": win_start, "end_time": win_end,
                      "ap_id": ap_norm},
        "effective_window": None if outside else {"start": eff_start, "end": eff_end},
        "data_range": data_range,
        "data_status": "ok",
        "range_notice": "；".join(notices),
        "scope": {"scenario": scenario, "ap_id": ap_norm,
                  "window": {"start": win_start, "end": win_end}, "samples": len(rows)},
        "units": UNITS,
        "baseline": base_state,
        "ranking": ranking,
        "rejected": rejected,
        "parameters": {
            "candidate_count": len(candidates),
            "valid_count": len(ranking),
            "rejected_count": len(rejected),
            "rank_version": RANK_VERSION,
        },
        "method": {
            "name": "经验系数外推（非信道模型）",
            "version": RANK_VERSION,
            "formula": "benefit_score = ΔRSRP(dB) - ΔPRB(pp)/5 + Δ吞吐(%)/5 - Δ弱覆盖占比(pp)/5",
            "sort": "benefit_score 降序 -> risk_score 升序 -> name -> 输入顺序",
            "assumptions": list(plan_model.SIM_ASSUMPTIONS),
            "limitations": list(plan_model.SIM_LIMITATIONS),
        },
    }