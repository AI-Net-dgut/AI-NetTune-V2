"""将仿真比较限定在同一条成功证据、同一目标 AP 和同一候选排名内。"""
import re
from decimal import Decimal, InvalidOperation

_TOOL = "simulate_plan_candidates"
_FIELDS = {"吞吐量": ("throughput","Mbps"), "RSRP": ("rsrp","dBm"),
           "SINR": ("sinr","dB"), "PRB": ("prb_usage","%"),
           "时延": ("latency","ms"), "丢包率": ("packet_loss","%")}
_REF = re.compile(r"(?<![A-Za-z0-9_])E\d{3,}(?![A-Za-z0-9_])")
_NUM = r"[+−-]?\d+(?:\.\d+)?"
_PAIR = re.compile(
    r"(AP-\d+)\s*仿真排名第\s*(\d{1,2})\s*[，,：:]\s*"
    r"(吞吐量|RSRP|SINR|PRB|时延|丢包率)\s*(?:由|从)?\s*"
    rf"({_NUM})\s*([A-Za-z%％]+)?\s*(?:→|->|至|到|变为|提高到|降低到)\s*"
    rf"({_NUM})\s*([A-Za-z%％]+)\s*[（(]?\s*(E\d{{3,}})\s*[）)]?", re.I)
_MARK = re.compile(r"\[仿真对比\s+(E\d{3,})\]")


def _num(x):
    try:
        v = Decimal(str(x).replace("−","-"))
        return v if v.is_finite() else None
    except InvalidOperation:
        return None


def _ranking(item):
    data = item.get("data")
    if (item.get("status") != "success" or item.get("tool_name") != _TOOL
            or not isinstance(data,dict) or data.get("data_status") != "ok"):
        return "", {}
    ap = (data.get("query_ref") or {}).get("ap_id")
    if not isinstance(ap,str) or not re.fullmatch(r"AP-\d+",ap):
        return "", {}
    if (item.get("arguments") or {}).get("ap_id",ap) != ap:
        return "", {}
    ranks = {}
    for i,r in enumerate(data.get("ranking") or []):
        if not isinstance(r,dict) or r.get("status") != "valid":
            continue
        k = r.get("rank")
        if type(k) is not int or k < 1 or k in ranks:
            return "", {}
        ranks[k] = (i,r)
    return ap,ranks


def expand_comparisons(answer, evidence):
    """模型只选证据编号。数值和单位由工具结果生成，再交给常规验证链。"""
    rows = {r["evidence_id"]:r for r in evidence}
    def render(match):
        ref = match[1]
        ap, ranks = _ranking(rows.get(ref,{}))
        lines = []
        for rank in sorted(ranks)[:2]:
            _,r = ranks[rank]
            for label in ("吞吐量","RSRP","SINR"):
                field,unit = _FIELDS[label]
                a,b = (_num((r.get(key) or {}).get(field)) for key in ("before","after"))
                if a is not None and b is not None:
                    lines.append(f"{ap} 仿真排名第{rank}，{label} {a:f} {unit} → {b:f} {unit} {ref} 。")
        return "\n"+"\n".join(lines)+"\n" if lines else match[0]
    return _MARK.sub(render, answer)


SIM_FORMAT_ERROR = "仿真数值须按目标 AP、候选排名和前后值独立引用"


def simulation_checks(sentence, records):
    """仅接管明确的仿真陈述。标准格式以外的仿真数值不能退回实测指标池。"""
    text = sentence.strip()
    if _MARK.search(text):
        return [], ["仿真证据不存在或未返回有效候选方案"]
    m = _PAIR.fullmatch(text)
    if not m:
        for ref in _REF.findall(text):
            record = records.get(ref, {})
            _, ranks = _ranking(record)
            if not ranks:
                continue
            correct = {row.get("name") for _, row in ranks.values()}
            by_id = {row.get("candidate_id"): row for _, row in ranks.values()}
            proposed = (record.get("arguments") or {}).get("candidates") or []
            for i, raw in enumerate(proposed, 1):
                if not isinstance(raw, dict):
                    continue
                name = raw.get("name")
                row = by_id.get(str(raw.get("id") or f"C{i:02d}"))
                # 只拦截明确沿用非最终名称的带引号方案陈述；不解析泛化自然语言。
                if (row and isinstance(name, str) and name and name not in correct
                        and any(q+name+r in text for q,r in (("「","」"),("“","”"),('"','"')))):
                    return [], ["仿真方案名称须以实际配置变化核实后的名称为准"]
        sim = any(records.get(ref,{}).get("tool_name")==_TOOL for ref in _REF.findall(text))
        if (sim or "仿真排名第" in text) and re.search(
                r"(?:吞吐量|RSRP|SINR|PRB|时延|丢包率)[^。；]{0,18}?[+−-]?\d+(?:\.\d+)?\s*(?:Mbps|dBm?|%|％|ms|个百分点)",text,re.I):
            return [], [SIM_FORMAT_ERROR]
        return None
    ap,rank,label,a,u1,b,u2,ref = m.groups()
    label,ref = label.upper(),ref.upper()
    field,unit = _FIELDS[label]
    item = records.get(ref,{})
    target,ranks = _ranking(item)
    if target != ap.upper() or int(rank) not in ranks:
        return [], ["仿真证据的目标 AP 或方案排名不匹配"]
    i,r = ranks[int(rank)]
    checks,errors = [],[]
    for key,value,u in (("before",a,u1 or u2),("after",b,u2)):
        expected = _num((r.get(key) or {}).get(field))
        actual = _num(value)
        ok = (actual is not None and actual == expected and u.replace("％","%").lower()==unit.lower()
              and (item["data"].get("units") or {}).get(field,unit)==unit)
        path = f"{ref}.ranking[{i}].{key}.{field}"
        if not ok:
            errors.append(f"{ap} 仿真排名第{rank} {label} 的数值或单位与 {path} 不符")
        checks.append(dict(metric=label,value=str(actual),unit=u,ap_ids=[target],references=[ref],
                           stat="mean",period="simulation_"+key,sources=[path] if ok else [],ok=ok))
    return checks,errors


def planner_simulations(payload):
    """只压缩给模型看的副本。工具历史、证据原件和最终校验都保留原始数值。"""
    evidence = []
    views = {}
    for item in payload.get("evidence", []):
        ap, ranks = _ranking(item)
        ref = item.get("evidence_id")
        if not ranks or not ref:
            evidence.append(item)
            continue
        data = item["data"]
        view = {k:data[k] for k in ("query_ref","data_status","effective_window","baseline") if k in data}
        view["ranking"] = [{k:r[k] for k in ("rank","name","candidate_id","status",
                           "benefit_score","risk_score","parameters","changed_parameters") if k in r}
                           for _,r in sorted(ranks.values(), key=lambda pair:pair[1]["rank"])]
        view["comparison"] = f"仅用独立一行 [仿真对比 {ref}] 展示 {ap} 前后指标，由程序填充。"
        views[ref] = view
        # 原候选名称只是模型输入；给规划器的副本不再传回这些未核实名称。
        args = {k:v for k,v in (item.get("arguments") or {}).items() if k != "candidates"}
        evidence.append({**item, "arguments":args, "data":view})
    history = []
    for entry in payload.get("history", []):
        if isinstance(entry,dict) and entry.get("tool")==_TOOL and entry.get("evidence_id") in views:
            args = {k:v for k,v in (entry.get("arguments") or {}).items() if k != "candidates"}
            entry = {**entry, "arguments":args,
                     "result":{**entry["result"],"data":views[entry["evidence_id"]]}}
        history.append(entry)
    return evidence, history
