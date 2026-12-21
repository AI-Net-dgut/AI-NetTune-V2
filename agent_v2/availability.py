"""独立 V2 接口的缺样本结果。仅采信同一请求下的明确工具状态。"""
from .hypothesis import MIN_SAMPLES

_LABELS = {
    "query_kpi": "网络指标查询", "fault_diagnosis": "故障研判",
    "get_heatmap": "热力分布", "get_topology": "连接关系",
    "query_spectrum": "频谱统计", "compare_windows": "时段对比",
    "simulate_plan_candidates": "方案仿真", "analyze_user_impact": "用户影响分析",
    "run_registered_test": "原因核查",
}


def _status(tool, data):
    state = data.get("data_status")
    if tool == "run_registered_test" and state == "ok":
        h = data.get("hypothesis") or {}
        if isinstance(h, dict) and h.get("status") == "inconclusive" and h.get("verifiable") is True:
            metrics = h.get("metrics")
            n = metrics.get("sample_count") if isinstance(metrics, dict) else None
            if type(n) is int and 0 <= n < MIN_SAMPLES:
                return "insufficient_data"
    return state


def insufficient_response(req, result):
    """不能把一次无数据扩大到整次任务，也不能掩盖异常、步数耗尽或窗口错配。"""
    rows = result.get("evidence")
    if not rows or result["status"] not in ("success", "validation_failed"):
        return None
    start, end = req.window_start, req.window_end
    checked, states, windows, notices, targets = {}, [], [], [], set()
    sample_count = None
    for row in rows:
        tool, data = row["tool_name"], row.get("data")
        if row["status"] != "success" or tool not in _LABELS or not isinstance(data, dict):
            return None
        if data.get("status") in ("error", "failed") or data.get("error"):
            return None
        state = _status(tool, data)
        if state not in ("no_data", "insufficient_data"):
            return None
        if len(rows) == 1 and tool == "run_registered_test":
            hyp = data.get("hypothesis")
            metrics = hyp.get("metrics") if isinstance(hyp, dict) else None
            n = metrics.get("sample_count") if isinstance(metrics, dict) else None
            if type(n) is int and n >= 0:
                sample_count = n
        ref = data.get("query_ref")
        args = row.get("arguments") or {}
        if not isinstance(ref, dict) or (ref.get("start_time"), ref.get("end_time")) != (start, end):
            return None
        if ref.get("scenario", req.scenario) != req.scenario:
            return None
        if args.get("win_start", start) != start or args.get("win_end", end) != end:
            return None
        for key in ("ap_id", "user_id"):
            if args.get(key) and ref.get(key) != args[key]:
                return None
        target = ref.get("user_id") or ref.get("ap_id")
        if isinstance(target, str):
            targets.add(target)
        eff = data.get("effective_window")
        if eff is not None:
            if not isinstance(eff, dict):
                return None
            a, b = eff.get("start"), eff.get("end")
            if not (isinstance(a, str) and isinstance(b, str) and start <= a <= b <= end):
                return None
            eff = {"start": a, "end": b}
        windows.append(eff)
        checked[tool] = {"key": tool, "label": _LABELS[tool]}
        states.append(state)
        notice = data.get("range_notice")
        if isinstance(notice, str) and notice and notice not in notices:
            notices.append(notice)
    empty = all(state == "no_data" for state in states)
    text = ("所选窗口内没有可用采样，请调整时间或查询对象。" if empty else
            "有效采样不足，暂时无法给出可靠判断，请调整时间窗口。")
    if "compare_windows" in checked:
        text = "当前窗口或基准窗口缺少有效采样，暂时无法比较，请调整时间窗口。"
    return {
        "verdict": {"status": "insufficient_data", "label": "数据不足", "severity": "unknown",
                    "current_state": "unknown", "target": next(iter(targets)) if len(targets) == 1 else None,
                    "summary": text, "confidence_note": "现有数据不足以判断网络是否正常。"},
        "facts": [], "causes": [], "limitations": [text], "recommendations": [],
        "data_quality": {"requested_window": {"start": start, "end": end},
                         "effective_window": windows[0] if all(w == windows[0] for w in windows) else None,
                         "data_status": "no_data" if empty else "insufficient_data",
                         "sample_count": 0 if empty else sample_count, "range_notice": "；".join(notices)},
        "coverage": {"checked": list(checked.values()), "not_checked": []},
    }
