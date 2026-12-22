"""预测辅助核查。只读、同对象、仅使用快照历史窗口。"""
import json
import math
import re

from .executor import ToolExecutor
from .registry import create_default_registry

NAMES = ("query_spectrum", "query_kpi")
AP = re.compile(r"(?<![A-Z0-9])AP[- ]?(\d{1,3})(?!\d)", re.I)


def requested_aps(message):
    return {f"AP-{int(n):02d}" for n in AP.findall(message)}


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def focus_metrics(data, message):
    alerts = data["risk"]["alerts"]
    focus = {a["target"] for a in alerts} or requested_aps(message)
    preferred = {(a["target"], {"weak_coverage": "spectrum_power",
                  "congestion": "spectrum_occupancy"}.get(a.get("type"))) for a in alerts}
    rows = [m for m in data.get("metrics", []) if not focus or m.get("object_id") in focus]
    return sorted(rows, key=lambda m: (m.get("object_id"), m.get("key")) not in preferred)


def extract(name, d, ap, hist, scenario):
    """返回结构化实测摘要。错窗、裁剪和空样本均不可作为依据。"""
    ref = d.get("query_ref") or {}
    if (d.get("data_status") != "ok" or d.get("effective_window") != hist
            or ref.get("ap_id") != ap or ref.get("scenario") != scenario
            or ref.get("start_time") != hist["start"] or ref.get("end_time") != hist["end"]
            or ref.get("user_id") or ref.get("band_id")):
        return None
    if name == "query_kpi":
        stats = d["metrics"]
        specs = [("rsrp","RSRP","dBm"),("sinr","SINR","dB"),("prb_usage","PRB利用率","%")]
    elif name == "query_spectrum":
        stats = d["statistics"]
        specs = [("power_dbm","频谱功率","dBm"),("occupancy_pct","频谱占用率","%")]
    else:
        return None
    labels, values = [], []
    for k, label, unit in specs:
        field = stats.get(k) or {}
        value = field.get("mean")
        if (not finite(value) or field.get("unit", unit) != unit
                or not finite(field.get("valid_count")) or field["valid_count"] <= 0):
            continue
        labels.append(label)
        phrase = f"{label}均值 {value} {unit}"
        threshold = (d.get("thresholds") or {}).get(k)
        if k in ("rsrp", "sinr") and finite(threshold):
            relation = "低于" if value < threshold else "不低于"
            phrase += f"（{relation}历史判据 {threshold} {unit}）"
        values.append(phrase)
    if not values:
        return None
    return labels, f"{ap} " + "，".join(values) + "。"


def decide(call, question, ap, available, prior, risks):
    # 模型无权指定工具参数。首轮必须取证，之后允许按结果停止。
    options = list(available)
    if prior and not re.search(r"频谱.*KPI|KPI.*频谱|两项|两种", question, re.I):
        options.append("finish")
    if call:
        prompt = ("选择下一项历史核查。query_spectrum 查频谱功率与占用率，query_kpi 查信号和负载。"
                  "仅输出一个可用选项的名称，不带参数。已有足够依据且允许时选 finish。")
        try:
            ans = call(prompt, json.dumps(dict(question=question, ap=ap, risks=risks,
                       available=options, history=prior), ensure_ascii=False),temperature=0.0)
            choice = ans.strip().strip('"')
            if choice in options:
                return choice, "llm"
        except Exception:
            pass
    return available[0], "rules"


def investigate(req, alerts, hist, call, registry=None):
    result = dict(steps=[], evidence=[], notes=[], limitations=[])
    if not alerts or not re.search(r"原因|为什么|成因|核查|溯源|依据|排查|对照|归因|根因", req.message):
        return result
    targets = {a["target"] for a in alerts}
    if len(targets) != 1:
        result["limitations"].append("涉及多个接入点，请选定一条告警后再核查历史原因。")
        return result
    ap = next(iter(targets))
    if not re.fullmatch(r"AP-\d{2,3}", ap):
        result["limitations"].append("没有可核查的接入点编号。")
        return result
    args = dict(scenario=req.scenario, ap_id=ap, win_start=hist["start"], win_end=hist["end"])
    available = list(NAMES)
    risks = sorted({a.get("type") or "unknown" for a in alerts})
    registry = registry or create_default_registry()
    executor = ToolExecutor(registry)
    while available:
        name, mode = decide(call, req.message, ap, available, result["notes"], risks)
        if name == "finish":
            break
        available.remove(name)
        eid = f'E{len(result["steps"])+2:03d}'
        step = dict(tool=name, arguments=args.copy(), selection=mode, status="unavailable")
        result["steps"].append(step)
        detail = None
        if registry.has_tool(name) and registry.get_spec(name).access == "read":
            tool = executor.execute(name, args.copy())
            if tool.status == "success" and isinstance(tool.data, dict):
                try:
                    detail = extract(name, tool.data, ap, hist, req.scenario)
                except (KeyError, AttributeError, TypeError, ValueError):
                    pass
        title = "历史频谱" if name == "query_spectrum" else "历史网络指标"
        if not detail:
            result["limitations"].append(f"{ap} {title}缺少同对象、同窗口的有效证据，未引用。")
            continue
        labels, note = detail
        step.update(status="success",evidence_id=eid)
        result["notes"].append(note)
        result["evidence"].append(dict(id=eid, tool=name, title=title, status="success",
            cited=True, summary=note, window=hist, data_status="ok",
            targets=[dict(object_type="ap",object_id=ap,metric=m) for m in labels]))
    if result["steps"]:
        result["limitations"].append("历史指标只能辅助判断，不能据此确认未来故障的根因。")
    return result
