"""核对 query_kpi 摘要中的四项指标。保留原引用校验结果。"""
import re
from decimal import Decimal

_UNITS = {"RSRP": "dBm", "SINR": "dB", "吞吐量": "Mbps", "PRB": "%"}
_REF = re.compile(r"(?<![a-zA-Z0-9_])E[0-9]{3,}(?![a-zA-Z0-9_])")
_VALUE = re.compile(
    r"(?<![a-zA-Z])(?P<metric>RSRP|SINR|吞吐量|PRB)(?![a-zA-Z])"
    r"(?:\s|[*：:=]|的|平均值?|均值|利用率|使用率|为|是|约|达到|约等于|等于|速率)*"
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


def _facts(evidence):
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


def check_metrics(answer, evidence):
    """句内引用优先。只有全文唯一引用时才允许跨句使用。"""
    facts = _facts(evidence)
    all_ids = set(_REF.findall(answer))
    issues, checks = [], []
    for sentence in re.split(r"[。！？!?；;\n]|(?<!\d)\.(?!\d)", answer):
        ids = set(_REF.findall(sentence))
        if not ids and len(all_ids) == 1:
            ids = all_ids
        for metric, number, unit in _extract(sentence):
            values = {value for ref in ids for name, value in facts.get(ref, ())
                      if name == metric}
            problem = None
            if unit.lower() != _UNITS[metric].lower():
                problem = f"预期单位为 {_UNITS[metric]}"
            elif not values:
                problem = "没有可核对的 KPI 查询证据，请在同一句标明对应编号"
            elif len(values) > 1:
                problem = "引用中存在多个不同数值，请分句引用"
            elif number not in values:
                problem = f"证据值为 {next(iter(values))}{_UNITS[metric]}"
            if problem:
                issues.append(f"{metric} {number}{unit}：{problem}")
            checks.append({"metric": metric, "value": str(number), "unit": unit,
                           "references": sorted(ids), "ok": problem is None})
    return {"status": "failed" if issues else ("passed" if checks else "not_checked"),
            "checked": len(checks), "checks": checks, "violations": issues}


def validate_final(answer, evidence, validator):
    result = validator.validate(answer, evidence)
    if not isinstance(result, dict) or result.get("ok") is not True:
        return result
    metrics = check_metrics(answer, evidence)
    return {**result, "metrics": metrics, "ok": not metrics["violations"],
            "violations": [*result.get("violations", []), *metrics["violations"]]}
