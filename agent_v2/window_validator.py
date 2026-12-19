"""单时段 KPI 与故障研判的引用窗口校验。时间按项目本地时钟处理。"""
from datetime import datetime
import re

_STAMP = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?"
_PAIR = re.compile(rf"({_STAMP})\s*(?:到|至|~|～|—|-)\s*({_STAMP})(?![\d:+Z-])")
_TOOLS = {"query_kpi", "fault_diagnosis", "query_spectrum", "get_topology", "get_heatmap"}


def _stamp(value):
    if not isinstance(value, str) or not re.fullmatch(_STAMP, value):
        raise ValueError("需要完整的本地日期和时分")
    return datetime.fromisoformat(value).isoformat(sep=" ")


def _window(start, end):
    lo, hi = _stamp(start), _stamp(end)
    if lo > hi:
        raise ValueError("起始时间晚于结束时间")
    return lo, hi


def _request(text, context):
    windows = {_window(*pair) for pair in _PAIR.findall(text)}
    for a, b in (("win_start", "win_end"), ("window_start", "window_end")):
        if context.get(a) is not None or context.get(b) is not None:
            windows.add(_window(context.get(a), context.get(b)))
    if len(windows) > 1:
        raise ValueError("请求包含多个不同窗口，请分开查询或使用专用对比工具")
    return next(iter(windows), None)


def _check(item, expected, row):
    data = item.get("data") or {}
    detail = data.get("detail") or {}
    ref = data.get("query_ref") or {}
    args = item.get("arguments") or {}
    if not all(isinstance(x, dict) for x in (detail, ref, args)):
        raise ValueError("时间字段结构错误")
    if data.get("data_status") in ("no_data", "insufficient_data", "error") or any(
        x in str(detail.get("reason", "")) for x in ("无采样", "无数据", "超出数据范围")
    ) or (item["tool_name"] == "query_kpi" and "未找到" in str(data.get("reply", ""))):
        raise ValueError("该时段无可用采样或超出支持范围")
    start = ref.get("start_time") or ref.get("win_start")
    end = ref.get("end_time") or ref.get("win_end")
    if start is None and end is None and not expected and not any(
        args.get(k) is not None for k in ("win_start", "win_end")
    ) and not detail.get("range_notice") and not detail.get("data_range"):
        return None
    query = _window(start, end)
    row["query"] = query
    for i, key in enumerate(("win_start", "win_end")):
        if args.get(key) is not None and _stamp(args[key]) != query[i]:
            raise ValueError("调用参数与 query_ref 不一致")
    if expected and query != expected:
        raise ValueError("查询窗口与用户请求不一致")
    bounds = detail.get("data_range") or data.get("data_range")
    if bounds is not None:
        if not isinstance(bounds, dict):
            raise ValueError("支持范围格式错误")
        lo, hi = _window(bounds.get("start"), bounds.get("end"))
        row["supported"] = (lo, hi)
        overlap = max(lo, query[0]), min(hi, query[1])
        if overlap[0] > overlap[1]:
            raise ValueError("查询完全超出数据范围")
        row["intersection"] = overlap
        if overlap != query:
            raise ValueError("查询只覆盖部分时段，不能作为整段证据")
    if detail.get("range_notice") or data.get("range_notice"):
        raise ValueError("后端返回范围提示，无法确认完整覆盖")
    actual = data.get("effective_window") or detail.get("effective_window")
    if actual is not None:
        if not isinstance(actual, dict) or _window(actual.get("start"), actual.get("end")) != query:
            raise ValueError("实际分析时段与查询不一致")
        row["coverage"] = "effective_window"
    else:
        row["coverage"] = "bounds" if bounds else "query_ref_only"
    return query


def validate_window(check, answer, evidence, user_request, context):
    """仅审核已引用的成功证据。保留原引用与数值校验错误。"""
    if not isinstance(check, dict) or not isinstance(check.get("ok"), bool):
        return check
    ids = set(check.get("valid_evidence") or []) & set(check.get("cited_evidence") or [])
    items = [e for e in evidence if e.get("evidence_id") in ids
             and e.get("tool_name") in _TOOLS and e.get("status") == "success"]
    rows, problems, windows = [], [], set()
    expected = None
    try:
        if items:
            expected = _request(user_request, context or {})
    except ValueError as exc:
        problems.append(str(exc))
    for item in items:
        row = {"id": item["evidence_id"], "tool": item["tool_name"]}
        rows.append(row)
        try:
            query = _check(item, expected, row)
            if query:
                windows.add(query)
            row["status"] = "matched" if query else "not_checked"
        except (ValueError, TypeError, AttributeError) as exc:
            row["status"] = "failed"
            problems.append(f"{row['id']} {exc}")
    if len(windows) > 1:
        problems.append("同一结论引用了不同时段的证据")
    if len(items) > 1 and any(r["status"] == "not_checked" for r in rows):
        problems.append("多条证据中存在无法核对的时间窗口")
    if windows:
        for pair in _PAIR.findall(answer):
            try:
                if _window(*pair) not in windows:
                    problems.append("回答中的完整时间区间与引用窗口不符")
            except ValueError as exc:
                problems.append(str(exc))
    report = {"status": "failed" if problems else ("passed" if windows else "not_checked"),
              "requested": expected, "checks": rows, "violations": problems}
    return {**check, "window": report, "ok": check["ok"] and not problems,
            "violations": [*check.get("violations", []), *problems]}
