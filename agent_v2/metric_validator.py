"""按引用、来源、窗口和统计口径核对网络指标。"""
import re
from .claim_scope import claim_scope
from .simulation_claims import simulation_checks
from .extended_metrics import extra_checks
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_UNITS = {"RSRP": "dBm", "SINR": "dB", "吞吐量": "Mbps", "PRB": "%"}
_REF = re.compile(r"(?<![a-zA-Z0-9_])E[0-9]{3,}(?![a-zA-Z0-9_])")
_VALUE = re.compile(
    r"(?<![a-zA-Z])(?P<metric>RSRP|SINR|吞吐量|PRB)(?![a-zA-Z])"
    r"(?:\s|[*：:=]|的|热力图|网格|当前窗口|基准窗口|平均值?|均值|中位数|最低值?|最高值?|最小值?|最大值?|P50|P90|P95|利用率|使用率|为|是|约|达到|约等于|等于|速率)*"
    r"(?P<number>[+\-−]?\d+(?:\.\d+)?)\s*"
    r"(?P<unit>dBm|dB|Mbps|Mbit/s|Gbps|Kbps|%|％|[a-zA-Z]+)?"
    r"(?![\dA-Za-z]|\.\d)", re.I
)


def _extract(text):
    for m in _VALUE.finditer(text.replace("**", "")):
        metric = m["metric"].upper()
        unit = (m["unit"] or _UNITS[metric]).replace("％", "%")
        if unit.lower() == "mbit/s":
            unit = "Mbps"
        yield metric, Decimal(m["number"].replace("−", "-")), unit


def _kpi_facts(evidence):
    facts = {}
    for item in evidence:
        if item.get("status") != "success" or item.get("tool_name") != "query_kpi":
            continue
        data = item.get("data")
        if not isinstance(data, dict) or data.get("status") in ("no_data", "insufficient_data", "error"):
            continue
        reply = data.get("reply")
        if not isinstance(reply, str):
            # 结构化结果以 metric 和 value 成对出现，禁止从其他字段随意取数。
            name = str(data.get("metric", "")).upper()
            value = str(data.get("value", ""))
            if name not in _UNITS or not re.fullmatch(r"[+−-]?[0-9]+(?:\.[0-9]+)?", value):
                continue
            reply = f"{name} {value} {data.get('unit') or _UNITS[name]}"
        facts[item["evidence_id"]] = {
            (metric, number) for metric, number, unit in _extract(reply)
            if unit.lower() == _UNITS[metric].lower()
        }
    return facts



_NAMES = {"rsrp": "RSRP", "sinr": "SINR", "throughput": "吞吐量",
          "thr": "吞吐量", "prb": "PRB", "prb_usage": "PRB"}
_BAD = {"error", "insufficient_data", "no_data", "failed"}


def _structured(item, metric, period, stat, ap):
    """只读约定的测量字段，禁止从阈值、候选方案和任意数字中匹配。"""
    data = item.get("data") or {}
    tool = item.get("tool_name")
    if not isinstance(data, dict) or item.get("status") != "success":
        return
    if data.get("status") in _BAD or data.get("data_status") in _BAD:
        return
    scope_ap = (data.get("query_ref") or {}).get("ap_id") or (item.get("arguments") or {}).get("ap_id")
    # 定向研判同时返回被明确记录的其他 AP 对比行，不能读主 AP 的 kpi_evidence。
    if ap and scope_ap and ap != scope_ap and tool != "fault_diagnosis":
        return
    if period == "baseline_window" and tool != "compare_windows":
        return
    if tool == "get_heatmap":
        if _NAMES.get(data.get("metric")) == metric and data.get("unit") == _UNITS[metric]:
            yield (data.get("value_stats") or {}).get(stat), "value_stats." + stat
    elif tool == "compare_windows":
        block = (data.get(period) or {}).get("metrics") or {}
        for key, entry in block.items():
            if _NAMES.get(key) == metric and entry.get("unit") == _UNITS[metric]:
                yield entry.get(stat), f"{period}.metrics.{key}.{stat}"
    elif stat == "mean" and tool == "run_registered_test":
        hyp = data.get("hypothesis") or {}
        if hyp.get("verifiable") is False or hyp.get("status") not in ("supported", "refuted", "inconclusive"):
            return
        for key, value in (hyp.get("metrics") or {}).items():
            if key.endswith("_avg") and _NAMES.get(key[:-4]) == metric:
                yield value, "hypothesis.metrics." + key
    elif stat == "mean" and tool == "fault_diagnosis":
        detail = data.get("detail") or {}
        aps = detail.get("ap_comparison") or []
        primary = scope_ap or (detail.get("answer_focus") or {}).get("primary_ap") or detail.get("ap_filter")
        if not primary and len(aps) == 1:
            primary = aps[0].get("ap_id")
        if not ap or ap == primary:
            for entry in detail.get("kpi_evidence") or []:
                if _NAMES.get(entry.get("metric")) == metric and entry.get("avg_value") is not None:
                    yield entry["avg_value"], "detail.kpi_evidence.avg_value"
                    if not ap:
                        return
        for entry in aps:
            if not (ap or primary) or entry.get("ap_id") != (ap or primary):
                continue
            for key, value in entry.items():
                if key.endswith("_avg") and _NAMES.get(key[:-4]) == metric:
                    yield value, "detail.ap_comparison." + key


def _kind(label):
    for pattern, kind in ((r"中位数", "median"), (r"最低|最小", "min"), (r"最高|最大", "max"),
                          ("P95", "p95"), ("P90", "p90"), ("P50", "p50")):
        if re.search(pattern, label, re.I):
            return kind
    return "mean"


def _same_ap_precision(values, ids, ap, number):
    """仅允许同一 AP 两个已记录的显示精度，不能把任意近似值补为事实。"""
    if not ap or len(ids) != 1 or len(values) != 2 or number not in values:
        return False
    paths = [path for sources in values.values() for path in sources]
    # 两位小数和一位小数分别代表半个末位的舍入范围，只有范围相交才兼容。
    rounding = (Decimal("0.01") + Decimal("0.1")) / 2
    return (len(paths) == 2 and max(values) - min(values) <= rounding
            and any(".detail.kpi_evidence." in p for p in paths)
            and any(".detail.ap_comparison." in p for p in paths))



def _registered_display_sources(values, ids, records, ap, period, stat, number):
    """只允许同对象、同窗、单一注册检验均值按明示的一/两位小数正常舍入。"""
    if (not ap or len(ids) != 1 or len(values) != 1
            or period != "current_window" or stat != "mean"
            or number.as_tuple().exponent not in (-1, -2)):
        return []
    ref = next(iter(ids))
    row = records.get(ref, {})
    data = row.get("data") or {}
    if row.get("tool_name") != "run_registered_test" or data.get("data_status") != "ok":
        return []
    query = data.get("query_ref") or {}
    hyp = data.get("hypothesis") or {}
    params = hyp.get("params") or {}
    if (query.get("ap_id") != ap or query.get("user_id") or params.get("user_id")
            or params.get("ap_id") != ap or hyp.get("object") != ap
            or hyp.get("verifiable") is not True
            or hyp.get("status") not in ("supported", "refuted", "inconclusive")
            or hyp.get("superseded_by")
            or data.get("range_notice")
            or not query.get("start_time") or not query.get("end_time")
            or data.get("effective_window") != {"start": query.get("start_time"),
                                                "end": query.get("end_time")}
            or hyp.get("window") != data.get("effective_window")):
        return []
    raw, paths = next(iter(values.items()))
    if (len(paths) != 1 or not paths[0].startswith(ref + ".hypothesis.metrics.")
            or raw.as_tuple().exponent >= number.as_tuple().exponent):
        return []
    try:
        return paths if raw.quantize(Decimal(1).scaleb(number.as_tuple().exponent),
                                    rounding=ROUND_HALF_UP) == number else []
    except InvalidOperation:
        return []


def check_metrics(answer, evidence):
    if evidence and all(isinstance(r.get("data"), dict) and r["data"].get("stat_observation") for r in evidence):
        from .stat_review import checked
        return checked(answer, evidence)
    facts = _kpi_facts(evidence)
    records = {e["evidence_id"]: e for e in evidence if e.get("evidence_id")}
    all_ids = set(_REF.findall(answer))
    issues, checks = [], []
    for sentence in re.split(r"[。！？!?；;\n]|(?<!\d)\.(?!\d)", answer.replace("**", "")):
        simulated = simulation_checks(sentence, records)
        if simulated is not None:
            checks.extend(simulated[0])
            issues.extend(simulated[1])
            continue
        explicit = set(_REF.findall(sentence))
        extra, problems = extra_checks(sentence, explicit, records)
        checks.extend(extra)
        issues.extend(problems)
        sentence_ids = explicit or (all_ids if len(all_ids) == 1 else set())
        for match in _VALUE.finditer(sentence):
            metric = match["metric"].upper()
            number = Decimal(match["number"].replace("−", "-"))
            unit = (match["unit"] or _UNITS[metric]).replace("％", "%")
            if unit.lower() == "mbit/s":
                unit = "Mbps"
            prefix = re.split("[，,]", sentence[:match.start("number")])[-1]
            periods = re.findall(r"基准|历史|上一|前一|上期|当前|本期", prefix)
            baseline = periods and periods[-1] not in ("当前", "本期")
            period = "baseline_window" if baseline else "current_window"
            stat = _kind(prefix)
            aps, ids = claim_scope(sentence, match.start(), sentence_ids)
            ap = next(iter(aps)).upper() if len(aps) == 1 else None
            values = {}
            for ref in sorted(ids):
                item = records.get(ref, {})
                data = item.get("data") or {}
                if not isinstance(data, dict) or data.get("data_status") in _BAD:
                    continue
                if ap and item.get("tool_name") == "query_kpi":
                    scope = (data.get("query_ref") or {}).get("ap_id") or (item.get("arguments") or {}).get("ap_id")
                    if str(scope).upper() != ap:
                        continue
                if not baseline and stat == "mean":
                    for name, value in facts.get(ref, ()):
                        if name == metric:
                            values.setdefault(value, []).append(ref + ".query_kpi")
                for raw, path in _structured(item, metric, period, stat, ap):
                    try:
                        value = Decimal(str(raw))
                    except InvalidOperation:
                        continue
                    if value.is_finite():
                        values.setdefault(value, []).append(ref + "." + path)
            problem = None
            sources = values.get(number, [])
            if unit.lower() != _UNITS[metric].lower():
                problem = f"预期单位为 {_UNITS[metric]}"
            elif not values:
                problem = "未找到同口径证据，请在本句标明来源及当前或基准窗口"
            elif len(values) > 1 and not _same_ap_precision(values, ids, ap, number):
                problem = "引用中存在多个不同数值，请分句引用"
            elif number not in values:
                sources = _registered_display_sources(values, ids, records, ap, period, stat, number)
                if not sources:
                    problem = f"证据值为 {next(iter(values))}{_UNITS[metric]}"
            if problem:
                issues.append(f"{metric} {number}{unit}：{problem}")
            checks.append({"metric": metric, "value": str(number), "unit": unit,
                           "ap_ids": sorted(a.upper() for a in aps),
                           "references": sorted(ids), "stat": stat, "period": period,
                           "sources": sources, "ok": problem is None})
    return {"status": "failed" if issues else ("passed" if checks else "not_checked"),
            "checked": len(checks), "checks": checks, "violations": issues}


def validate_final(answer, evidence, validator):
    result = validator.validate(answer, evidence)
    if not isinstance(result, dict) or result.get("ok") is not True:
        return result
    metrics = check_metrics(answer, evidence)
    from .diagnosis_scope import scope_problems
    scope = scope_problems(answer, evidence)
    return {**result, "metrics": metrics, "ok": not (metrics["violations"] or scope),
            "violations": [*result.get("violations", []), *metrics["violations"], *scope]}
