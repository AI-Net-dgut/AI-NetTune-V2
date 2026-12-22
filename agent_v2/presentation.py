# agent_v2/presentation.py —— V2 展示层数据组装（确定性、只读、不调用 LLM）
#
# 职责（按 docs/V2-backend-data-requirements.md 与最新分工）：
#   1. build_presentation(result)        组装 data.presentation
#   2. build_readable_evidence(result)   为每条工具证据生成可读标题/摘要/窗口/目标
#   3. build_plans(result)               把 V1 方案、方案仿真、用户影响映射为 P1 plans
#   4. build_charts(result)              输出图表引用（趋势/覆盖/连接/对比）
#   5. build_presentation_payload(result) 一次返回以上全部，便于 api.py 接入
#
# 设计约束：
#   * 只复用工具已经算好的结构化字段与规则口径，不在这里重新取数/重新造阈值；
#   * 没有判据的指标 assessment 必须为 not_judged，不默认判正常；
#   * 候选原因保留 candidate / inconclusive，不把候选写成根因；
#   * 历史案例（retrieve_cases）只作线索，不进入 facts / causes 的数字池；
#   * 输出中不出现工具名、版本号、E001 之类的内部编号等开发字段到用户主视图字段
#     （source_tool / evidence_ids 等结构化关联字段保留给前端适配层）。
from __future__ import annotations

import math
from typing import Any, Iterable

# 工具主结论优先级：故障研判 > 假设检验 > 方案/影响 > 窗口对比 > KPI/热力/频谱/拓扑 > 历史案例
_TOOL_PRIORITY = (
    "forecast",
    "fault_diagnosis",
    "run_registered_test",
    "simulate_plan_candidates",
    "analyze_user_impact",
    "compare_windows",
    "query_kpi",
    "get_heatmap",
    "query_spectrum",
    "get_topology",
    "retrieve_cases",
)

_TOOL_LABELS = {
    "forecast": "预测研判",
    "fault_diagnosis": "故障研判",
    "query_kpi": "网络指标查询",
    "run_registered_test": "原因假设检验",
    "compare_windows": "时段对比",
    "simulate_plan_candidates": "方案效果仿真",
    "analyze_user_impact": "用户影响分析",
    "query_spectrum": "频谱统计",
    "get_topology": "连接关系",
    "get_heatmap": "覆盖热力",
    "retrieve_cases": "历史案例检索（仅参考）",
}

# 指标元数据：展示名、默认标签、单位、好坏方向、是否按比例转百分比展示
_METRIC_META: dict[str, dict[str, Any]] = {
    "rsrp": {"metric": "RSRP", "label": "RSRP 均值", "unit": "dBm", "direction": "lower"},
    "rsrp_avg": {"metric": "RSRP", "label": "RSRP 均值", "unit": "dBm", "direction": "lower"},
    "rsrpDbm": {"metric": "RSRP", "label": "RSRP 均值", "unit": "dBm", "direction": "lower"},
    "sinr": {"metric": "SINR", "label": "SINR 均值", "unit": "dB", "direction": "lower"},
    "sinr_avg": {"metric": "SINR", "label": "SINR 均值", "unit": "dB", "direction": "lower"},
    "sinrDb": {"metric": "SINR", "label": "SINR 均值", "unit": "dB", "direction": "lower"},
    "throughput": {"metric": "吞吐量", "label": "平均吞吐量", "unit": "Mbps", "direction": "lower"},
    "throughput_avg": {"metric": "吞吐量", "label": "平均吞吐量", "unit": "Mbps", "direction": "lower"},
    "throughputMbps": {"metric": "吞吐量", "label": "平均吞吐量", "unit": "Mbps", "direction": "lower"},
    "thr_avg": {"metric": "吞吐量", "label": "平均吞吐量", "unit": "Mbps", "direction": "lower"},
    "prb_usage": {"metric": "PRB", "label": "PRB 利用率", "unit": "%", "direction": "higher"},
    "prb_avg": {"metric": "PRB", "label": "PRB 利用率", "unit": "%", "direction": "higher"},
    "resourceUtilizationPct": {"metric": "PRB", "label": "PRB 利用率", "unit": "%", "direction": "higher"},
    "latency": {"metric": "时延", "label": "时延均值", "unit": "ms", "direction": "higher"},
    "latency_avg": {"metric": "时延", "label": "时延均值", "unit": "ms", "direction": "higher"},
    "latencyMs": {"metric": "时延", "label": "时延均值", "unit": "ms", "direction": "higher"},
    "packet_loss": {"metric": "丢包率", "label": "丢包率均值", "unit": "%", "direction": "higher"},
    "packet_loss_avg": {"metric": "丢包率", "label": "丢包率均值", "unit": "%", "direction": "higher"},
    "packetLossPct": {"metric": "丢包率", "label": "丢包率均值", "unit": "%", "direction": "higher"},
    "weak_ratio": {"metric": "弱覆盖采样占比", "label": "弱覆盖采样占比", "unit": "%",
                   "direction": "higher", "ratio": True},
    "weak_coverage_ratio": {"metric": "弱覆盖采样占比", "label": "弱覆盖采样占比", "unit": "%",
                            "direction": "higher", "ratio": True},
    "congestion_ratio": {"metric": "拥塞采样占比", "label": "拥塞采样占比", "unit": "%",
                         "direction": "higher", "ratio": True},
    "cong_ratio": {"metric": "拥塞采样占比", "label": "拥塞采样占比", "unit": "%",
                   "direction": "higher", "ratio": True},
    "sinr_low_share": {"metric": "SINR 低值占比", "label": "SINR 低值采样占比", "unit": "%",
                       "direction": "higher", "ratio": True, "ratio_floor": True},
    "throughput_low_share": {"metric": "低吞吐占比", "label": "低吞吐采样占比", "unit": "%",
                             "direction": "higher", "ratio": True},
    "spectrum_occupancy_bands": {"metric": "频谱占用越阈频段", "label": "占用率越阈频段数",
                                 "unit": "个", "direction": "higher"},
    "spectrum_power_bands": {"metric": "频谱功率越阈频段", "label": "功率越阈频段数",
                             "unit": "个", "direction": "higher"},
}

_RATIO_BACK_KEYS = {
    "weak_ratio", "weak_coverage_ratio", "congestion_ratio", "cong_ratio",
    "sinr_low_share", "throughput_low_share",
}


# ============================ 基础格式化工具 ============================
def _is_num(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _num(value: Any) -> float | None:
    return float(value) if _is_num(value) else None


def _fmt_num(value: Any, digits: int = 2) -> str:
    """固定小数位后去掉末尾 0，保证与工具 reply 同精度且不出现 -0.0。"""
    v = _num(value)
    if v is None:
        return ""
    if abs(v) < 10 ** (-(digits + 1)):
        v = 0.0
    text = f"{v:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _fmt_percent_ratio(value: Any, floor: bool = False, digits: int = 2) -> tuple[float | None, str]:
    """把 0~1 比例转成百分数数字与展示字符串。floor 用于对齐 V1 文案的向下取整习惯。"""
    v = _num(value)
    if v is None or v == 0:
        return (0.0, "0") if v == 0 else (None, "")
    pct = v * 100.0
    if floor:
        shown = float(int(pct))
    else:
        shown = float(round(pct, digits))
        if abs(shown - round(shown)) < 1e-9:
            shown = float(int(round(shown)))
    return shown, _fmt_num(shown, digits)


def _fmt_int_ratio(value: Any) -> str:
    v = _num(value)
    if v is None:
        return ""
    return f"{v * 100:.0f}"


def _window_from_data(data: dict[str, Any]) -> dict[str, str] | None:
    """只取实际生效的分析窗口；没有有效窗口（如无数据）时返回 None。"""
    eff = data.get("effective_window")
    if isinstance(eff, dict) and eff.get("start") and eff.get("end"):
        return {"start": str(eff["start"]), "end": str(eff["end"])}
    return None


def _requested_window_from_data(data: dict[str, Any]) -> dict[str, str] | None:
    return _window_from_data(data) or _window_from_query_ref(data.get("query_ref"))


def _forecast_window_from_data(data: dict[str, Any]) -> dict[str, str] | None:
    win = data.get("forecast_window") or data.get("forecast")
    if not isinstance(win, dict):
        return None
    start, end = win.get("start"), win.get("end")
    if start and end:
        return {"start": str(start), "end": str(end)}
    return None


def _forecast_history_window(data: dict[str, Any]) -> dict[str, str] | None:
    win = data.get("history_window") or data.get("history")
    if not isinstance(win, dict):
        return None
    start, end = win.get("start"), win.get("end")
    if start and end:
        return {"start": str(start), "end": str(end)}
    return None


def _window_from_query_ref(ref: Any) -> dict[str, str] | None:
    if not isinstance(ref, dict):
        return None
    start, end = ref.get("start_time"), ref.get("end_time")
    if start and end:
        return {"start": str(start), "end": str(end)}
    return None


def _window_from_hypothesis(hyp: dict[str, Any]) -> dict[str, str] | None:
    win = hyp.get("window")
    if isinstance(win, dict) and win.get("start") and win.get("end"):
        return {"start": str(win["start"]), "end": str(win["end"])}
    return None


def _hypothesis_statement(hyp: dict[str, Any]) -> str:
    """假设语句优先用可读表述；避免把注册测试的英文 key 暴露到展示层。"""
    test_name = str(hyp.get("test_name") or "原因假设").strip()
    statement = str(hyp.get("statement") or "").strip()
    if not statement:
        return test_name
    if statement.startswith("按「") and "检验该对象是否成立" in statement:
        return test_name
    return statement


def _window_text(window: dict[str, str] | None) -> str:
    if not window:
        return "所选窗口"
    return f"{window['start']}~{window['end']}"


def _metric_meta(key: str) -> dict[str, Any]:
    return _METRIC_META.get(key, {
        "metric": key, "label": key, "unit": "", "direction": "higher",
    })


def _threshold_obj(value: Any, operator: str, label: str = "") -> dict[str, Any] | None:
    if not _is_num(value):
        return None
    op = operator if operator in {"lt", "lte", "gt", "gte", "eq", "neq"} else "gt"
    return {"value": _fmt_num(value, 2), "operator": op, "label": label}


def _relation_to_operator(relation: str) -> str:
    rel = str(relation or "").strip()
    return {
        ">": "gt", ">=": "gte", "<": "lt", "<=": "lte", "==": "eq", "=": "eq", "!=": "neq",
    }.get(rel, "gt")


def _assess_by_threshold(value: Any, threshold: Any, direction: str) -> str:
    """仅在确有阈值时判断；value 不满足阈值方向为 normal，违反为 critical。"""
    v, thr = _num(value), _num(threshold)
    if v is None or thr is None:
        return "not_judged"
    # 注意：阈值来自“异常/支持”判据时，偏离该阈值即视为越界；来自“正常/反驳”判据时，
    # 满足该阈值即正常。这里用统一规则近似判断，再结合调用方 status/关系修正。
    if direction == "lower":
        return "critical" if v < thr else "normal"
    return "critical" if v > thr else "normal"


def _assess_with_relation(value: Any, threshold: Any, relation: str, direction: str) -> str:
    v, thr = _num(value), _num(threshold)
    if v is None or thr is None:
        return "not_judged"
    op = _relation_to_operator(relation)
    if direction == "lower":
        if op == "lt":
            return "critical" if v < thr else "normal"
        if op == "lte":
            return "critical" if v <= thr else "normal"
        if op in ("gt", "gte"):
            return "normal" if (v > thr if op == "gt" else v >= thr) else "critical"
    else:
        if op == "gt":
            return "critical" if v > thr else "normal"
        if op == "gte":
            return "critical" if v >= thr else "normal"
        if op in ("lt", "lte"):
            return "normal" if (v < thr if op == "lt" else v <= thr) else "critical"
    return _assess_by_threshold(v, thr, direction)


def _make_fact(
    *,
    eid: str,
    tool: str,
    object_type: str,
    object_id: str,
    metric_key: str,
    value: Any,
    window: dict[str, str] | None,
    label: str | None = None,
    metric: str | None = None,
    unit: str | None = None,
    stat: str = "mean",
    period: str = "current_window",
    threshold_value: Any = None,
    threshold_operator: str = "gt",
    threshold_label: str = "",
    assessment: str = "not_judged",
    sample_count: int | None = None,
    digits: int = 2,
    percent: bool = False,
    percent_floor: bool = False,
    percent_digits: int = 2,
    raw_display: bool = False,
) -> dict[str, Any] | None:
    if raw_display:
        value_text = str(value) if value is not None else ""
        threshold_text = _fmt_num(threshold_value, 2) if _is_num(threshold_value) else None
    elif percent:
        if value is None:
            value_text = ""
        else:
            _, value_text = _fmt_percent_ratio(
                value, floor=percent_floor, digits=percent_digits)
            if not value_text:
                value_text = _fmt_num(value, digits)
        threshold_text = _fmt_num(threshold_value, 2) if _is_num(threshold_value) else None
    else:
        value_text = _fmt_num(value, digits)
        threshold_text = _fmt_num(threshold_value, 2) if _is_num(threshold_value) else None
    if value_text == "":
        return None
    meta = _metric_meta(metric_key)
    threshold = None
    if threshold_text:
        threshold = {
            "value": threshold_text,
            "operator": threshold_operator,
            "label": threshold_label or "阈值",
        }
    if assessment not in {"normal", "warning", "critical", "not_judged"}:
        assessment = "not_judged"
    return {
        "id": "",  # 统一筛选、去重、截断后编号
        "object_type": object_type,
        "object_id": object_id,
        "metric": metric or meta["metric"],
        "label": label or meta["label"],
        "value": value_text,
        "unit": unit if unit is not None else meta["unit"],
        "stat": stat,
        "period": period if period in {"current_window", "baseline_window", "forecast_window"} else "current_window",
        "window": window,
        "threshold": threshold,
        "assessment": assessment,
        "sample_count": int(sample_count) if isinstance(sample_count, (int, float)) and not isinstance(sample_count, bool) else None,
        "evidence_ids": [eid] if eid else [],
        "source_tool": tool,
    }


def _dedupe_facts(facts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for fact in facts:
        if not fact:
            continue
        win = fact.get("window") or {}
        key = (
            fact.get("object_type"), fact.get("object_id"), fact.get("metric"),
            win.get("start"), win.get("end"),
        )
        if key in seen:
            continue
        seen.add(key)
        kept.append(fact)
    return kept


def _number_facts(facts: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    out = _dedupe_facts(facts)[:limit]
    for idx, fact in enumerate(out, start=1):
        fact["id"] = f"F{idx:02d}"
    return out


# ============================ 证据行解析 ============================
def _result_rows(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, list):
        raw = result
    elif isinstance(result, dict):
        raw = result.get("evidence")
        if raw is None and isinstance(result.get("data"), dict):
            raw = result["data"].get("evidence")
    else:
        raw = None
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row.setdefault("evidence_id", f"E{idx:03d}")
        if "tool_name" not in row and "tool" in row:
            row["tool_name"] = row.get("tool")
        rows.append(row)
    return rows


def _row_ok(row: dict[str, Any]) -> bool:
    return row.get("status") == "success" and isinstance(row.get("data"), dict)


def _row_data(row: dict[str, Any]) -> dict[str, Any]:
    data = row.get("data")
    return data if isinstance(data, dict) else {}


def _row_eid(row: dict[str, Any]) -> str:
    return str(row.get("evidence_id") or "")


def _success_rows(result: Any) -> list[dict[str, Any]]:
    return [row for row in _result_rows(result) if _row_ok(row)]


def _primary_row(result: Any) -> dict[str, Any] | None:
    rows = _success_rows(result)
    for tool in _TOOL_PRIORITY:
        for row in rows:
            if row.get("tool_name") == tool:
                return row
    return rows[0] if rows else None


def _primary_ap(row: dict[str, Any]) -> str:
    data = _row_data(row)
    tool = row.get("tool_name")
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    if ref.get("ap_id"):
        return str(ref["ap_id"])
    if tool == "forecast":
        risk = data.get("risk") if isinstance(data.get("risk"), dict) else {}
        alerts = risk.get("alerts") if isinstance(risk.get("alerts"), list) else data.get("alerts")
        targets = sorted({str(a.get("target") or a.get("ap") or "")
                          for a in (alerts or []) if isinstance(a, dict) and (a.get("target") or a.get("ap"))})
        if len(targets) == 1:
            return targets[0]
        if targets:
            return ""
    if tool == "fault_diagnosis":
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        if detail.get("ap_filter"):
            return str(detail["ap_filter"])
        affected = detail.get("affected_aps") or []
        if affected:
            return str(affected[0])
        hints = detail.get("performance_hints") or []
        if isinstance(hints, list):
            for hint in hints:
                if isinstance(hint, dict) and hint.get("ap_id"):
                    return str(hint["ap_id"])
        comp = detail.get("ap_comparison") or []
        if len(comp) == 1 and isinstance(comp[0], dict):
            return str(comp[0].get("ap_id") or "")
        if isinstance(comp, list):
            for item in comp:
                if isinstance(item, dict) and item.get("anomaly_type") == "性能提示":
                    return str(item.get("ap_id") or "")
    if tool == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        obj = hyp.get("object")
        if obj:
            return str(obj)
    return ""


def _primary_target(row: dict[str, Any], data: dict[str, Any]) -> tuple[str, str, str]:
    """返回 (object_type, object_id, 展示目标)。"""
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    tool = row.get("tool_name")
    ap = _primary_ap(row)
    if ref.get("user_id"):
        return "ue", str(ref["user_id"]), str(ref["user_id"])
    if ap:
        return "ap", ap, ap
    if tool == "get_heatmap":
        scenario = str(ref.get("scenario") or "")
        return "area", scenario, scenario or "区域"
    scenario = str(ref.get("scenario") or "")
    return "network", scenario or "network", scenario or "网络"


# ============================ presentation.verdict ============================
_LEVEL_SEVERITY = {"严重": "high", "中等": "medium", "中等偏重": "medium",
                   "轻微": "low", "低": "low", "提示": "low"}


def _state_from_detail(detail: dict[str, Any]) -> str:
    state = str(detail.get("current_state") or "")
    if state in {"fault_active", "recovered_in_window", "normal"}:
        return state
    if state == "performance_warning":
        # V2 current_state 枚举没有 performance_warning；此时规则引擎明确未判故障，
        # 故障态按 normal 处理，性能提示由 verdict.status/label 表达，避免前端显示“未知”。
        return "normal" if not detail.get("is_anomaly") else "unknown"
    return "normal" if (detail.get("ap_comparison") and not detail.get("is_anomaly")) else "unknown"


def _fault_verdict(row: dict[str, Any]) -> dict[str, Any]:
    data = _row_data(row)
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    window = _window_from_data(data)
    _, object_id, display = _primary_target(row, data)
    reason = str(detail.get("reason") or "")
    no_data = (
        data.get("data_status") == "no_data"
        or not detail.get("ap_comparison")
        and bool(reason)
        and any(k in reason for k in ("无采样", "无数据", "超出"))
    )
    if no_data:
        return {
            "status": "insufficient_data",
            "label": "证据不足",
            "target": display if display != "网络" else "",
            "severity": "unknown",
            "current_state": "unknown",
            "summary": str(detail.get("cause") or data.get("reply") or "所选窗口内没有可用采样，无法给出可靠判断。"),
            "confidence_note": "现有数据不足以判断网络是否正常，请检查时间范围或对象过滤条件。",
        }

    is_anomaly = bool(detail.get("is_anomaly"))
    perf_hints = [h for h in (detail.get("performance_hints") or []) if isinstance(h, dict)]
    if is_anomaly:
        anomaly = str(detail.get("anomaly_type") or "异常")
        affected = [str(a) for a in (detail.get("affected_aps") or []) if a]
        target = (data.get("query_ref") or {}).get("ap_id")
        if not target:
            if len(affected) == 1:
                target = affected[0]
            elif affected:
                target = "、".join(affected[:3])
            else:
                target = _primary_ap(row)
        label = f"{target} {anomaly}" if target else anomaly
        cause = str(detail.get("cause") or "").strip()
        summary = cause or f"{_window_text(window)}内 {target or '网络'} 判定为{anomaly}。"
        if summary[-1] not in "。！？.!?":
            summary += "。"
        return {
            "status": "fault",
            "label": label,
            "target": str(target or ""),
            "severity": _LEVEL_SEVERITY.get(str(detail.get("level") or ""), "medium"),
            "current_state": _state_from_detail(detail),
            "summary": summary,
            "confidence_note": "结论基于当前窗口 KPI 与规则判据，尚未核对现场配置与外部干扰。",
        }

    if perf_hints:
        hint = perf_hints[0]
        ap = str(hint.get("ap_id") or (data.get("query_ref") or {}).get("ap_id") or "")
        label = f"{ap} 性能提示" if ap else "性能提示"
        cause = str(hint.get("cause") or "").strip()
        if not cause:
            cause = "部分采样指标偏低，但未达到故障判据，建议持续关注。"
        if cause[-1] not in "。！？.!?":
            cause += "。"
        return {
            "status": "performance_warning",
            "label": label,
            "target": ap,
            "severity": "low",
            "current_state": _state_from_detail(detail),
            "summary": cause,
            "confidence_note": "当前窗口未达到故障判据，属于性能提示；结论尚未经现场配置核查。",
        }

    target = str((data.get("query_ref") or {}).get("ap_id") or "")
    if not target and len(detail.get("ap_comparison") or []) == 1:
        target = str((detail.get("ap_comparison") or [{}])[0].get("ap_id") or "")
    cause = str(detail.get("cause") or "").strip()
    summary = "未检测到达到故障判据的明显异常"
    if cause:
        summary += f"：{cause}"
    if summary[-1] not in "。！？.!?":
        summary += "。"
    return {
        "status": "normal",
        "label": f"{target} 运行正常" if target else "运行正常",
        "target": target,
        "severity": "none",
        "current_state": "normal",
        "summary": summary,
        "confidence_note": "仅基于当前窗口可用指标与已执行检查，未覆盖现场配置与外部因素。",
    }


def _query_kpi_verdict(row: dict[str, Any]) -> dict[str, Any]:
    data = _row_data(row)
    if data.get("data_status") != "ok":
        return _insufficient_verdict(row)
    metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
    thresholds = data.get("thresholds") if isinstance(data.get("thresholds"), dict) else {}
    rsrp = _num((metrics.get("rsrp") or {}).get("mean"))
    sinr = _num((metrics.get("sinr") or {}).get("mean"))
    weak = _num(data.get("weak_ratio"))
    cong = _num(data.get("congestion_ratio"))
    if rsrp is None and sinr is None and weak is None and cong is None:
        return _insufficient_verdict(row)
    warning = False
    reasons: list[str] = []
    if (weak is not None and weak > float(thresholds.get("weak_ratio", 0.05))) or \
            (cong is not None and cong > float(thresholds.get("congestion_ratio", 0.05))):
        warning = True
        reasons.append("弱覆盖/拥塞采样占比超过明显劣化参考线")
    elif (rsrp is not None and rsrp < float(thresholds.get("rsrp", -100))) or \
            (sinr is not None and sinr < float(thresholds.get("sinr", 5))):
        warning = True
        reasons.append("RSRP 或 SINR 均值低于边界值")
    object_type, object_id, display = _primary_target(row, data)
    window = _window_from_data(data)
    summary = str(data.get("reply") or "").strip()
    if not summary:
        summary = f"{display} 在 {_window_text(window)} 的指标查询结果已生成。"
    if warning:
        return {
            "status": "performance_warning",
            "label": f"{display} 性能提示",
            "target": display,
            "severity": "low",
            "current_state": "normal",
            "summary": summary,
            "confidence_note": "基于当前窗口聚合指标与查询工具内置参考线，不等同于故障研判。",
        }
    return {
        "status": "normal",
        "label": f"{display} 运行平稳",
        "target": display,
        "severity": "none",
        "current_state": "normal",
        "summary": summary,
        "confidence_note": "基于当前窗口聚合指标；未核查现场配置与外部干扰。",
    }


def _hypothesis_verdict(row: dict[str, Any]) -> dict[str, Any]:
    data = _row_data(row)
    hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
    status = str(hyp.get("status") or "pending")
    if data.get("data_status") in {"no_data", "insufficient_data"} or status == "pending":
        return _insufficient_verdict(row)
    object_type, object_id, display = _primary_target(row, data)
    test_name = str(hyp.get("test_name") or "原因假设")
    statement = _hypothesis_statement(hyp)
    if status == "supported":
        summary = f"当前窗口数据支持「{statement}」，但仍需结合现场配置确认是否为根因。"
        if summary[-1] not in "。":
            summary += "。"
        return {
            "status": "performance_warning",
            "label": f"{display} {test_name}：证据支持",
            "target": display,
            "severity": "medium",
            "current_state": "unknown",
            "summary": summary,
            "confidence_note": "假设检验仅表示当前窗口满足注册判据，不等同于现场根因确认。",
        }
    if status == "refuted":
        summary = f"当前窗口数据反驳「{statement}」，该原因暂不成立。"
        return {
            "status": "normal",
            "label": f"{display} {test_name}：证据反驳",
            "target": display,
            "severity": "none",
            "current_state": "normal",
            "summary": summary,
            "confidence_note": "反驳仅针对该条假设，不代表其他原因也已排除。",
        }
    summary = str(data.get("reply") or f"「{statement}」当前证据不足，无法判定。").strip()
    if summary[-1] not in "。！？.!?":
        summary += "。"
    return {
        "status": "insufficient_data",
        "label": f"{display} {test_name}：证据不足",
        "target": display,
        "severity": "unknown",
        "current_state": "unknown",
        "summary": summary,
        "confidence_note": "指标处于临界区或缺少必要采样，不能据此确认或排除该原因。",
    }


def _info_verdict(row: dict[str, Any]) -> dict[str, Any]:
    data = _row_data(row)
    tool = str(row.get("tool_name") or "")
    object_type, object_id, display = _primary_target(row, data)
    window = _window_from_data(data)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return _insufficient_verdict(row)
    if tool == "compare_windows":
        summary = str(data.get("reply") or "").strip() or \
            f"{display} 在 {_window_text(window)} 与基准窗口的对比已生成。"
        return {
            "status": "info", "label": f"{display} 时段对比", "target": display,
            "severity": "none", "current_state": "", "summary": summary,
            "confidence_note": "窗口对比为描述性统计，未做显著性检验，不等同于故障判定。",
        }
    if tool == "simulate_plan_candidates":
        ranking = data.get("ranking") or []
        params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        if data.get("data_status") == "insufficient_data" or not ranking:
            return _insufficient_verdict(row)
        top = ranking[0] if isinstance(ranking[0], dict) else {}
        summary = (f"{display or '目标 AP'} 共评估 {params.get('candidate_count', len(ranking))} 个候选方案，"
                   f"{params.get('valid_count', len(ranking))} 个有效；排名第一为「{top.get('name', '-')}」。")
        return {
            "status": "info", "label": "候选方案仿真", "target": display,
            "severity": "none", "current_state": "", "summary": summary,
            "confidence_note": "效果为经验系数外推，不是信道模型或现场验证结果。",
        }
    if tool == "analyze_user_impact":
        if data.get("data_status") == "insufficient_data":
            return _insufficient_verdict(row)
        summary = str(data.get("reply") or "").strip() or f"{display} 用户影响分析已生成。"
        return {
            "status": "info", "label": f"{display} 用户影响分析", "target": display,
            "severity": "none", "current_state": "", "summary": summary,
            "confidence_note": "同基线仿真结果依赖采样覆盖，未知用户需谨慎解读。",
        }
    if tool == "get_heatmap":
        summary_obj = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        weak_count = summary_obj.get("weak_grid_count")
        weak_ratio = _num(summary_obj.get("weak_grid_ratio"))
        stats = data.get("value_stats") if isinstance(data.get("value_stats"), dict) else {}
        metric_key = str(data.get("metric") or "rsrp")
        metric = _metric_meta(metric_key)["metric"]
        unit = str(data.get("unit") or _metric_meta(metric_key).get("unit") or "")
        summary = (f"{display} {_window_text(window)} 的 {metric} 覆盖网格共 "
                   f"{data.get('grid_count', stats.get('grid_count', '-'))} 个，"
                   f"均值 {_fmt_num(stats.get('mean'), 4)} {unit}，"
                   f"最低 {_fmt_num(stats.get('min'), 4)} {unit}。")
        has_weak = bool(weak_count and weak_count > 0) or bool(weak_ratio and weak_ratio > 0)
        if has_weak:
            summary += f"弱覆盖网格 {weak_count} 个（占比 {_fmt_num(weak_ratio * 100 if weak_ratio is not None else None, 2)}%）。"
            return {
                "status": "performance_warning", "label": f"{display} 存在弱覆盖网格",
                "target": display, "severity": "medium", "current_state": "",
                "summary": summary,
                "confidence_note": "空间估计为网格插值结果，不等同于逐点实测，仍需现场验证。",
            }
        return {
            "status": "normal", "label": f"{display} 覆盖未见弱覆盖网格",
            "target": display, "severity": "none", "current_state": "",
            "summary": summary,
            "confidence_note": "空间估计为网格插值/网格均值结果，不等同于逐点实测。",
        }
    if tool == "query_spectrum":
        per_ap = data.get("per_ap") or []
        flagged = False
        for item in per_ap:
            verdict = item.get("verdict") if isinstance(item, dict) and isinstance(item.get("verdict"), dict) else {}
            if verdict.get("weak") or verdict.get("cong"):
                flagged = True
                break
        summary = str(data.get("reply") or "").strip()
        if flagged:
            return {
                "status": "performance_warning", "label": f"{display} 频谱异常提示",
                "target": display, "severity": "medium", "current_state": "",
                "summary": summary,
                "confidence_note": "频谱统计基于窗口采样与内置规则，未核查外部干扰源。",
            }
        return {
            "status": "normal", "label": f"{display} 频谱未见明显异常",
            "target": display, "severity": "none", "current_state": "",
            "summary": summary,
            "confidence_note": "频谱统计基于窗口采样，未核查外部干扰源。",
        }
    if tool == "get_topology":
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        summary = (f"{display} {_window_text(window)} 共 {detail.get('ap_count', 0)} 个 AP、"
                   f"{detail.get('ue_count', 0)} 个 UE、{detail.get('link_count', 0)} 条连接。")
        return {
            "status": "info", "label": "网络连接关系", "target": display,
            "severity": "none", "current_state": "", "summary": summary,
            "confidence_note": "连接关系按窗口内采样去重，未覆盖未采样终端。",
        }
    if tool == "retrieve_cases":
        total = data.get("total", len(data.get("cases") or []))
        return {
            "status": "info", "label": "历史案例参考", "target": "",
            "severity": "none", "current_state": "",
            "summary": f"检索到 {total} 条历史相似案例，仅作排查线索，不纳入本次证据结论。",
            "confidence_note": "历史案例不代表当前窗口的实测结论，需以本次证据为准。",
        }
    summary = str(data.get("reply") or f"{display} 查询结果已生成。").strip()
    return {
        "status": "info", "label": f"{display} 信息查询", "target": display,
        "severity": "none", "current_state": "", "summary": summary,
        "confidence_note": "基于本次查询的结构化结果。",
    }


_FORECAST_WEAK_POWER_DBM = -95.0
_FORECAST_CONGESTION_OCC_PCT = 80.0


def _forecast_alert_kind(alert: dict[str, Any]) -> str:
    kind = str(alert.get("type") or "")
    if kind == "congestion":
        return "occupancy"
    if kind == "weak_coverage":
        return "power"
    sid = str(alert.get("spectrumId") or alert.get("spectrum_id") or "")
    aid = str(alert.get("id") or "")
    if sid.endswith("-occupancy") or "occupancy" in sid or "-cong" in aid:
        return "occupancy"
    if sid.endswith("-power") or "weak" in aid:
        return "power"
    return "unknown"


def _forecast_alert_view(alert: dict[str, Any], criteria: dict[str, Any] | None = None) -> dict[str, Any]:
    criteria = criteria if isinstance(criteria, dict) else {}
    kind = _forecast_alert_kind(alert)
    threshold = alert.get("threshold") if isinstance(alert.get("threshold"), dict) else None
    if not threshold:
        if kind == "power":
            threshold = {"value": criteria.get("weak_power_dbm", _FORECAST_WEAK_POWER_DBM),
                         "unit": "dBm", "operator": "lt", "label": "弱覆盖阈值"}
        elif kind == "occupancy":
            threshold = {"value": criteria.get("congestion_occupancy_pct",
                                              _FORECAST_CONGESTION_OCC_PCT),
                         "unit": "%", "operator": "gt", "label": "拥塞阈值"}
    type_label = str(alert.get("type_label") or {
        "power": "弱覆盖风险", "occupancy": "拥塞风险",
    }.get(kind, "越阈风险"))
    return {
        "id": str(alert.get("id") or ""),
        "target": str(alert.get("target") or alert.get("ap") or ""),
        "kind": kind,
        "type_label": type_label,
        "title": str(alert.get("title") or ""),
        "summary": str(alert.get("summary") or ""),
        "severity": str(alert.get("severity") or "unknown"),
        "start": alert.get("start"),
        "end": alert.get("end"),
        "risk_state": str(alert.get("riskState") or alert.get("risk_state") or "predicted"),
        "spectrum_id": alert.get("spectrumId") or alert.get("spectrum_id"),
        "band_ids": list(alert.get("bandIds") or alert.get("band_ids") or []),
        "threshold": threshold,
    }


def _forecast_risk_view(data: dict[str, Any]) -> dict[str, Any]:
    risk = data.get("risk") if isinstance(data.get("risk"), dict) else {}
    criteria = risk.get("criteria") if isinstance(risk.get("criteria"), dict) else {}
    raw_alerts = risk.get("alerts") if isinstance(risk.get("alerts"), list) else data.get("alerts")
    alerts = [_forecast_alert_view(a, criteria) for a in (raw_alerts or []) if isinstance(a, dict)]
    level = str(risk.get("level") or "").lower()
    if level not in {"high", "medium", "low", "none", "unknown"}:
        rank = {"low": 1, "medium": 2, "high": 3}
        best, best_score = "unknown", -1
        for alert in alerts:
            sev = alert.get("severity")
            score = rank.get(sev, 0)
            if score > best_score:
                best, best_score = str(sev if sev else "unknown"), score
        level = best if alerts else "none"
    summary = str(risk.get("summary") or "").strip()
    if not summary:
        if alerts:
            names = "、".join(f"{a['target'] or '对象未明确'} {a['type_label']}" for a in alerts[:3])
            if len(alerts) > 3:
                names += f" 等 {len(alerts)} 项"
            summary = f"预测窗口内检出 {len(alerts)} 条越阈风险：{names}。"
        else:
            summary = "预测窗口内未命中越阈风险；按当前趋势外推，不代表未来一定正常。"
    return {"level": level, "alerts": alerts, "summary": summary, "criteria": criteria}


def _forecast_verdict(row: dict[str, Any]) -> dict[str, Any]:
    data = _row_data(row)
    dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
    statuses = {str(data.get("status") or "").lower(),
                str(data.get("data_status") or "").lower(),
                str(dq.get("data_status") or "").lower()}
    if statuses & {"insufficient_data", "no_data", "unavailable"}:
        base = _insufficient_verdict(row)
        base["label"] = "预测数据不足"
        base["summary"] = str(data.get("message") or base.get("summary") or "").strip()
        base["confidence_note"] = "当前没有足够的历史采样支撑预测，不能据此判断未来网络状态。"
        return base

    risk = _forecast_risk_view(data)
    alerts = risk["alerts"]
    window = _forecast_window_from_data(data)
    _, _, display = _primary_target(row, data)
    targets = sorted({a["target"] for a in alerts if a.get("target")})
    target = targets[0] if len(targets) == 1 else ("多个 AP" if targets else display)
    uncertainty = data.get("uncertainty") if isinstance(data.get("uncertainty"), dict) else {}
    confidence_note = str(uncertainty.get("confidence_note") or "").strip() or (
        "预警等级由历史趋势外推和越阈判据得到，不代表发生概率；预测结果不是未来实测。"
    )
    summary = risk["summary"]
    if window and window["start"] not in summary and window["end"] not in summary:
        summary = f"预测窗口 {_window_text(window)}：{summary}"

    if alerts:
        severity = risk["level"] if risk["level"] in {"high", "medium", "low"} else "medium"
        if len(alerts) == 1:
            first = alerts[0]
            label = f"{target or '网络'} 预计{first['type_label'].replace('风险', '')}风险"
        else:
            label = f"预测窗口内 {len(alerts)} 项越阈风险"
        current_state = "fault_active" if any(a.get("risk_state") == "ongoing" for a in alerts) else "unknown"
        return {
            "status": "performance_warning",
            "label": label,
            "target": target,
            "severity": severity,
            "current_state": current_state,
            "summary": summary,
            "confidence_note": confidence_note,
        }
    return {
        "status": "normal",
        "label": f"{display} 预测窗口未命中越阈风险",
        "target": target,
        "severity": "none",
        "current_state": "unknown",
        "summary": summary,
        "confidence_note": confidence_note,
    }


def _insufficient_verdict(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {
            "status": "insufficient_data", "label": "证据不足", "target": "",
            "severity": "unknown", "current_state": "unknown",
            "summary": "当前没有可用证据，无法给出可靠判断。",
            "confidence_note": "请检查时间窗口、对象编号或数据服务状态后重试。",
        }
    data = _row_data(row)
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    summary = str(data.get("reply") or detail.get("cause") or detail.get("reason") or "")
    if not summary:
        summary = "所选窗口内可用采样不足，无法给出可靠判断。"
    return {
        "status": "insufficient_data",
        "label": "证据不足",
        "target": _primary_target(row, data)[2] if data else "",
        "severity": "unknown",
        "current_state": "unknown",
        "summary": summary,
        "confidence_note": "现有数据不足以判断网络是否正常，请检查时间范围或对象过滤条件。",
    }


def _build_verdict(primary: dict[str, Any] | None) -> dict[str, Any]:
    if not primary:
        return _insufficient_verdict(None)
    tool = primary.get("tool_name")
    data = _row_data(primary)
    if tool == "forecast":
        return _forecast_verdict(primary)
    if tool == "fault_diagnosis":
        return _fault_verdict(primary)
    if tool == "query_kpi":
        return _query_kpi_verdict(primary)
    if tool == "run_registered_test":
        return _hypothesis_verdict(primary)
    return _info_verdict(primary)


# ============================ presentation.facts ============================
def _fault_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    window = _window_from_data(data)
    eid = _row_eid(row)
    object_id = _primary_ap(row)
    if not object_id:
        # 未指定 AP 且窗口正常时，按 ap_comparison 的第一个 AP 展示关键数据
        comp = detail.get("ap_comparison") or []
        if len(comp) == 1 and isinstance(comp[0], dict):
            object_id = str(comp[0].get("ap_id") or "")
    sc = data.get("sample_count")
    ap_rows = [c for c in (detail.get("ap_comparison") or []) if isinstance(c, dict)]
    if not object_id and len(ap_rows) == 1:
        object_id = str(ap_rows[0].get("ap_id") or "")
    primary_row = next((c for c in ap_rows if str(c.get("ap_id")) == object_id), None)
    if primary_row is None and len(ap_rows) == 1:
        primary_row = ap_rows[0]
        object_id = str(primary_row.get("ap_id") or object_id)

    is_anomaly = bool(detail.get("is_anomaly"))
    perf_hints = [h for h in (detail.get("performance_hints") or []) if isinstance(h, dict)]
    hint = next((h for h in perf_hints if str(h.get("ap_id")) == object_id), None)
    if hint is None and perf_hints:
        hint = perf_hints[0]
        if not object_id:
            object_id = str(hint.get("ap_id") or "")
        if primary_row is None:
            primary_row = next((c for c in ap_rows if str(c.get("ap_id")) == object_id), None)

    # 阈值与判定状态只取工具输出的 kpi_evidence / performance_hints.evidence
    evidence_map: dict[str, dict[str, Any]] = {}
    for ev in detail.get("kpi_evidence") or []:
        if isinstance(ev, dict) and ev.get("metric"):
            evidence_map[str(ev["metric"])] = dict(ev)
    if hint:
        for ev in hint.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("metric"):
                evidence_map[str(ev["metric"])] = dict(ev)

    # 基础指标键：主 AP 的 ap_comparison 字段 → 指标键
    base_fields = [
        ("rsrp_avg", "rsrp", "RSRP", "dBm", "RSRP 均值", "mean", 1),
        ("prb_avg", "prb_usage", "PRB", "%", "PRB 利用率", "mean", 1),
        ("thr_avg", "throughput", "吞吐量", "Mbps", "平均吞吐量", "mean", 1),
        ("sinr_avg", "sinr", "SINR", "dB", "SINR 均值", "mean", 1),
        ("weak_ratio", "weak_coverage_ratio", "弱覆盖采样占比", "%", "弱覆盖采样占比", "mean", 0),
        ("cong_ratio", "congestion_ratio", "拥塞采样占比", "%", "拥塞采样占比", "mean", 0),
    ]

    def base_fact(field: str, metric_key: str, metric_name: str, unit: str, label: str,
                  stat: str, digits: int) -> dict[str, Any] | None:
        if not primary_row or primary_row.get(field) is None:
            return None
        raw = _num(primary_row.get(field))
        if raw is None:
            return None
        ev = evidence_map.get(metric_key) or evidence_map.get(field)
        threshold_raw = _num(ev.get("threshold")) if ev else None
        assessment = "not_judged"
        op = "gt" if _metric_meta(metric_key).get("direction") == "higher" else "lt"
        thr_label = "判定阈值"
        if metric_key in _RATIO_BACK_KEYS:
            value_for_fact = raw
            if threshold_raw is not None and metric_key in {"weak_coverage_ratio", "congestion_ratio"}:
                thr_display = threshold_raw * 100.0
            elif threshold_raw is not None:
                thr_display = threshold_raw * 100.0
            else:
                thr_display = None
            if ev:
                status_txt = str(ev.get("status") or "")
                if not is_anomaly:
                    if status_txt in {"异常", "提示"}:
                        assessment = "warning"
                elif status_txt == "异常":
                    assessment = "critical"
                elif status_txt == "提示":
                    assessment = "warning"
                elif status_txt == "正常":
                    assessment = "normal"
                elif thr_display is not None:
                    assessment = _assess_by_threshold(value_for_fact * 100.0, thr_display,
                                                      _metric_meta(metric_key)["direction"])
            return _make_fact(
                eid=eid, tool="fault_diagnosis", object_type="ap", object_id=object_id,
                metric_key=metric_key, value=value_for_fact, window=window,
                metric=metric_name, label=label, unit="%", stat=stat,
                threshold_value=thr_display, threshold_operator=op, threshold_label=thr_label,
                assessment=assessment, sample_count=sc, percent=True,
                percent_floor=(metric_key == "sinr_low_share"), percent_digits=0,
            )
        value_for_fact = raw
        if ev:
            status_txt = str(ev.get("status") or "")
            if not is_anomaly:
                if status_txt in {"异常", "提示"}:
                    assessment = "warning"
                elif status_txt == "正常":
                    assessment = "normal"
            elif status_txt == "异常":
                assessment = "critical"
            elif status_txt == "提示":
                assessment = "warning"
            elif status_txt == "正常":
                assessment = "normal"
            elif threshold_raw is not None:
                assessment = _assess_by_threshold(value_for_fact, threshold_raw,
                                                  _metric_meta(metric_key)["direction"])
        return _make_fact(
            eid=eid, tool="fault_diagnosis", object_type="ap", object_id=object_id,
            metric_key=metric_key, value=value_for_fact, window=window,
            metric=metric_name, label=label, unit=unit, stat=stat,
            threshold_value=threshold_raw, threshold_operator=op, threshold_label=thr_label,
            assessment=assessment, sample_count=sc, digits=digits,
        )

    triggered: list[dict[str, Any]] = []
    added_metrics: set[str] = set()
    # 1) 先放触发判据的指标（kpi_evidence 顺序），保证 6 项截断不会漏掉主要依据
    for ev in (detail.get("kpi_evidence") or []) + (list(hint.get("evidence") or []) if hint else []):
        if not isinstance(ev, dict):
            continue
        mkey = str(ev.get("metric") or "")
        if mkey in added_metrics or mkey == "sample_count":
            continue
        raw_val = ev.get("avg_value", ev.get("value"))
        thr = _num(ev.get("threshold"))
        status_txt = str(ev.get("status") or "")
        meta = _metric_meta(mkey)
        if mkey in {"rsrp", "sinr", "throughput", "prb_usage", "weak_coverage_ratio", "congestion_ratio"}:
            field = {
                "rsrp": "rsrp_avg", "sinr": "sinr_avg", "throughput": "thr_avg",
                "prb_usage": "prb_avg", "weak_coverage_ratio": "weak_ratio",
                "congestion_ratio": "cong_ratio",
            }[mkey]
            fact = base_fact(
                field, mkey, meta["metric"], meta["unit"],
                meta["label"],
                "mean",
                1 if mkey in {"rsrp", "sinr", "throughput", "prb_usage"} else 0,
            )
            if fact:
                triggered.append(fact)
                added_metrics.add(mkey)
            continue
        if _num(raw_val) is None:
            continue
        assessment = "not_judged"
        if not is_anomaly:
            if status_txt in {"异常", "提示"}:
                assessment = "warning"
            elif status_txt == "正常":
                assessment = "normal"
        elif status_txt == "异常":
            assessment = "critical"
        elif status_txt == "提示":
            assessment = "warning"
        elif status_txt == "正常":
            assessment = "normal"
        if mkey in _RATIO_BACK_KEYS:
            fact = _make_fact(
                eid=eid, tool="fault_diagnosis", object_type="ap", object_id=object_id,
                metric_key=mkey, value=_num(raw_val), window=window,
                metric=meta["metric"], label=meta["label"], unit="%", stat="mean",
                threshold_value=(thr * 100.0 if thr is not None else None),
                threshold_operator="gt", threshold_label="判定阈值",
                assessment=assessment, sample_count=sc, percent=True,
                percent_floor=bool(meta.get("ratio_floor")), percent_digits=0,
            )
        else:
            fact = _make_fact(
                eid=eid, tool="fault_diagnosis", object_type="ap", object_id=object_id,
                metric_key=mkey, value=_num(raw_val), window=window,
                metric=meta["metric"], label=meta["label"], unit=meta["unit"], stat="mean",
                threshold_value=thr, threshold_operator="gt", threshold_label="判定阈值",
                assessment=assessment, sample_count=sc, digits=2,
            )
        if fact:
            triggered.append(fact)
            added_metrics.add(mkey)

    # 2) 再用基础指标补充上下文；若未指定 AP（整网正常窗口），每 AP 取 RSRP/SINR
    context: list[dict[str, Any]] = []
    if primary_row:
        for field, mkey, mname, unit, label, stat, digits in base_fields:
            if mkey in added_metrics:
                continue
            fact = base_fact(field, mkey, mname, unit, label, stat, digits)
            if fact:
                context.append(fact)
                added_metrics.add(mkey)
    elif not object_id and not is_anomaly and not perf_hints and len(ap_rows) > 1:
        for comp in ap_rows:
            ap_id = str(comp.get("ap_id") or "")
            if not ap_id:
                continue
            for field, mkey, mname, unit, label, stat, digits in (
                ("rsrp_avg", "rsrp", "RSRP", "dBm", "RSRP 均值", "mean", 1),
                ("sinr_avg", "sinr", "SINR", "dB", "SINR 均值", "mean", 1),
            ):
                raw = comp.get(field)
                if _num(raw) is None:
                    continue
                fact = _make_fact(
                    eid=eid, tool="fault_diagnosis", object_type="ap", object_id=ap_id,
                    metric_key=mkey, value=raw, window=window,
                    metric=mname, label=label, unit=unit, stat=stat,
                    assessment="not_judged", sample_count=None, digits=digits,
                )
                if fact:
                    context.append(fact)
    return triggered + context


def _query_kpi_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
    thresholds = data.get("thresholds") if isinstance(data.get("thresholds"), dict) else {}
    window = _window_from_data(data)
    eid = _row_eid(row)
    object_type, object_id, _ = _primary_target(row, data)
    sc = data.get("sample_count")
    facts: list[dict[str, Any]] = []
    order = ["rsrp", "sinr", "throughput", "prb_usage", "weak_coverage_ratio", "congestion_ratio"]
    for key in order:
        entry = metrics.get(key) if isinstance(metrics.get(key), dict) else {}
        mean = _num(entry.get("mean"))
        if mean is None:
            continue
        if key in {"weak_coverage_ratio", "congestion_ratio"}:
            thr_ratio = _num(thresholds.get(key, 0.05))
            thr_pct = thr_ratio * 100.0 if thr_ratio is not None else None
            ratio = mean if key in {"weak_coverage_ratio", "congestion_ratio"} else mean
            assessment = "not_judged"
            if thr_ratio is not None:
                assessment = "warning" if mean > thr_ratio else "normal"
            fact = _make_fact(
                eid=eid, tool="query_kpi", object_type=object_type, object_id=object_id,
                metric_key=key, value=mean, window=window,
                metric=_metric_meta(key)["metric"],
                label=_metric_meta(key)["label"], unit="%", stat="mean",
                threshold_value=thr_pct, threshold_operator="gt",
                threshold_label="明显劣化参考线", assessment=assessment,
                sample_count=sc, percent=True, percent_digits=0,
            )
            if fact:
                facts.append(fact)
            continue
        meta = _metric_meta(key)
        thr_key = "rsrp" if key == "rsrp" else ("sinr" if key == "sinr" else None)
        thr = _num(thresholds.get(thr_key)) if thr_key else None
        assessment = "not_judged"
        op = "lt"
        label = meta["label"]
        if key in {"rsrp", "sinr"}:
            if thr is None:
                thr = -100.0 if key == "rsrp" else 5.0
            assessment = "warning" if mean < thr else "normal"
            op = "lt"
            label = f"{label}（{key.upper()}）" if False else meta["label"]
        elif key == "prb_usage":
            label = "PRB 利用率"
        fact = _make_fact(
            eid=eid, tool="query_kpi", object_type=object_type, object_id=object_id,
            metric_key=key, value=mean, window=window,
            metric=meta["metric"], label=label, unit=meta["unit"], stat="mean",
            threshold_value=thr, threshold_operator=op,
            threshold_label="边界值" if thr is not None else "",
            assessment=assessment, sample_count=sc, digits=1,
        )
        if fact:
            facts.append(fact)
    return facts


def _compare_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return []
    cur = data.get("current_window") if isinstance(data.get("current_window"), dict) else {}
    base = data.get("baseline_window") if isinstance(data.get("baseline_window"), dict) else {}
    cur_metrics = cur.get("metrics") if isinstance(cur.get("metrics"), dict) else {}
    base_metrics = base.get("metrics") if isinstance(base.get("metrics"), dict) else {}
    comp = data.get("comparison") if isinstance(data.get("comparison"), dict) else {}
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    eid = _row_eid(row)
    object_type, object_id, _ = _primary_target(row, data)
    cur_window = _window_from_data({"effective_window": cur.get("effective")}) or _window_from_query_ref(ref)
    base_ref = {"start_time": ref.get("baseline_start"), "end_time": ref.get("baseline_end")}
    base_window = _window_from_data({"effective_window": base.get("effective")}) or _window_from_query_ref(base_ref) or _window_from_data(data)
    # 选变化幅度最大的至多 3 个指标（每个指标当前/基准各一条，总≤6）
    keys = []
    for key, info in comp.items():
        if isinstance(info, dict) and isinstance(cur_metrics.get(key), dict):
            pct = abs(_num(info.get("mean_change_pct")) or 0.0)
            keys.append((pct, key))
    if not keys:
        keys = [(0.0, k) for k in cur_metrics.keys()]
    keys.sort(key=lambda item: (-item[0], item[1]))
    facts: list[dict[str, Any]] = []
    for _, key in keys[:3]:
        cur_entry = cur_metrics.get(key) if isinstance(cur_metrics.get(key), dict) else {}
        base_entry = base_metrics.get(key) if isinstance(base_metrics.get(key), dict) else {}
        meta = _metric_meta(key)
        if _num(cur_entry.get("mean")) is not None:
            fact = _make_fact(
                eid=eid, tool="compare_windows", object_type=object_type, object_id=object_id,
                metric_key=key, value=cur_entry.get("mean"), window=cur_window,
                metric=meta["metric"], label=meta["label"], unit=cur_entry.get("unit") or meta["unit"],
                stat="mean", period="current_window", assessment="not_judged",
                sample_count=cur_entry.get("sample_count") or cur.get("sample_count"), digits=4,
            )
            if fact:
                facts.append(fact)
        if _num(base_entry.get("mean")) is not None:
            fact = _make_fact(
                eid=eid, tool="compare_windows", object_type=object_type, object_id=object_id,
                metric_key=key, value=base_entry.get("mean"), window=base_window,
                metric=meta["metric"], label=f"基准窗口 {meta['label']}",
                unit=base_entry.get("unit") or meta["unit"], stat="mean",
                period="baseline_window", assessment="not_judged",
                sample_count=base_entry.get("sample_count") or base.get("sample_count"), digits=4,
            )
            if fact:
                facts.append(fact)
    for period, win, src, label in (
        ("current_window", cur_window, cur, "当前窗口采样数"),
        ("baseline_window", base_window, base, "基准窗口采样数"),
    ):
        count = _num(src.get("sample_count"))
        if count is None:
            continue
        fact = _make_fact(
            eid=eid, tool="compare_windows", object_type=object_type, object_id=object_id,
            metric_key="sample_count", value=int(count), window=win,
            metric="采样数", label=label, unit="条", stat="count", period=period,
            assessment="not_judged", sample_count=count, digits=0,
        )
        if fact:
            facts.append(fact)
    return facts


def _hypothesis_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
    if not hyp:
        return []
    eid = _row_eid(row)
    object_type, object_id, _ = _primary_target(row, data)
    window = _window_from_hypothesis(hyp) or _window_from_data(data)
    metrics = hyp.get("metrics") if isinstance(hyp.get("metrics"), dict) else {}
    sc = metrics.get("sample_count")
    facts: list[dict[str, Any]] = []
    entries = list(hyp.get("support_evidence") or []) + list(hyp.get("refute_evidence") or [])
    for ev in entries:
        if not isinstance(ev, dict):
            continue
        mkey = str(ev.get("metric") or "")
        raw = ev.get("value")
        thr = _num(ev.get("threshold"))
        if _num(raw) is None or not mkey:
            continue
        meta = _metric_meta(mkey)
        direction = meta["direction"]
        relation = str(ev.get("relation") or "")
        assessment = _assess_with_relation(raw, thr, relation, direction)
        if mkey in _RATIO_BACK_KEYS:
            fact = _make_fact(
                eid=eid, tool="run_registered_test", object_type=object_type, object_id=object_id,
                metric_key=mkey, value=_num(raw), window=window,
                metric=meta["metric"], label=meta["label"], unit="%", stat="mean",
                threshold_value=(thr * 100.0 if thr is not None else None),
                threshold_operator=_relation_to_operator(relation),
                threshold_label="检验判据", assessment=assessment,
                sample_count=sc, percent=True, percent_floor=bool(meta.get("ratio_floor")),
                percent_digits=0,
            )
        else:
            fact = _make_fact(
                eid=eid, tool="run_registered_test", object_type=object_type, object_id=object_id,
                metric_key=mkey, value=_num(raw), window=window,
                metric=meta["metric"], label=meta["label"], unit=meta["unit"], stat="mean",
                threshold_value=thr, threshold_operator=_relation_to_operator(relation),
                threshold_label="检验判据", assessment=assessment,
                sample_count=sc, digits=3,
            )
        if fact:
            facts.append(fact)
    if len(facts) < 3:
        for mkey in ("rsrp_avg", "sinr_avg", "prb_avg", "throughput_avg"):
            raw = metrics.get(mkey)
            if _num(raw) is None:
                continue
            meta = _metric_meta(mkey)
            fact = _make_fact(
                eid=eid, tool="run_registered_test", object_type=object_type, object_id=object_id,
                metric_key=mkey, value=raw, window=window,
                metric=meta["metric"], label=meta["label"], unit=meta["unit"], stat="mean",
                assessment="not_judged", sample_count=sc, digits=3,
            )
            if fact:
                facts.append(fact)
    return facts


def _heatmap_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return []
    stats = data.get("value_stats") if isinstance(data.get("value_stats"), dict) else {}
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    eid = _row_eid(row)
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    scenario = str(ref.get("scenario") or "")
    window = _window_from_data(data)
    metric_key = str(data.get("metric") or "rsrp")
    meta = _metric_meta(metric_key)
    unit = str(data.get("unit") or meta["unit"])
    weak_thr = _num(summary.get("weak_threshold_dbm"))
    sc = data.get("sample_points")
    facts: list[dict[str, Any]] = []
    # 同一对象、同一指标只保留一条：网格值保留均值，另补弱覆盖网格数、采样网格数、网格总数
    mean_val = _num(stats.get("mean"))
    if mean_val is not None:
        assessment = "not_judged"
        if weak_thr is not None:
            assessment = "critical" if mean_val < weak_thr else "normal"
        fact = _make_fact(
            eid=eid, tool="get_heatmap", object_type="area", object_id=scenario,
            metric_key=metric_key, value=mean_val, window=window,
            metric=meta["metric"], label="网格均值", unit=unit, stat="mean",
            threshold_value=weak_thr, threshold_operator="lt",
            threshold_label="弱覆盖阈值" if weak_thr is not None else "",
            assessment=assessment, sample_count=sc, digits=4,
        )
        if fact:
            facts.append(fact)
    weak_ratio = _num(summary.get("weak_grid_ratio"))
    if weak_ratio is not None:
        fact = _make_fact(
            eid=eid, tool="get_heatmap", object_type="area", object_id=scenario,
            metric_key="weak_grid_ratio", value=weak_ratio, window=window,
            metric="弱覆盖网格占比", label="弱覆盖网格占比", unit="%", stat="",
            assessment="not_judged", sample_count=sc, percent=True,
        )
        if fact:
            facts.append(fact)
    count_entries = (
        ("weak_grid_count", "弱覆盖网格数", "个", summary.get("weak_grid_count")),
        ("sampled_grid_count", "有采样网格数", "个", summary.get("sampled_grid_count")),
        ("grid_count", "网格总数", "个", data.get("grid_count")),
    )
    for key, label, unit, raw in count_entries:
        val = _num(raw)
        if val is None:
            continue
        fact = _make_fact(
            eid=eid, tool="get_heatmap", object_type="area", object_id=scenario,
            metric_key=key, value=int(val), window=window,
            metric=label, label=label, unit=unit, stat="count",
            assessment="not_judged", sample_count=sc, digits=0,
        )
        if fact:
            facts.append(fact)
    return facts


def _spectrum_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return []
    stats = data.get("statistics") if isinstance(data.get("statistics"), dict) else {}
    power = stats.get("power_dbm") if isinstance(stats.get("power_dbm"), dict) else {}
    occ = stats.get("occupancy_pct") if isinstance(stats.get("occupancy_pct"), dict) else {}
    thresholds = data.get("thresholds") if isinstance(data.get("thresholds"), dict) else {}
    weak_thr = _num(thresholds.get("weak_power_dbm"))
    occ_thr = _num(thresholds.get("congestion_occupancy_pct"))
    window = _window_from_data(data)
    eid = _row_eid(row)
    object_type, object_id, _ = _primary_target(row, data)
    sc = (data.get("scope") or {}).get("samples") if isinstance(data.get("scope"), dict) else None
    facts: list[dict[str, Any]] = []

    def add(value_key: str, source: dict[str, Any], label: str, metric: str, unit: str,
            stat: str, thr: float | None, op: str, thr_label: str) -> None:
        val = _num(source.get(value_key))
        if val is None:
            return
        assessment = "not_judged"
        if thr is not None:
            assessment = _assess_by_threshold(val, thr, "lower" if op == "lt" else "higher")
        fact = _make_fact(
            eid=eid, tool="query_spectrum", object_type=object_type, object_id=object_id,
            metric_key="spectrum", value=val, window=window,
            metric=metric, label=label, unit=unit, stat=stat,
            threshold_value=thr, threshold_operator=op, threshold_label=thr_label,
            assessment=assessment, sample_count=sc, digits=4,
        )
        if fact:
            facts.append(fact)

    add("mean", power, "功率均值", "频谱功率", "dBm", "mean",
        weak_thr, "lt", "弱功率阈值")
    # 同一对象、同一指标、同一窗口只保留一条：占用率保留更能体现高占用尾部的 P95
    add("p95", occ, "占用率 P95", "频谱占用率", "%", "p95",
        occ_thr, "gt", "高占用阈值")
    # 越阈采样条数与采样总数（计数类事实，不使用指标阈值判级）
    counts = data.get("threshold_counts") if isinstance(data.get("threshold_counts"), dict) else {}
    extra = [
        ("congestion_occupancy_samples", "超阈值占用采样数",
         f"占用率高于 {_fmt_num(occ_thr, 1)}% 的采样条数", "条"),
        ("weak_power_samples", "弱功率采样数",
         f"功率低于 {_fmt_num(weak_thr, 1)} dBm 的采样条数", "条"),
    ]
    for key, label, metric, unit in extra:
        val = _num(counts.get(key))
        if val is None:
            continue
        fact = _make_fact(
            eid=eid, tool="query_spectrum", object_type=object_type, object_id=object_id,
            metric_key="spectrum", value=int(val), window=window,
            metric=metric, label=label, unit=unit, stat="count",
            assessment="not_judged", sample_count=sc, digits=0,
        )
        if fact:
            facts.append(fact)
    if facts:
        facts.append(_make_fact(
            eid=eid, tool="query_spectrum", object_type=object_type, object_id=object_id,
            metric_key="spectrum", value=int(sc), window=window,
            metric="频谱采样数", label="频谱采样数", unit="条", stat="count",
            assessment="not_judged", sample_count=sc, digits=0,
        ) or {})
        if facts[-1] == {}:
            facts.pop()
    return facts


def _topology_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return []
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    scenario = str(ref.get("scenario") or "")
    window = _window_from_data(data)
    eid = _row_eid(row)
    sc = (data.get("scope") or {}).get("samples") if isinstance(data.get("scope"), dict) else None
    facts: list[dict[str, Any]] = []
    for field, label, unit in (
        ("ap_count", "AP 数量", "个"),
        ("ue_count", "UE 数量", "个"),
        ("link_count", "连接数", "条"),
    ):
        val = detail.get(field)
        if _num(val) is None:
            continue
        fact = _make_fact(
            eid=eid, tool="get_topology", object_type="network", object_id=scenario,
            metric_key=field, value=int(val), window=window,
            metric=label, label=label, unit=unit, stat="",
            assessment="not_judged", sample_count=sc, digits=0,
        )
        if fact:
            facts.append(fact)
    return facts


def _plan_sim_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    ranking = data.get("ranking") or []
    if not isinstance(ranking, list) or not ranking or not isinstance(ranking[0], dict):
        return []
    top = ranking[0]
    before = top.get("before") if isinstance(top.get("before"), dict) else {}
    after = top.get("after") if isinstance(top.get("after"), dict) else {}
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    ap = str(ref.get("ap_id") or "")
    window = _window_from_data(data)
    eid = _row_eid(row)
    sc = (data.get("scope") or {}).get("samples") if isinstance(data.get("scope"), dict) else None
    facts: list[dict[str, Any]] = []
    for key, label, unit in (
        ("rsrp", "RSRP", "dBm"),
        ("throughput", "吞吐量", "Mbps"),
        ("prb_usage", "PRB", "%"),
    ):
        for prefix, src in (("优化前 ", before), ("优化后 ", after)):
            val = _num(src.get(key))
            if val is None:
                continue
            meta = _metric_meta(key)
            fact = _make_fact(
                eid=eid, tool="simulate_plan_candidates", object_type="ap", object_id=ap,
                metric_key=key, value=val, window=window,
                metric=meta["metric"], label=f"{prefix}{label}均值",
                unit=unit, stat="mean", assessment="not_judged",
                sample_count=sc, digits=2,
            )
            if fact:
                facts.append(fact)
    return facts


def _user_impact_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"}:
        return []
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    ap = str(ref.get("ap_id") or "")
    if not ap:
        ap = _primary_ap(row)
    window = _window_from_data(data)
    eid = _row_eid(row)
    sc = (data.get("scope") or {}).get("samples") if isinstance(data.get("scope"), dict) else None
    facts: list[dict[str, Any]] = []
    counts = [
        ("benefited_ues", "受益用户数"),
        ("degraded_ues", "受损用户数"),
        ("unknown_ues", "未知用户数"),
        ("unchanged_ues", "未变化用户数"),
    ]
    for field, label in counts:
        items = data.get(field)
        if isinstance(items, list):
            val = len(items)
        else:
            val = None
        if val is None:
            continue
        fact = _make_fact(
            eid=eid, tool="analyze_user_impact", object_type="ap", object_id=ap,
            metric_key=field, value=val, window=window,
            metric=label, label=label, unit="个", stat="",
            assessment="not_judged", sample_count=sc, digits=0,
        )
        if fact:
            facts.append(fact)
    effects = data.get("effects") if isinstance(data.get("effects"), dict) else {}
    for field, label, unit in (
        ("rsrp_db", "RSRP 变化", "dB"),
        ("prb_usage_pp", "PRB 变化", "百分点"),
    ):
        val = _num(effects.get(field))
        if val is None:
            continue
        fact = _make_fact(
            eid=eid, tool="analyze_user_impact", object_type="ap", object_id=ap,
            metric_key=field, value=val, window=window,
            metric=label, label=label, unit=unit, stat="",
            assessment="not_judged", sample_count=sc, digits=2,
            raw_display=True,
        )
        if fact:
            # 带符号展示变化量
            fact["value"] = ("+" if val > 0 else "") + _fmt_num(val, 2)
            facts.append(fact)
    return facts


def _forecast_facts(row: dict[str, Any]) -> list[dict[str, Any]]:
    data = _row_data(row)
    eid = _row_eid(row)
    dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
    if str(data.get("data_status") or dq.get("data_status") or "") in {"no_data", "insufficient_data"}:
        return []
    window = _forecast_window_from_data(data) or _requested_window_from_data(data)
    sample_count = data.get("sample_count")
    if sample_count is None:
        sample_count = dq.get("sample_count")
    sc = sample_count if isinstance(sample_count, (int, float)) and not isinstance(sample_count, bool) else None
    alerts = _forecast_risk_view(data)["alerts"]
    alert_by_target: dict[tuple[str, str], list[str]] = {}
    for alert in alerts:
        alert_by_target.setdefault((alert["target"], alert["kind"]), []).append(alert["severity"])
    facts: list[dict[str, Any]] = []

    metrics = data.get("metrics") if isinstance(data.get("metrics"), list) else []
    for metric in metrics:
        if not isinstance(metric, dict):
            continue
        source = str(metric.get("source") or "")
        label = str(metric.get("label") or metric.get("key") or "指标")
        unit = str(metric.get("unit") or "")
        object_id = str(metric.get("object_id") or "")
        object_type = str(metric.get("object_type") or "network")
        if source == "spectrum":
            key = str(metric.get("key") or "")
            is_power = key.endswith("power")
            value = metric.get("predicted_min") if is_power else metric.get("predicted_max")
            threshold = metric.get("threshold") if isinstance(metric.get("threshold"), dict) else None
            threshold_value = threshold.get("value") if threshold else None
            kind = "power" if is_power else "occupancy"
            severities = alert_by_target.get((object_id, kind), [])
            if severities and any(s in {"high", "critical"} for s in severities):
                assessment = "critical"
            elif severities or (threshold_value is not None and isinstance(value, (int, float))
                                and (value < threshold_value if is_power else value > threshold_value)):
                assessment = "warning"
            else:
                assessment = "normal"
            stat = "min" if is_power else "max"
            heading = "最低" if is_power else "最高"
            fact = _make_fact(
                eid=eid, tool="forecast", object_type=object_type, object_id=object_id or "network",
                metric_key=key or ("spectrum_power" if is_power else "spectrum_occupancy"),
                value=value, window=window, metric=label,
                label=f"{object_id or '网络'} 预测{heading}{label}",
                unit=unit, stat=stat, period="forecast_window",
                assessment=assessment,
                threshold_value=threshold_value if isinstance(threshold_value, (int, float)) else None,
                threshold_operator=str(threshold.get("operator") or ("lt" if is_power else "gt")) if threshold else "gt",
                threshold_label=str(threshold.get("label") or ("弱覆盖阈值" if is_power else "拥塞阈值")) if threshold else "",
                sample_count=sc, digits=2,
            )
        elif source == "impact":
            target_label = str(metric.get("target_label") or "全网")
            fact = _make_fact(
                eid=eid, tool="forecast", object_type=object_type, object_id=object_id or "network",
                metric_key=str(metric.get("key") or "impact"),
                value=metric.get("predicted_mean"), window=window, metric=label,
                label=f"{target_label} {label} 预测均值",
                unit=unit, stat="mean", period="forecast_window",
                assessment="not_judged", sample_count=sc, digits=2,
            )
        else:
            continue
        if fact:
            facts.append(fact)

    if not facts:
        for alert in alerts:
            start, end = str(alert.get("start") or ""), str(alert.get("end") or "")
            if not start or not end:
                continue
            span = f"{start[11:16] if len(start) >= 16 else start}–{end[11:16] if len(end) >= 16 else end}"
            threshold = alert.get("threshold") if isinstance(alert.get("threshold"), dict) else {}
            fact = _make_fact(
                eid=eid, tool="forecast", object_type="ap", object_id=alert["target"] or "network",
                metric_key=f"forecast_alert_{alert['kind']}", value=span, window=window,
                metric=alert["type_label"], label=f"{alert['target'] or '网络'} {alert['type_label']}时段",
                stat="range", period="forecast_window",
                assessment="critical" if alert.get("severity") in {"high", "critical"} else "warning",
                threshold_value=threshold.get("value") if isinstance(threshold.get("value"), (int, float)) else None,
                threshold_operator=str(threshold.get("operator") or ("lt" if alert["kind"] == "power" else "gt")),
                threshold_label=str(threshold.get("label") or alert["type_label"]),
                sample_count=sc, raw_display=True,
            )
            if fact:
                facts.append(fact)
    return facts[:6]


def _facts_for_row(row: dict[str, Any]) -> list[dict[str, Any]]:
    tool = row.get("tool_name")
    data = _row_data(row)
    if data.get("data_status") in {"no_data", "insufficient_data"} and tool not in {"forecast", "fault_diagnosis"}:
        return []
    if tool == "forecast":
        return _forecast_facts(row)
    if tool == "fault_diagnosis":
        return _fault_facts(row)
    if tool == "query_kpi":
        return _query_kpi_facts(row)
    if tool == "compare_windows":
        return _compare_facts(row)
    if tool == "run_registered_test":
        return _hypothesis_facts(row)
    if tool == "get_heatmap":
        return _heatmap_facts(row)
    if tool == "query_spectrum":
        return _spectrum_facts(row)
    if tool == "get_topology":
        return _topology_facts(row)
    if tool == "simulate_plan_candidates":
        return _plan_sim_facts(row)
    if tool == "analyze_user_impact":
        return _user_impact_facts(row)
    return []


def _build_facts(primary: dict[str, Any] | None, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not primary:
        return []
    facts = _facts_for_row(primary)
    # 主工具事实不足 3 项时，用其他成功工具的事实按优先级补充
    if len(_dedupe_facts(facts)) < 3:
        for row in rows:
            if row is primary or row.get("tool_name") == "retrieve_cases":
                continue
            for fact in _facts_for_row(row):
                facts.append(fact)
            if len(_dedupe_facts(facts)) >= 6:
                break
    return _number_facts(facts, limit=6)


# ============================ presentation.causes ============================
def _cause_rationale(hyp: dict[str, Any], status: str) -> str:
    support = hyp.get("support_evidence") or []
    refute = hyp.get("refute_evidence") or []
    missing = [str(x) for x in (hyp.get("missing_info") or []) if x]

    def fmt_entries(entries: Any) -> str:
        parts = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            note = str(item.get("note") or "").strip()
            if note:
                parts.append(note)
            else:
                metric = str(item.get("metric") or "")
                meta = _metric_meta(metric)
                parts.append(f"{meta['label']}={_fmt_num(item.get('value'), 3)}"
                             f"（判据 {item.get('relation', '')} {_fmt_num(item.get('threshold'), 2)}）")
        return "；".join(parts)

    if status == "supported":
        text = fmt_entries(support)
        return f"支持证据：{text}" if text else "当前窗口满足该注册检验判据。"
    if status == "refuted":
        text = fmt_entries(refute)
        return f"反驳证据：{text}" if text else "当前窗口数据不满足该假设判据。"
    if missing:
        return "缺少或处于临界：" + "；".join(missing)
    return "证据处于临界区，暂无法确认或排除该原因。"


def _causes_from_hypotheses(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest: dict[str, tuple[dict[str, Any], str]] = {}
    order: list[str] = []
    for row in rows:
        if row.get("tool_name") != "run_registered_test" or not _row_ok(row):
            continue
        data = _row_data(row)
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        if not hyp:
            continue
        hid = str(hyp.get("hypothesis_id") or hyp.get("test_id") or f"h-{len(order)}")
        if hyp.get("superseded_by"):
            continue
        if hid not in latest:
            order.append(hid)
        latest[hid] = (hyp, _row_eid(row))
    causes: list[dict[str, Any]] = []
    for hid in order:
        hyp, eid = latest[hid]
        status_raw = str(hyp.get("status") or "pending")
        if hyp.get("test_id") == "external" or hyp.get("verifiable") is False:
            status = "candidate"
        elif status_raw in {"supported", "refuted", "inconclusive"}:
            status = status_raw
        else:
            status = "inconclusive"
        statement = _hypothesis_statement(hyp)
        support_ids = [eid] if eid and hyp.get("support_evidence") else []
        against_ids = [eid] if eid and hyp.get("refute_evidence") else []
        if status == "supported":
            supporting, opposing = support_ids, []
        elif status == "refuted":
            supporting, opposing = [], against_ids
        else:
            supporting, opposing = support_ids, against_ids
        limitations = [str(x) for x in (hyp.get("missing_info") or []) if x]
        if status == "candidate":
            limitations.append("该原因为待核查线索，当前没有可用的注册检验可以验证。")
        elif status == "supported":
            limitations.append("检验成立仅表示当前窗口满足该判据，不能单独确认根因。")
        elif status == "refuted":
            limitations.append("反驳仅针对该条假设，不代表其他原因已排除。")
        causes.append({
            "statement": statement,
            "status": status,
            "rationale": _cause_rationale(hyp, status),
            "supporting_evidence_ids": supporting,
            "against_evidence_ids": opposing,
            "limitations": limitations,
        })
    return causes


def _causes_from_fault(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    causes: list[dict[str, Any]] = []
    for row in rows:
        if row.get("tool_name") != "fault_diagnosis" or not _row_ok(row):
            continue
        data = _row_data(row)
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        eid = _row_eid(row)
        for cand in detail.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            statement = str(cand.get("cause") or "").strip()
            if not statement:
                continue
            support = [str(x) for x in (cand.get("support_evidence") or []) if x]
            against = [str(x) for x in (cand.get("against_evidence") or []) if x]
            pending = [str(x) for x in (cand.get("pending_checks") or []) if x]
            parts = []
            if support:
                parts.append("支持线索：" + "；".join(support))
            if against:
                parts.append("反证/限制：" + "；".join(against))
            limitations = pending + ["规则候选原因，尚未经过注册假设检验或现场确认。"]
            causes.append({
                "statement": statement,
                "status": "candidate",
                "rationale": "。".join(parts) + ("。" if parts else ""),
                "supporting_evidence_ids": [eid] if eid and support else [],
                "against_evidence_ids": [eid] if eid and against else [],
                "limitations": limitations,
            })
        break
    return causes


def _build_causes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    causes = _causes_from_hypotheses(rows)
    if causes:
        return causes[:4]
    return _causes_from_fault(rows)[:4]


# ============================ plans / charts ============================
_EFFECT_META = {
    "rsrpDbm": ("RSRP", "dBm", "RSRP"),
    "sinrDb": ("SINR", "dB", "SINR"),
    "throughputMbps": ("吞吐量", "Mbps", "吞吐量"),
    "latencyMs": ("时延", "ms", "时延"),
    "packetLossPct": ("丢包率", "%", "丢包率"),
    "resourceUtilizationPct": ("PRB", "%", "PRB 利用率"),
}
_PARAM_LABEL = {
    "tilt": ("天线下倾角", "°"),
    "tx_power": ("发射功率", "dBm"),
    "beam_gain": ("波束增益", "dB"),
    "capacity": ("扩容载波", ""),
    "offload_pct": ("向邻区分流比例", "%"),
}


def _delta(before: Any, after: Any) -> float | None:
    b, a = _num(before), _num(after)
    if b is None or a is None:
        return None
    return round(a - b, 3)


def _normalize_param(name: str, current: Any, suggested: Any, unit: str = "") -> dict[str, Any]:
    label, default_unit = _PARAM_LABEL.get(name, (name, ""))
    return {
        "name": label,
        "current": current,
        "suggested": suggested,
        "unit": unit or default_unit,
    }


def _plan_from_v1(raw: dict[str, Any], eid: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    plan_id = str(raw.get("id") or "")
    sim = raw.get("simulation") if isinstance(raw.get("simulation"), dict) else {}
    params = []
    for p in raw.get("parameters") or []:
        if not isinstance(p, dict):
            continue
        params.append(_normalize_param(
            str(p.get("key") or p.get("id") or ""),
            p.get("currentValue"), p.get("suggestedValue"), str(p.get("unit") or ""),
        ))
    effects = []
    for metric in sim.get("metrics") or []:
        if not isinstance(metric, dict):
            continue
        key = str(metric.get("key") or "")
        meta = _EFFECT_META.get(key)
        if not meta:
            continue
        label, unit, metric_name = meta
        before, after = metric.get("before"), metric.get("after")
        effects.append({
            "metric": metric_name,
            "before": before,
            "after": after,
            "unit": unit,
            "delta": _delta(before, after),
        })
    obj_ids = [str(x) for x in (raw.get("objectIds") or []) if x]
    target_ap = obj_ids[0] if obj_ids else ""
    rationale = str(raw.get("description") or sim.get("summary") or "").strip()
    prerequisites = [str(x) for x in (raw.get("conditions") or []) if x]
    risks = [str(x) for x in (raw.get("tradeoffs") or []) if x]
    risks.extend(str(x) for x in (sim.get("limitations") or []) if x)
    return {
        "id": plan_id,
        "name": str(raw.get("name") or "候选方案"),
        "target_ap": target_ap,
        "parameters": params,
        "effects": effects,
        "rationale": rationale,
        "prerequisites": prerequisites,
        "risks": risks,
        "evidence_ids": [eid] if eid else [],
        "source": "fault_diagnosis",
    }


def _plans_from_forecast(data: dict[str, Any], eid: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    risk = data.get("risk") if isinstance(data.get("risk"), dict) else {}
    alerts = risk.get("alerts") if isinstance(risk.get("alerts"), list) else data.get("alerts")
    default_target = ""
    if isinstance(alerts, list):
        targets = sorted({str(a.get("target") or a.get("ap") or "") for a in alerts
                          if isinstance(a, dict) and (a.get("target") or a.get("ap"))})
        if len(targets) == 1:
            default_target = targets[0]
    for raw in data.get("plans") or []:
        if not isinstance(raw, dict):
            continue
        if isinstance(raw.get("effects"), list) and "target_ap" in raw:
            plan = {
                "id": str(raw.get("id") or f"forecast-plan-{len(out) + 1}"),
                "name": str(raw.get("name") or "候选方案"),
                "target_ap": str(raw.get("target_ap") or default_target),
                "parameters": list(raw.get("parameters") or []),
                "effects": list(raw.get("effects") or []),
                "rationale": str(raw.get("rationale") or ""),
                "prerequisites": [str(x) for x in (raw.get("prerequisites") or []) if x],
                "risks": [str(x) for x in (raw.get("risks") or []) if x],
            }
        else:
            plan = _plan_from_v1(raw, eid)
            if plan and not plan.get("target_ap"):
                plan["target_ap"] = default_target
        if plan:
            plan["source"] = "forecast"
            plan["evidence_ids"] = [eid] if eid else []
            out.append(plan)
    return out


def _plans_from_simulation(data: dict[str, Any], eid: str) -> list[dict[str, Any]]:
    ranking = data.get("ranking") or []
    units = data.get("units") if isinstance(data.get("units"), dict) else {}
    method = data.get("method") if isinstance(data.get("method"), dict) else {}
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    ap = str(ref.get("ap_id") or "")
    plans: list[dict[str, Any]] = []
    for item in ranking:
        if not isinstance(item, dict):
            continue
        changed = item.get("changed_parameters") if isinstance(item.get("changed_parameters"), dict) else {}
        params = []
        for key, change in changed.items():
            if not isinstance(change, dict):
                continue
            params.append(_normalize_param(
                str(key), change.get("from"), change.get("to"), str(units.get(key) or ""),
            ))
        before = item.get("before") if isinstance(item.get("before"), dict) else {}
        after = item.get("after") if isinstance(item.get("after"), dict) else {}
        effects = []
        for key, label in (
            ("rsrp", "RSRP"), ("sinr", "SINR"), ("throughput", "吞吐量"),
            ("latency", "时延"), ("packet_loss", "丢包率"), ("prb_usage", "PRB"),
        ):
            b, a = _num(before.get(key)), _num(after.get(key))
            if b is None or a is None:
                continue
            unit = str(units.get(key) or units.get(key + "_usage") or "")
            if not unit:
                unit = {
                    "rsrp": "dBm", "sinr": "dB", "throughput": "Mbps",
                    "latency": "ms", "packet_loss": "%", "prb_usage": "%",
                }[key]
            effects.append({
                "metric": label, "before": b, "after": a, "unit": unit,
                "delta": _delta(b, a),
            })
        benefit = _num(item.get("benefit_score"))
        risk_score = _num(item.get("risk_score"))
        rationale = f"同基线仿真排名第 {item.get('rank', '-')}"
        if benefit is not None:
            rationale += f"，收益分 {_fmt_num(benefit, 2)}"
        if risk_score is not None:
            rationale += f"，风险分 {_fmt_num(risk_score, 2)}"
        rationale += "。"
        plans.append({
            "id": str(item.get("candidate_id") or item.get("id") or f"plan-{len(plans) + 1}"),
            "name": str(item.get("name") or "候选方案"),
            "target_ap": ap,
            "parameters": params,
            "effects": effects,
            "rationale": rationale,
            "prerequisites": [str(x) for x in (method.get("assumptions") or []) if x],
            "risks": [str(x) for x in (method.get("limitations") or []) if x],
            "evidence_ids": [eid] if eid else [],
            "source": "simulate_plan_candidates",
        })
    return plans


def _plans_from_user_impact(data: dict[str, Any], eid: str) -> list[dict[str, Any]]:
    ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    ap = str(ref.get("ap_id") or "")
    params_in = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
    baseline = params_in.get("baseline") if isinstance(params_in.get("baseline"), dict) else {}
    target = params_in.get("target") if isinstance(params_in.get("target"), dict) else {}
    params = []
    for key in sorted(set(baseline.keys()) | set(target.keys())):
        if baseline.get(key) == target.get(key):
            continue
        params.append(_normalize_param(str(key), baseline.get(key), target.get(key)))
    effects_in = data.get("effects") if isinstance(data.get("effects"), dict) else {}
    effects = []
    for key, label, unit in (
        ("rsrp_db", "RSRP", "dB"), ("prb_usage_pp", "PRB", "百分点"),
    ):
        delta = _num(effects_in.get(key))
        if delta is not None:
            effects.append({
                "metric": label, "before": None, "after": None,
                "unit": unit, "delta": delta,
            })
    counts = {
        "受益": len(data.get("benefited_ues") or []),
        "受损": len(data.get("degraded_ues") or []),
        "未知": len(data.get("unknown_ues") or []),
        "未变化": len(data.get("unchanged_ues") or []),
    }
    return [{
        "id": f"impact-{ap or 'target'}",
        "name": f"{ap or '目标 AP'} 参数调整（用户影响分析）",
        "target_ap": ap,
        "parameters": params,
        "effects": effects,
        "rationale": "同基线用户影响：" + "、".join(f"{k} {v}" for k, v in counts.items()) + "。",
        "prerequisites": ["同一时间窗口、同一批采样，仅调整目标参数"],
        "risks": ["未知用户表示样本不足或影响方向冲突，需现场复核"],
        "evidence_ids": [eid] if eid else [],
        "source": "analyze_user_impact",
    }]


def _plan_signature(plan: dict[str, Any]) -> tuple[Any, ...]:
    params = tuple(sorted(
        (str(p.get("name")), str(p.get("suggested")))
        for p in (plan.get("parameters") or []) if isinstance(p, dict)
    ))
    return (plan.get("target_ap"), plan.get("name"), params)


def _plan_absent_reason(rows: list[dict[str, Any]], plans: list[dict[str, Any]]) -> str:
    if plans:
        return ""
    success = [row for row in rows if _row_ok(row)]
    if not success:
        return "当前没有可用数据，未生成处理方案。"
    primary = _primary_row({"evidence": rows})
    if primary:
        data = _row_data(primary)
        tool = primary.get("tool_name")
        if tool == "forecast":
            reason = str(data.get("plan_absent_reason") or "").strip()
            if reason:
                return reason
            if data.get("data_status") in {"no_data", "insufficient_data"}:
                return "预测数据不足，未生成处置方案。"
            if not _forecast_risk_view(data)["alerts"]:
                return "预测窗口未命中越阈风险，按规则不生成处置方案。"
            return "预测未返回可用处置方案。"
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return "数据不足，未生成方案。"
        if tool == "fault_diagnosis":
            detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
            reason = str(detail.get("plan_absent_reason") or "").strip()
            if reason:
                return reason
            if not detail.get("is_anomaly"):
                return "当前窗口未判定为故障，按规则不生成处置方案。"
            return "当前异常没有匹配到可执行的处置方案。"
        if tool == "simulate_plan_candidates":
            return "候选方案均未通过参数校验或数据不足，未生成可用方案。"
        if tool == "query_kpi":
            return "本次为指标查询，未生成处理方案。"
        if tool == "compare_windows":
            return "本次为时段对比，未生成处理方案。"
        if tool == "get_heatmap":
            return "本次为覆盖热力查询，未生成处理方案。"
        if tool == "query_spectrum":
            return "本次为频谱统计，未生成处理方案。"
        if tool == "get_topology":
            return "本次为连接关系查询，未生成处理方案。"
        if tool == "run_registered_test":
            return "本次为原因假设检验，未生成处理方案。"
        if tool == "retrieve_cases":
            return "本次为历史案例参考，未生成处理方案。"
    return "本次未生成可执行方案。"


def _collect_plans(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    plans: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    def add(plan: dict[str, Any] | None) -> None:
        if not plan:
            return
        sig = _plan_signature(plan)
        if sig in seen:
            return
        seen.add(sig)
        plans.append(plan)

    # 方案仿真排序结果优先（它本身就是按收益/风险排序的候选方案）
    for row in rows:
        if not _row_ok(row):
            continue
        tool = row.get("tool_name")
        data = _row_data(row)
        eid = _row_eid(row)
        if tool == "forecast":
            for plan in _plans_from_forecast(data, eid):
                add(plan)
        elif tool == "simulate_plan_candidates" and data.get("data_status") == "ok":
            for plan in _plans_from_simulation(data, eid):
                add(plan)
        elif tool == "fault_diagnosis" and data.get("data_status") == "ok":
            for raw in data.get("plans") or []:
                add(_plan_from_v1(raw, eid))
    # 没有候选方案仿真时，用户影响分析也可视为单方案评估
    if not plans:
        for row in rows:
            if row.get("tool_name") == "analyze_user_impact" and _row_ok(row):
                data = _row_data(row)
                if data.get("data_status") == "ok":
                    for plan in _plans_from_user_impact(data, _row_eid(row)):
                        add(plan)
    return plans[:5]


def build_plans(result: Any) -> dict[str, Any]:
    """返回 {'plans': [...], 'plan_absent_reason': str}。"""
    rows = _result_rows(result)
    plans = _collect_plans(rows)
    return {"plans": plans, "plan_absent_reason": _plan_absent_reason(rows, plans)}


def build_recommendations(plans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    recommendations: list[dict[str, Any]] = []
    for plan in plans:
        effect_parts = []
        for eff in plan.get("effects") or []:
            if not isinstance(eff, dict):
                continue
            label = eff.get("metric") or ""
            before, after, delta = eff.get("before"), eff.get("after"), eff.get("delta")
            unit = eff.get("unit") or ""
            if _is_num(before) and _is_num(after):
                text = f"{label} {_fmt_num(before, 2)}→{_fmt_num(after, 2)} {unit}"
                if _is_num(delta):
                    sign = "+" if float(delta) > 0 else ""
                    text += f"（{sign}{_fmt_num(delta, 2)}）"
            elif _is_num(delta):
                sign = "+" if float(delta) > 0 else ""
                text = f"{label} {sign}{_fmt_num(delta, 2)} {unit}"
            else:
                continue
            effect_parts.append(text)
            if len(effect_parts) >= 3:
                break
        targets = [str(plan.get("target_ap"))] if plan.get("target_ap") else []
        recommendations.append({
            "title": str(plan.get("name") or "候选方案"),
            "detail": str(plan.get("rationale") or ""),
            "targets": targets,
            "expected_effect": "；".join(effect_parts),
            "risk": "；".join(str(x) for x in (plan.get("risks") or [])[:2]),
            "evidence_ids": list(plan.get("evidence_ids") or []),
            "plan_id": str(plan.get("id") or ""),
        })
    return recommendations


def build_charts(result: Any) -> list[dict[str, Any]]:
    charts: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for row in _result_rows(result):
        if not _row_ok(row):
            continue
        tool = row.get("tool_name")
        data = _row_data(row)
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            continue
        eid = _row_eid(row)
        ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
        window = _window_from_data(data) or _window_from_query_ref(ref)
        ap = str(ref.get("ap_id") or _primary_ap(row) or "")
        scenario = str(ref.get("scenario") or "")

        def add(kind: str, object_type: str, object_id: str, metric: str, *,
                win: dict[str, Any] | None = None, series: Any = None,
                extra: dict[str, Any] | None = None) -> None:
            chart_window = win or window
            extra = extra or {}
            key = (kind, object_type, object_id, metric,
                   (chart_window or {}).get("start"), (chart_window or {}).get("end"),
                   extra.get("series_id"))
            if key in seen:
                return
            seen.add(key)
            chart: dict[str, Any] = {
                "kind": kind,
                "object_type": object_type,
                "object_id": object_id,
                "metric": metric,
                "window": chart_window,
                "evidence_ids": [eid] if eid else [],
            }
            if series is not None:
                chart["series"] = series
            for k, v in extra.items():
                if v is not None:
                    chart[k] = v
            charts.append(chart)

        if tool == "forecast":
            forecast_window = _forecast_window_from_data(data)
            items = data.get("series") if isinstance(data.get("series"), list) else []
            for item in items:
                if not isinstance(item, dict):
                    continue
                kind = str(item.get("kind") or "forecast_trend")
                if kind not in {"forecast_trend", "forecast_coverage"}:
                    kind = "forecast_trend"
                item_window = _forecast_window_from_data({"forecast_window": item.get("forecast_window")}) \
                    or forecast_window
                series = {
                    "history": list(item.get("history") or []),
                    "predicted": list(item.get("predicted") or []),
                    "forecast_window": item_window,
                }
                add(
                    kind,
                    str(item.get("object_type") or "network"),
                    str(item.get("object_id") or scenario or "network"),
                    str(item.get("metric") or item.get("target_label") or "预测指标"),
                    win=item_window,
                    series=series,
                    extra={
                        "series_id": item.get("id"),
                        "forecast_window": item_window,
                        "source": item.get("source"),
                        "unit": item.get("unit"),
                        "threshold": item.get("threshold"),
                        "criterion": item.get("criterion"),
                        "has_interval": item.get("has_interval"),
                        "related_alert_ids": item.get("related_alert_ids") or [],
                        "band_count": item.get("band_count"),
                    },
                )
        elif tool == "fault_diagnosis":
            detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
            trend = detail.get("hourly_trend")
            if trend:
                add("trend", "ap" if ap else "network", ap or scenario, "RSRP",
                    series=trend if isinstance(trend, (list, dict)) else None)
        elif tool == "query_kpi":
            add("trend", "ap" if ap else ("ue" if ref.get("user_id") else "network"),
                ap or str(ref.get("user_id") or scenario), "RSRP")
        elif tool == "compare_windows":
            cur = data.get("current_window") if isinstance(data.get("current_window"), dict) else {}
            base = data.get("baseline_window") if isinstance(data.get("baseline_window"), dict) else {}
            cur_metrics = cur.get("metrics") if isinstance(cur.get("metrics"), dict) else {}
            base_metrics = base.get("metrics") if isinstance(base.get("metrics"), dict) else {}
            comp = data.get("comparison") if isinstance(data.get("comparison"), dict) else {}
            requested = (data.get("parameters") or {}).get("metrics") if isinstance(data.get("parameters"), dict) else None
            metric_key = ""
            if isinstance(requested, list) and requested:
                metric_key = str(requested[0])
            elif cur_metrics:
                metric_key = sorted(cur_metrics.keys())[0]
            if metric_key:
                cur_win = _window_from_data({"effective_window": cur.get("effective")}) or window
                base_ref = {"start_time": ref.get("baseline_start"), "end_time": ref.get("baseline_end")}
                base_win = (_window_from_data({"effective_window": base.get("effective")})
                            or _window_from_query_ref(base_ref))
                compare_series = []
                for key in list(cur_metrics.keys())[:6]:
                    meta = _metric_meta(key)
                    c = cur_metrics.get(key) if isinstance(cur_metrics.get(key), dict) else {}
                    b = base_metrics.get(key) if isinstance(base_metrics.get(key), dict) else {}
                    change = comp.get(key) if isinstance(comp.get(key), dict) else {}
                    compare_series.append({
                        "metric": meta["metric"],
                        "label": meta["label"],
                        "unit": c.get("unit") or meta["unit"],
                        "current": {"mean": c.get("mean"), "sample_count": c.get("sample_count"),
                                    "window": cur_win},
                        "baseline": {"mean": b.get("mean"), "sample_count": b.get("sample_count"),
                                     "window": base_win},
                        "mean_change_pct": change.get("mean_change_pct"),
                    })
                add("comparison", "ap" if ap else ("ue" if ref.get("user_id") else "network"),
                    ap or str(ref.get("user_id") or scenario), _metric_meta(metric_key)["metric"],
                    extra={"series": {
                        "current_window": cur_win,
                        "baseline_window": base_win,
                        "metrics": compare_series,
                    }})
        elif tool == "get_heatmap":
            metric_key = str(data.get("metric") or "rsrp")
            add("coverage", "area", scenario, _metric_meta(metric_key)["metric"])
        elif tool == "query_spectrum":
            bands = data.get("bands") if isinstance(data.get("bands"), list) else []
            add("spectrum", "ap" if ap else "network", ap or scenario, "频谱",
                series={
                    "bands": bands,
                    "thresholds": data.get("thresholds") or {},
                    "threshold_counts": data.get("threshold_counts") or {},
                    "scope": data.get("scope") or {},
                })
        elif tool == "get_topology":
            add("connections", "network", scenario, "")
        elif tool == "simulate_plan_candidates":
            add("comparison", "ap", ap or scenario, "RSRP")
        elif tool == "analyze_user_impact":
            per_ue = data.get("per_ue") if isinstance(data.get("per_ue"), list) else []
            counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
            if not counts:
                counts = {
                    "benefited": len(data.get("benefited_ues") or []),
                    "degraded": len(data.get("degraded_ues") or []),
                    "unknown": len(data.get("unknown_ues") or []),
                    "unchanged": len(data.get("unchanged_ues") or []),
                }
            add("user_impact", "ap" if ap else "network", ap or scenario, "用户影响",
                series={
                    "counts": counts,
                    "per_ue": per_ue[:200],
                    "per_ue_total": len(per_ue),
                    "effects": data.get("effects") or {},
                })
        elif tool == "run_registered_test":
            hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
            if not hyp:
                continue
            object_type, object_id, _ = _primary_target(row, data)
            hyp_window = _window_from_hypothesis(hyp) or window
            add("hypothesis", object_type, object_id, str(hyp.get("title") or "原因假设"),
                win=hyp_window,
                series={
                    "hypothesis_id": hyp.get("hypothesis_id") or hyp.get("test_id"),
                    "title": hyp.get("title"),
                    "status": hyp.get("status"),
                    "metrics": hyp.get("metrics") or {},
                    "support_evidence": list(hyp.get("support_evidence") or [])[:20],
                    "refute_evidence": list(hyp.get("refute_evidence") or [])[:20],
                    "missing_info": list(hyp.get("missing_info") or [])[:10],
                    "window": hyp_window,
                })
    return charts


# ============================ presentation.limitations / data_quality / coverage ============================
def _normalize_requested_window(value: Any) -> dict[str, str] | None:
    if isinstance(value, dict) and value.get("start") and value.get("end"):
        return {"start": str(value["start"]), "end": str(value["end"])}
    if isinstance(value, (list, tuple)) and len(value) == 2 and value[0] and value[1]:
        return {"start": str(value[0]), "end": str(value[1])}
    return None


def _build_data_quality(primary: dict[str, Any] | None, rows: list[dict[str, Any]],
                         requested_window: dict[str, Any] | None) -> dict[str, Any]:
    requested_window = _normalize_requested_window(requested_window)
    if not primary:
        return {
            "requested_window": requested_window or None,
            "effective_window": None,
            "data_status": "no_data",
            "range_notice": "",
            "sample_count": None,
        }
    data = _row_data(primary)
    tool = primary.get("tool_name")
    query_ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
    req = requested_window or _window_from_query_ref(query_ref)
    eff = _forecast_history_window(data) if tool == "forecast" else _window_from_data(data)
    if tool == "forecast":
        dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
        eff = _forecast_history_window({"history_window": dq.get("effective_window")}) or eff
    notices: list[str] = []
    for row in rows:
        if not _row_ok(row):
            continue
        notice = str(_row_data(row).get("range_notice") or "").strip()
        if notice and notice not in notices:
            notices.append(notice)
    primary_status = str(data.get("data_status") or "ok")
    status = "ok"
    sample_count = _sample_count_for(tool, data)
    if primary_status in {"no_data", "insufficient_data"}:
        status = primary_status
    elif tool == "fault_diagnosis" and _fault_has_no_data(data):
        status = "no_data"
    elif sample_count == 0:
        status = "no_data"
    elif tool == "simulate_plan_candidates" and not (data.get("ranking") or []):
        status = "insufficient_data"
    elif (req and eff and tool != "forecast"
          and (str(req.get("start")) != eff.get("start") or str(req.get("end")) != eff.get("end"))):
        status = "clipped"
    elif any(k in "；".join(notices) for k in ("裁剪", "超出", "实际仅分析")):
        status = "clipped"
    return {
        "requested_window": req,
        "effective_window": eff,
        "data_status": status,
        "range_notice": "；".join(notices),
        "sample_count": sample_count,
    }


def _fault_has_no_data(data: dict[str, Any]) -> bool:
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    reason = str(detail.get("reason") or "")
    return (data.get("data_status") == "no_data"
            or (not detail.get("ap_comparison") and bool(reason)
                and any(k in reason for k in ("无采样", "无数据", "超出"))))


def _sample_count_for(tool: str | None, data: dict[str, Any]) -> int | None:
    if tool == "fault_diagnosis":
        sc = data.get("sample_count")
        if isinstance(sc, (int, float)) and not isinstance(sc, bool):
            return int(sc)
        if _fault_has_no_data(data):
            return 0
        return None
    if tool == "query_kpi":
        sc = data.get("sample_count")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    if tool == "compare_windows":
        cur = data.get("current_window") if isinstance(data.get("current_window"), dict) else {}
        sc = cur.get("sample_count")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    if tool == "forecast":
        dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
        sc = data.get("sample_count")
        if sc is None:
            sc = dq.get("sample_count")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    if tool == "get_heatmap":
        sc = data.get("sample_points")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    if tool in {"query_spectrum", "get_topology", "simulate_plan_candidates", "analyze_user_impact"}:
        scope = data.get("scope") if isinstance(data.get("scope"), dict) else {}
        sc = scope.get("samples")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    if tool == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        metrics = hyp.get("metrics") if isinstance(hyp.get("metrics"), dict) else {}
        sc = metrics.get("sample_count")
        return int(sc) if isinstance(sc, (int, float)) and not isinstance(sc, bool) else None
    return None


def _build_limitations(primary: dict[str, Any] | None, rows: list[dict[str, Any]],
                        data_quality: dict[str, Any], plans: list[dict[str, Any]],
                        causes: list[dict[str, Any]]) -> list[str]:
    limitations: list[str] = []

    def add(text: str) -> None:
        if text and text not in limitations:
            limitations.append(text)

    tools = {row.get("tool_name") for row in rows if _row_ok(row)}
    primary_tool = primary.get("tool_name") if primary else None
    if primary_tool == "forecast" and primary:
        data = _row_data(primary)
        for item in data.get("limitations") or []:
            add(str(item).replace("**", "").replace("`", "").strip())
        if not limitations:
            uncertainty = data.get("uncertainty") if isinstance(data.get("uncertainty"), dict) else {}
            note = str(uncertainty.get("confidence_note") or "").strip()
            if note:
                add(note)
            add("预测结果基于历史数据外推，不是未来实测。")
        dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
        if str(data.get("data_status") or dq.get("data_status") or "") in {"no_data", "insufficient_data"}:
            add("当前历史采样不足以支撑预测，未生成风险等级与处置方案。")
        return limitations

    if data_quality.get("data_status") == "clipped":
        add("请求时间窗口超出可用数据范围，已按实际有效区间分析。")
    if data_quality.get("data_status") == "no_data":
        add("当前窗口没有可用采样，无法判断网络是否正常。")
    elif data_quality.get("data_status") == "insufficient_data":
        add("当前窗口可用采样不足，无法给出可靠判断。")

    if "fault_diagnosis" in tools:
        detail = {}
        if primary_tool == "fault_diagnosis" and primary:
            detail = _row_data(primary).get("detail") or {}
        if detail.get("is_anomaly"):
            add("候选原因由当前窗口指标关联与规则评分生成，尚未经现场配置与外部干扰核查确认。")
        elif detail.get("performance_hints"):
            add("当前窗口仅达到性能提示，不代表已确诊故障；需持续观察并结合现场核查。")
        elif detail.get("ap_comparison"):
            add("本次仅基于当前窗口已采集指标与规则检查，未核查现场配置与外部干扰。")
    if "run_registered_test" in tools and causes:
        add("假设检验结论仅适用于当前窗口与注册判据，不等同于现场根因确认。")
    if "compare_windows" in tools:
        add("窗口对比基于描述性统计，未做显著性检验，不能单独据此判定故障。")
    if "get_heatmap" in tools:
        for row in rows:
            if row.get("tool_name") != "get_heatmap" or not _row_ok(row):
                continue
            data = _row_data(row)
            method = str(data.get("method_name") or "")
            if method != "kriging":
                add("覆盖网格当前由网格均值估算，未启用 Kriging，估计方差不可用。")
            else:
                add("覆盖网格值由当前窗口采样点 Kriging 插值得到，不等同于逐点实测。")
            break
    if "query_spectrum" in tools:
        add("频谱统计基于窗口内原始采样与内置阈值，未核查外部干扰源；占用率均值可能掩盖高占用时段。")
    if "get_topology" in tools:
        add("连接关系按窗口内采样去重，仅反映有采样记录的 AP-UE 关系。")
    if "retrieve_cases" in tools:
        add("历史案例仅作为排查线索，未纳入本次证据与数值核对。")
    if plans:
        sim_used = any(p.get("source") == "simulate_plan_candidates" for p in plans)
        if sim_used:
            add("方案效果为经验系数外推结果，不等同于信道模型或现场验证。")
        else:
            add("方案效果为仿真外推，实施前需结合现场验证与邻区影响评估。")
    if causes and "run_registered_test" not in tools:
        add("候选原因尚未经过注册假设检验，需进一步核查后再确认。")
    return limitations


def _build_coverage(rows: list[dict[str, Any]], plans: list[dict[str, Any]],
                     data_quality: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    checked: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not _row_ok(row):
            continue
        tool = str(row.get("tool_name") or "")
        if tool in seen:
            continue
        seen.add(tool)
        checked.append({"key": tool, "label": _TOOL_LABELS.get(tool, "分析检查")})
    if plans and "plan_simulation" not in seen:
        seen.add("plan_simulation")
        checked.append({"key": "plan_simulation", "label": "方案效果仿真"})

    not_checked: list[dict[str, str]] = []
    not_seen: set[str] = set()

    def add_unchecked(key: str, label: str) -> None:
        if key in seen or key in not_seen:
            return
        not_seen.add(key)
        not_checked.append({"key": key, "label": label})

    if data_quality.get("data_status") in {"no_data", "insufficient_data"}:
        add_unchecked("samples", "当前窗口充分采样")
    add_unchecked("site_config", "现场工参配置（倾角、功率、遮挡）")
    add_unchecked("field_verification", "现场实测复核")
    add_unchecked("external_interference", "外部干扰源排查")
    if "run_registered_test" not in seen:
        add_unchecked("registered_hypothesis", "注册假设检验")
    if "compare_windows" not in seen:
        add_unchecked("baseline_comparison", "基准窗口对比")
    return {"checked": checked, "not_checked": not_checked}


# ============================ 可读证据 ============================
def _evidence_window(row: dict[str, Any]) -> dict[str, str] | None:
    data = _row_data(row)
    if row.get("tool_name") == "forecast":
        return _forecast_window_from_data(data) or _requested_window_from_data(data)
    if row.get("tool_name") == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        return _window_from_hypothesis(hyp) or _requested_window_from_data(data)
    return _requested_window_from_data(data)


def _evidence_status(row: dict[str, Any]) -> str:
    if not _row_ok(row):
        return "error"
    data = _row_data(row)
    status = str(data.get("data_status") or "ok")
    if row.get("tool_name") == "fault_diagnosis" and _fault_has_no_data(data):
        return "no_data"
    if status in {"ok", "clipped", "no_data", "insufficient_data"}:
        return status
    return "ok"


def _evidence_targets(row: dict[str, Any]) -> list[dict[str, str]]:
    if not _row_ok(row):
        return []
    tool = str(row.get("tool_name") or "")
    data = _row_data(row)
    if tool == "retrieve_cases":
        return []
    object_type, object_id, _ = _primary_target(row, data)
    metrics: list[str] = []
    if tool == "fault_diagnosis":
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        for ev in list(detail.get("kpi_evidence") or [])[:3]:
            if isinstance(ev, dict) and ev.get("metric"):
                m = str(ev["metric"])
                meta = _metric_meta(m)
                if meta["metric"] not in metrics:
                    metrics.append(meta["metric"])
        if not metrics:
            metrics = ["RSRP"]
    elif tool == "query_kpi":
        metrics = ["RSRP"]
    elif tool == "compare_windows":
        params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        requested = params.get("metrics") if isinstance(params.get("metrics"), list) else []
        for m in requested[:3]:
            meta = _metric_meta(str(m))
            if meta["metric"] not in metrics:
                metrics.append(meta["metric"])
    elif tool == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        for ev in list(hyp.get("support_evidence") or []) + list(hyp.get("refute_evidence") or []):
            if isinstance(ev, dict) and ev.get("metric"):
                meta = _metric_meta(str(ev["metric"]))
                if meta["metric"] not in metrics:
                    metrics.append(meta["metric"])
    elif tool == "forecast":
        for item in data.get("metrics") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "")
            label = str(item.get("label") or "")
            metric = ""
            if key.endswith("power") or "功率" in label or "弱覆盖" in label:
                metric = "频谱功率"
            elif key.endswith("occupancy") or "占用" in label or "拥塞" in label:
                metric = "频谱占用率"
            elif "sinr" in key.lower() or "SINR" in label:
                metric = "SINR"
            elif "throughput" in key.lower() or "吞吐" in label:
                metric = "吞吐量"
            if metric and metric not in metrics:
                metrics.append(metric)
        if not metrics:
            metrics = ["频谱功率"]
    elif tool == "get_heatmap":
        metrics = [_metric_meta(str(data.get("metric") or "rsrp"))["metric"]]
    elif tool == "query_spectrum":
        metrics = ["频谱功率", "频谱占用率"]
    elif tool == "simulate_plan_candidates":
        metrics = ["RSRP", "吞吐量", "PRB"]
    elif tool == "analyze_user_impact":
        metrics = ["RSRP", "PRB"]
    elif tool == "get_topology":
        metrics = [""]
    if not metrics:
        metrics = [""]
    return [{"object_type": object_type, "object_id": object_id, "metric": m}
            for m in metrics[:3]]


def _evidence_title(row: dict[str, Any]) -> str:
    tool = str(row.get("tool_name") or "")
    data = _row_data(row)
    label = _TOOL_LABELS.get(tool, "分析步骤")
    if not _row_ok(row):
        return f"{label}未完成"
    object_type, object_id, display = _primary_target(row, data)
    if tool == "forecast":
        if display and display not in {"网络", "network"}:
            return f"{display} 预测研判"
        return "预测研判"
    if tool == "get_heatmap":
        metric = _metric_meta(str(data.get("metric") or "rsrp"))["metric"]
        return f"{display or '区域'} {metric}覆盖热力"
    if tool == "get_topology":
        return f"{display or '网络'} 连接关系"
    if tool == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        return f"{display or '对象'} {hyp.get('test_name') or '原因假设检验'}"
    if tool == "retrieve_cases":
        return "历史相似案例参考"
    if display and display not in {"网络", "network"}:
        return f"{display} {label}"
    return label


def _evidence_summary(row: dict[str, Any]) -> str:
    if not _row_ok(row):
        return "该步骤未取得可用结果。"
    tool = str(row.get("tool_name") or "")
    data = _row_data(row)
    detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
    if tool == "forecast":
        dq = data.get("data_quality") if isinstance(data.get("data_quality"), dict) else {}
        if str(data.get("data_status") or dq.get("data_status") or "") in {"no_data", "insufficient_data"}:
            return str(data.get("message") or "历史采样不足，暂无法给出可靠预测。").strip()
        win = _forecast_window_from_data(data)
        risk = _forecast_risk_view(data)
        prefix = f"预测窗口 {_window_text(win)}：" if win else ""
        return f"{prefix}{risk['summary']}".strip()
    if tool == "fault_diagnosis":
        if _fault_has_no_data(data):
            return str(detail.get("cause") or data.get("reply") or "该窗口没有可用采样。").strip()
        if detail.get("is_anomaly"):
            cause = str(detail.get("cause") or "").strip()
            target = _primary_ap(row)
            anomaly = str(detail.get("anomaly_type") or "异常")
            text = f"{target + ' ' if target else ''}判定为{anomaly}"
            if cause:
                text += f"：{cause}"
            return text if text.endswith(("。", "！", "？")) else text + "。"
        perf_hints = detail.get("performance_hints") or []
        if perf_hints and isinstance(perf_hints[0], dict):
            ap = str(perf_hints[0].get("ap_id") or "")
            cause = str(perf_hints[0].get("cause") or "").strip()
            text = f"{ap + ' ' if ap else ''}存在性能提示"
            if cause:
                text += f"：{cause}"
            return text if text.endswith(("。", "！", "？")) else text + "。"
        comp = detail.get("ap_comparison") or []
        if comp:
            parts = []
            for item in comp[:3]:
                if not isinstance(item, dict):
                    continue
                ap = item.get("ap_id") or ""
                rsrp = _num(item.get("rsrp_avg"))
                sinr = _num(item.get("sinr_avg"))
                if rsrp is not None and sinr is not None:
                    parts.append(f"{ap} RSRP 均值 {_fmt_num(rsrp, 1)} dBm、SINR 均值 {_fmt_num(sinr, 1)} dB")
            if parts:
                return "未检测到达到故障判据的异常：" + "；".join(parts) + "。"
        return str(detail.get("cause") or "未检测到明显异常。").strip()
    if tool == "query_kpi":
        return str(data.get("reply") or "指标查询结果已生成。").strip()
    if tool == "compare_windows":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "窗口对比数据不足。").strip()
        return str(data.get("reply") or "窗口对比结果已生成。").strip()
    if tool == "run_registered_test":
        hyp = data.get("hypothesis") if isinstance(data.get("hypothesis"), dict) else {}
        status = str(hyp.get("status") or "pending")
        status_cn = {"supported": "证据支持", "refuted": "证据反驳",
                     "inconclusive": "证据不足", "pending": "待检验"}.get(status, status)
        statement = _hypothesis_statement(hyp)
        rationale = _cause_rationale(hyp, status)
        if rationale:
            return f"「{statement}」{status_cn}：{rationale}"
        return f"「{statement}」{status_cn}。"
    if tool == "get_heatmap":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "覆盖热力没有可用数据。").strip()
        stats = data.get("value_stats") if isinstance(data.get("value_stats"), dict) else {}
        metric = _metric_meta(str(data.get("metric") or "rsrp"))["metric"]
        unit = str(data.get("unit") or "")
        ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
        scenario = ref.get("scenario") or "区域"
        method_name = str(data.get("method_name") or "")
        method_cn = "Kriging 插值" if method_name == "kriging" else "网格均值"
        summary_obj = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        weak = summary_obj.get("weak_grid_count")
        text = (f"{scenario} {metric} 覆盖网格（{method_cn}）均值 {_fmt_num(stats.get('mean'), 4)} {unit}，"
                f"最低 {_fmt_num(stats.get('min'), 4)} {unit}，最高 {_fmt_num(stats.get('max'), 4)} {unit}。")
        if weak is not None:
            text += f"弱覆盖网格 {weak} 个。"
        return text
    if tool == "query_spectrum":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "频谱查询没有可用数据。").strip()
        stats = data.get("statistics") if isinstance(data.get("statistics"), dict) else {}
        power = stats.get("power_dbm") if isinstance(stats.get("power_dbm"), dict) else {}
        occ = stats.get("occupancy_pct") if isinstance(stats.get("occupancy_pct"), dict) else {}
        thresholds = data.get("thresholds") if isinstance(data.get("thresholds"), dict) else {}
        counts = data.get("threshold_counts") if isinstance(data.get("threshold_counts"), dict) else {}
        scope = data.get("scope") if isinstance(data.get("scope"), dict) else {}
        subject = _primary_target(row, data)[2]
        return (f"{subject} 共 {scope.get('samples', '-')} 条频谱采样，功率均值 {_fmt_num(power.get('mean'), 4)} dBm、"
                f"占用率均值 {_fmt_num(occ.get('mean'), 4)}%；低于 {_fmt_num(thresholds.get('weak_power_dbm'), 1)} dBm 的 "
                f"{counts.get('weak_power_samples', 0)} 条，高于 {_fmt_num(thresholds.get('congestion_occupancy_pct'), 1)}% 的 "
                f"{counts.get('congestion_occupancy_samples', 0)} 条。")
    if tool == "get_topology":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "拓扑查询没有可用数据。").strip()
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
        scenario = ref.get("scenario") or "网络"
        return (f"{scenario} 共 {detail.get('ap_count', 0)} 个 AP、{detail.get('ue_count', 0)} 个 UE、"
                f"{detail.get('link_count', 0)} 条连接，节点 {detail.get('node_count', 0)} 个。")
    if tool == "simulate_plan_candidates":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "方案仿真数据不足。").strip()
        ranking = data.get("ranking") or []
        params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        if not ranking:
            return str(data.get("reply") or "没有通过参数校验的候选方案。").strip()
        top = ranking[0] if isinstance(ranking[0], dict) else {}
        ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
        ap = ref.get("ap_id") or "目标 AP"
        effects = top.get("effects") if isinstance(top.get("effects"), dict) else {}
        rsrp_delta = _num(effects.get("rsrp_db"))
        text = (f"{ap} 共评估 {params.get('candidate_count', len(ranking))} 个候选方案，"
                f"{params.get('valid_count', len(ranking))} 个有效；排序第一为「{top.get('name', '-')}」")
        if _is_num(top.get("benefit_score")):
            text += f"（收益分 {_fmt_num(top.get('benefit_score'), 2)}"
            if rsrp_delta is not None:
                sign = "+" if rsrp_delta > 0 else ""
                text += f"，RSRP 变化 {sign}{_fmt_num(rsrp_delta, 2)} dB"
            text += "）"
        return text + "。"
    if tool == "analyze_user_impact":
        if data.get("data_status") in {"no_data", "insufficient_data"}:
            return str(data.get("reply") or "用户影响分析数据不足。").strip()
        ref = data.get("query_ref") if isinstance(data.get("query_ref"), dict) else {}
        ap = ref.get("ap_id") or "目标 AP"
        return (f"{ap} 同基线仿真用户影响：受益 {len(data.get('benefited_ues') or [])}、"
                f"受损 {len(data.get('degraded_ues') or [])}、未知 {len(data.get('unknown_ues') or [])}、"
                f"未变化 {len(data.get('unchanged_ues') or [])}。")
    if tool == "retrieve_cases":
        total = data.get("total", len(data.get("cases") or []))
        return f"检索到 {total} 条历史相似案例，仅作线索参考，未纳入本次证据与数值核对。"
    return str(data.get("reply") or "该步骤已完成。").strip()


def build_readable_evidence(result: Any) -> list[dict[str, Any]]:
    """返回按 evidence_id 索引的可读证据元数据列表（供 api.py 合并进 data.evidence）。"""
    meta: list[dict[str, Any]] = []
    for row in _result_rows(result):
        eid = _row_eid(row)
        meta.append({
            "id": eid,
            "evidence_id": eid,
            "title": _evidence_title(row),
            "summary": _evidence_summary(row),
            "window": _evidence_window(row),
            "data_status": _evidence_status(row),
            "targets": _evidence_targets(row),
        })
    return meta


# ============================ 对外入口 ============================
def build_presentation(result: Any, *, question: str = "",
                       requested_window: dict[str, Any] | None = None) -> dict[str, Any]:
    """确定性组装 data.presentation；结果只依赖工具结构化输出，不调用 LLM。"""
    rows = _result_rows(result)
    primary = _primary_row(result)
    verdict = _build_verdict(primary)
    facts = _build_facts(primary, rows)
    causes = _build_causes(rows)
    plan_bundle = build_plans({"evidence": rows})
    plans = plan_bundle["plans"]
    recommendations = build_recommendations(plans)
    data_quality = _build_data_quality(primary, rows, requested_window)
    limitations = _build_limitations(primary, rows, data_quality, plans, causes)
    coverage = _build_coverage(rows, plans, data_quality)
    return {
        "verdict": verdict,
        "facts": facts,
        "causes": causes,
        "limitations": limitations,
        "recommendations": recommendations,
        "data_quality": data_quality,
        "coverage": coverage,
    }


def build_presentation_payload(result: Any, *, question: str = "",
                               requested_window: dict[str, Any] | None = None) -> dict[str, Any]:
    """一次返回 api.py 所需的全部展示层字段。"""
    rows = _result_rows(result)
    plan_bundle = build_plans({"evidence": rows})
    return {
        "presentation": build_presentation(result, question=question,
                                           requested_window=requested_window),
        "evidence_meta": build_readable_evidence({"evidence": rows}),
        "plans": plan_bundle["plans"],
        "plan_absent_reason": plan_bundle["plan_absent_reason"],
        "charts": build_charts({"evidence": rows}),
    }