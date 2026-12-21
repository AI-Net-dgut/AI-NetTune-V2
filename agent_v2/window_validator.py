"""单时段工具与 compare_windows 双时段的引用窗口校验。时间按项目本地时钟处理。"""
from datetime import datetime, timedelta
import re
from .claim_scope import claim_scope

_STAMP = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?"
_PAIR = re.compile(rf"({_STAMP})\s*(?:到|至|~|～|—|-)\s*({_STAMP})(?![\d:+Z-])")
# 单窗口工具：证据的全部时间信息都对应页面选定的同一个窗口。
_SINGLE_TOOLS = {
    "query_kpi", "fault_diagnosis", "query_spectrum", "get_topology", "get_heatmap",
    "run_registered_test", "simulate_plan_candidates", "analyze_user_impact",
}
# compare_windows 同时包含当前窗口与历史基准窗口，单独走双窗口规则。
_COMPARE_TOOLS = {"compare_windows"}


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


def _context_window(context):
    """只取页面上下文给出的当前窗口，不解析问题文本中的多个时间段。"""
    context = context or {}
    for a, b in (("win_start", "win_end"), ("window_start", "window_end")):
        if context.get(a) is not None or context.get(b) is not None:
            return _window(context.get(a), context.get(b))
    return None


def _compare_request(text, context):
    """compare_windows 的“当前窗口”：优先取页面上下文/调用参数，其次取问题中的唯一区间。"""
    current = _context_window(context)
    if current is not None:
        return current
    pairs = {_window(*pair) for pair in _PAIR.findall(text)}
    return next(iter(pairs)) if len(pairs) == 1 else None


def _check_compare(item, expected, row):
    """校验 compare_windows 的当前窗口 + 历史基准窗口。

    基准窗口可以是显式参数，也可以由后端按“当前窗口之前紧邻的等长时段”推断；
    两种都被接受，但必须与 query_ref/current_window/baseline_window 一致且完整落在数据范围内。
    """
    data = item.get("data") or {}
    ref = data.get("query_ref") or {}
    args = item.get("arguments") or {}
    if not all(isinstance(x, dict) for x in (ref, args, data)):
        raise ValueError("时间字段结构错误")
    if data.get("data_status") in ("no_data", "insufficient_data", "error"):
        raise ValueError("该时段无可用采样或超出支持范围")
    current = _window(ref.get("start_time") or ref.get("win_start"),
                      ref.get("end_time") or ref.get("win_end"))
    baseline = _window(ref.get("baseline_start"), ref.get("baseline_end"))
    row["mode"] = "dual_window"
    row["query"] = current
    row["current_window"] = {"start": current[0], "end": current[1]}
    row["baseline_window"] = {"start": baseline[0], "end": baseline[1]}
    for i, key in enumerate(("win_start", "win_end")):
        if args.get(key) is not None and _stamp(args[key]) != current[i]:
            raise ValueError("调用参数与 query_ref 不一致")
    a_bs, a_be = args.get("baseline_start"), args.get("baseline_end")
    if (a_bs is None) != (a_be is None):
        raise ValueError("baseline_start 和 baseline_end 必须同时提供或同时省略")
    if a_bs is not None:
        if _window(a_bs, a_be) != baseline:
            raise ValueError("基准窗口参数与 query_ref 不一致")
    else:
        cur_start = datetime.fromisoformat(current[0])
        cur_end = datetime.fromisoformat(current[1])
        base_start = datetime.fromisoformat(baseline[0])
        base_end = datetime.fromisoformat(baseline[1])
        inferred_end = cur_start - timedelta(seconds=1)
        inferred_start = inferred_end - (cur_end - cur_start)
        if base_start != inferred_start or base_end != inferred_end:
            raise ValueError("推断基准窗口不是当前窗口之前紧邻的等长时段")
    if expected and current != expected:
        raise ValueError("当前查询窗口与用户请求不一致")
    blocks = (
        ("当前窗口请求", data.get("current_window"), current),
        ("基准窗口请求", data.get("baseline_window"), baseline),
    )
    for label, block, query in blocks:
        if block is not None:
            if not isinstance(block, dict):
                raise ValueError("窗口结构格式错误")
            requested = block.get("requested")
            if requested is not None:
                if not isinstance(requested, dict) or _window(
                    requested.get("start"), requested.get("end")
                ) != query:
                    raise ValueError(f"{label}与 query_ref 不一致")
            effective = block.get("effective")
            if effective is not None:
                if not isinstance(effective, dict) or _window(
                    effective.get("start"), effective.get("end")
                ) != query:
                    raise ValueError(f"{label}的实际分析时段与请求不一致")
    eff_top = data.get("effective_window")
    if eff_top is not None:
        if not isinstance(eff_top, dict) or _window(
            eff_top.get("start"), eff_top.get("end")
        ) != current:
            raise ValueError("实际分析时段与查询不一致")
    bounds = data.get("data_range")
    if bounds is not None:
        if not isinstance(bounds, dict):
            raise ValueError("支持范围格式错误")
        lo, hi = _window(bounds.get("start"), bounds.get("end"))
        if not (lo <= current[0] and current[1] <= hi):
            raise ValueError("当前窗口超出数据支持范围")
        if not (lo <= baseline[0] and baseline[1] <= hi):
            raise ValueError("基准窗口超出数据支持范围")
    # 基准窗口“未显式提供、按前一等长时段推断”的说明属于正常口径，不当作 range_notice 违规；
    # 裁剪/越界/缺采样已由 effective_window、data_status 与 data_range 拦截。
    row["coverage"] = "effective_window" if eff_top is not None else (
        "bounds" if bounds is not None else "query_ref_only")
    return current, baseline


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


def _verified_span(sentence, match, pair, items, rows):
    """仅放行同句引用、同 AP、在查询范围内的已记录异常区间。"""
    prefix = sentence[:match.start()]
    if not re.search(r"(异常|故障|拥塞|弱覆盖)(时段|区间|发生时间|持续时间)\s*[为：:]*\s*$", prefix):
        return None
    refs = set(re.findall(r"(?<![A-Za-z0-9_])E[0-9]{3,}(?![A-Za-z0-9_])", sentence))
    aps, refs = claim_scope(sentence, match.start(), refs)
    for e in items:
        ref = e["evidence_id"]
        if ref not in refs or e["tool_name"] != "fault_diagnosis":
            continue
        query = next((r["query"] for r in rows if r["id"] == ref and r["status"] == "matched"), None)
        if not query or not (query[0] <= pair[0] <= pair[1] <= query[1]):
            continue
        detail = e["data"].get("detail") or {}
        for span in detail.get("anomaly_spans") or []:
            if not isinstance(span, dict) or (aps and aps != {span.get("ap_id")}):
                continue
            if pair == _window(span.get("start"), span.get("end")):
                return {"id": ref, "ap_id": span.get("ap_id"), "interval": pair}
    return None


_RANGE_LABEL = re.compile(
    r"(?:data_range|数据(?:表)?(?:可用|支持|覆盖|支撑)?(?:时间)?(?:范围|区间)|"
    r"(?:可用|支持|覆盖|支撑)(?:数据)?(?:时间)?范围)"
    r"[\s为是:：=（(【\[「]*$", re.I)
_CITE = re.compile(r"(?<![a-zA-Z0-9_])E[0-9]{3,}(?![a-zA-Z0-9_])", re.I)


def _bounds_by_id(items, rows):
    """只读已核实来源的元数据。支持范围不加入可用查询窗口集合。"""
    matched = {row["id"] for row in rows if row["status"] == "matched"}
    result = {}
    for item in items:
        ref = item["evidence_id"]
        if ref not in matched:
            continue
        data = item["data"]
        detail = data.get("detail") or {}
        bounds = (detail.get("data_range") if isinstance(detail, dict) else None) or data.get("data_range")
        if isinstance(bounds, dict):
            result[ref] = _window(bounds.get("start"), bounds.get("end"))
    return result


_DATE_RANGE = re.compile(r"(?<![0-9])([0-9]{4}-[0-9]{2}-[0-9]{2})\s*(?:至|到|~|～|—|-)\s*"
                         r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?![0-9]|[ T]\d{2}:)")


def validate_window(check, answer, evidence, user_request, context):
    """仅审核已引用的成功证据。保留原引用与数值校验错误。"""
    if not isinstance(check, dict) or not isinstance(check.get("ok"), bool):
        return check
    ids = set(check.get("valid_evidence") or []) & set(check.get("cited_evidence") or [])
    items = [e for e in evidence if e.get("evidence_id") in ids
             and e.get("status") == "success"
             and (e.get("tool_name") in _SINGLE_TOOLS or e.get("tool_name") in _COMPARE_TOOLS)]
    rows, problems, allowed = [], [], set()
    single_windows, comparison_windows, spans = set(), set(), []
    single_items = [e for e in items if e.get("tool_name") in _SINGLE_TOOLS]
    compare_items = [e for e in items if e.get("tool_name") in _COMPARE_TOOLS]
    expected = None
    try:
        if single_items:
            expected = _request(user_request, context or {})
    except ValueError as exc:
        problems.append(str(exc))
    compare_expected = None
    try:
        if compare_items:
            compare_expected = _compare_request(user_request, context or {})
    except ValueError as exc:
        problems.append(str(exc))
    for item in items:
        row = {"id": item["evidence_id"], "tool": item["tool_name"]}
        rows.append(row)
        try:
            if item["tool_name"] in _COMPARE_TOOLS:
                current, baseline = _check_compare(item, compare_expected, row)
                comparison_windows.update((current, baseline))
                allowed.update((current, baseline))
                row["status"] = "matched"
            else:
                query = _check(item, expected, row)
                if query:
                    single_windows.add(query)
                    allowed.add(query)
                row["status"] = "matched" if query else "not_checked"
        except (ValueError, TypeError, AttributeError) as exc:
            row["status"] = "failed"
            problems.append(f"{row['id']} {exc}")
    if not problems and len(single_windows) > 1:
        problems.append("同一结论引用了不同时段的证据")
    if not problems and compare_items and single_windows:
        outside = single_windows - comparison_windows
        if outside:
            problems.append("同一结论引用了对比窗口之外的证据")
    if len(items) > 1 and any(r["status"] == "not_checked" for r in rows):
        problems.append("多条证据中存在无法核对的时间窗口")
    verified_ranges, unverified = [], []
    # 工具本身越界或裁剪时禁止通过格式修订绕过。
    evidence_ok = bool(allowed) and not problems and all(r["status"] == "matched" for r in rows)
    bounds = _bounds_by_id(items, rows) if evidence_ok else {}
    if allowed:
        for sentence in re.split(r"[。！？!?；;\n]", answer.replace("**", "")):
            # 日期精度仅用于标明支持范围，不能当作查询窗口。
            for match in _DATE_RANGE.finditer(sentence):
                if not _RANGE_LABEL.search(sentence[:match.start()]):
                    continue
                refs = {r.upper() for r in _CITE.findall(sentence)}
                ref = next(iter(refs)) if len(refs)==1 else None
                interval = bounds.get(ref)
                if interval and tuple(x[:10] for x in interval) == match.groups():
                    verified_ranges.append({"id":ref, "interval":interval})
                else:
                    problems.append("数据范围日期与同句唯一证据不匹配")
            for match in _PAIR.finditer(sentence):
                try:
                    pair = _window(*match.groups())
                    if _RANGE_LABEL.search(sentence[:match.start()]):
                        refs = {r.upper() for r in _CITE.findall(sentence)}
                        if len(refs) == 1 and bounds.get(next(iter(refs))) == pair:
                            verified_ranges.append({"id": next(iter(refs)), "interval": pair})
                        else:
                            unverified.append(pair)
                            problems.append(f"数据范围 {pair[0]} 至 {pair[1]} 须与同句唯一证据的 data_range 一致")
                        continue
                    if pair in allowed:
                        continue
                    record = _verified_span(sentence, match, pair, items, rows)
                    if record:
                        spans.append(record)
                    else:
                        unverified.append(pair)
                        problems.append(f"回答区间 {pair[0]} 至 {pair[1]} 与引用窗口或已记录异常时段不符")
                except ValueError as exc:
                    problems.append(str(exc))
    if compare_items and not single_items:
        mode = "dual_window"
    elif compare_items:
        mode = "mixed"
    else:
        mode = "single_window"
    report = {"status": "failed" if problems else ("passed" if allowed else "not_checked"),
              "verified_data_ranges": verified_ranges,
              "range_rewrite": bool(evidence_ok and unverified and len(problems) == len(unverified)
                                    and all(pair in bounds.values() for pair in unverified)),
              "mode": mode, "requested": expected or compare_expected, "verified_spans": spans, "checks": rows, "violations": problems}
    return {**check, "window": report, "ok": check["ok"] and not problems,
            "violations": [*check.get("violations", []), *problems]}

# 只删单独成句、用户没有询问的支持范围。不能删查询窗口、裁剪提示、业务事实或异常时段。
_SINGLE_BOUND = re.compile(
    r"(?:^|(?<=[。！？；;\n]))[ \t]*(?:[-*] *)?(?:数据(?:可用|支持|覆盖)?范围|data_range)"
    r"[ \t:：为=]*(?:\d{4}-\d{2}-\d{2})(?:[ T]\d{2}:\d{2}(?::\d{2})?)?"
    r"\s*(?:到|至|~|～|—|-)\s*\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?"
    r"[ \t（(【\[]*(?:证据(?:编号)?[ :：]*)?E\d{3,}[ \t）)】\]]*(?:[。；;]|(?=\n|$))",re.I)


def remove_unasked_range(answer, request, check):
    if re.search(r"范围|可用时段|数据覆盖|支持时段|数据起止|data_range", request, re.I):
        return None
    window = check.get("window") or {}
    issues = window.get("violations") or []
    if (len(issues)!=1 or not issues[0].startswith("数据范围")
            or check.get("violations")!=issues or not window.get("checks")
            or any(r.get("status")!="matched" for r in window["checks"])):
        return None
    cleaned, count = _SINGLE_BOUND.subn("",answer)
    return cleaned.strip() if count == 1 else None
