"""由本次方案接口原始数据核验展示字段，并进行单目标比较。"""
from decimal import Decimal
import re

from .presentation import _plan_from_v1, build_recommendations
from .forecast_review import finite

# key、单位、优化方向、目标词。百分比的差以百分点表示。
GOALS = {
    "RSRP": ("rsrpDbm","dBm",1,r"RSRP|覆盖"),
    "SINR": ("sinrDb","dB",1,r"SINR|信干噪比"),
    "吞吐量": ("throughputMbps","Mbps",1,r"吞吐|网速|速率"),
    "时延": ("latencyMs","ms",-1,r"时延|延迟"),
    "丢包率": ("packetLossPct","%",-1,r"丢包"),
    "PRB 利用率": ("resourceUtilizationPct","%",-1,r"PRB|资源利用率"),
}


def objective(question, alerts):
    # 不把没有仿真指标的目标悄悄替换为覆盖或吞吐量。
    if re.search(r"能耗|耗电|用电|电量|电耗|能效|耗能|能量|省电|耗电量|费用|便宜|经济|"
                 r"干扰|邻区|可靠性|稳定性|安全性|最低风险|风险最小|副作用|投诉|用户数|"
                 r"不想|不许|禁止|不得|不调|不变|不动|只改|不升|不降|别改|别调|限制|约束|"
                 r"不高于|不低于|不大于|不小于|至多|小于|大于|低于|高于|以内|以下|以上|最多|最少", question):
        return None
    if re.search(r"成本|预算|电费|最省|节能|功耗|不要|不能|不得|避免|不增加|不提高|不降低|不调整|不改|不动|只允许|不许|保持|尽量少|不增|不能超过|至少|不超过|前提|兼顾|权衡|综合|同时满足|[<>≤≥]",question):
        return None
    # “弱覆盖，优先吞吐量”以明确优先级为准。
    priority=re.findall(r"(?:优先(?:改善|保障|提高|提升|降低|考虑)?|按)\s*(RSRP|SINR|覆盖|吞吐量?|时延|延迟|丢包率?|PRB)",question,re.I)
    if priority:
        question=" ".join(priority)
    names = [name for name,(_,_,_,expr) in GOALS.items() if re.search(expr,question,re.I)]
    if len(names)==1:
        return names[0]
    if names:
        return None
    if re.search(r"优先|为主|为目标|最小|最大|最低|最高|最佳|最优|最少|最短",question):
        return None
    kinds={a.get("type") for a in alerts}
    if kinds=={"weak_coverage"}:
        return "RSRP"
    if kinds=={"congestion"}:
        return "吞吐量"
    return None


def _valid_parameter(param, simulated):
    """枚举只接受模板声明的非空选项，数值型保留边界和仿真一致性检查。"""
    kind = param.get("type", "number")
    current, value = param["currentValue"], param["suggestedValue"]
    if kind == "enum":
        options = param.get("options")
        if not isinstance(options, list) or not options:
            return False
        allowed = set()
        for option in options:
            item = option.get("value") if isinstance(option, dict) else None
            if not isinstance(item, str) or not item.strip() or item in allowed:
                return False
            allowed.add(item)
        if param["key"] == "capacity" and not allowed <= {"none", "one_carrier"}:
            return False
        return (all(isinstance(x, str) and x in allowed for x in (current, value, simulated))
                and value == simulated)
    if kind != "number" or param["key"] == "capacity":
        return False
    if not all(finite(x) for x in (current, value, simulated)) or value != simulated:
        return False
    for name, sign in (("min", 1), ("max", -1)):
        bound = param.get(name)
        if bound is not None and (not finite(bound) or sign * (value - bound) < 0):
            return False
    return True


def _parameter_text(raw, shown):
    if raw.get("type") == "enum":
        labels = {o["value"]: o.get("label") or o["value"] for o in raw["options"]}
        return f'{shown["name"]} {labels[raw["currentValue"]]}→{labels[raw["suggestedValue"]]}'
    return f'{shown["name"]} {shown["current"]}{shown["unit"]}→{shown["suggested"]}{shown["unit"]}'


def verify(raw, plan, data):
    """以方案服务和预览为准，不信任回答或展示卡中的派生差值。"""
    basis=raw["basis"]
    risk=basis["risk"]
    ap=risk["ap"]
    hist=data["history_window"]
    sim=raw["simulation"]
    scope={"scenario":data["scenario"],**hist}
    if (raw.get("origin")!="forecast" or raw["objectIds"]!=[ap]
            or basis["forecastId"]!=data["forecast_id"] or basis["basisWindow"]!=hist
            or (basis.get("targetWindow") or data["forecast_window"])!=data["target_window"]
            or raw["scope"]!=scope or sim["scope"]!=scope or sim["status"]!="completed"
            or sim["subject"]["type"]!="ap" or sim["subject"]["id"]!=ap
            or not any(a["target"]==ap and a["start"]==risk["start"] and a["end"]==risk["end"]
                       for a in data["risk"]["alerts"])):
        raise ValueError("方案与预测快照、风险对象或历史窗口不一致")
    expected=_plan_from_v1(raw,"E001")
    if (not raw["id"] or not raw["name"] or plan.get("source")!="forecast"
            or any(plan.get(k)!=expected[k] for k in (
                "id","name","target_ap","parameters","effects","prerequisites","risks","evidence_ids"))):
        raise ValueError("展示参数、效果或风险与原方案不一致")
    if not raw["parameters"] or len(raw["parameters"])!=len(sim["parameterValues"]):
        raise ValueError("缺少参数")
    seen=set()
    for param in raw["parameters"]:
        k=param["key"]
        if (k in seen or param["objectId"]!=ap or param.get("unavailableReason")
                or not _valid_parameter(param, sim["parameterValues"][k])):
            raise ValueError("参数不可用或与仿真输入不匹配")
        seen.add(k)
    metrics={}
    for m in sim["metrics"]:
        if (m["objectId"]!=ap or m["key"] in metrics or not finite(m["before"])
                or not finite(m["after"])):
            raise ValueError("仿真指标对象或数值无效")
        metrics[m["key"]]=m
    for key,unit,_,_ in GOALS.values():
        m=metrics[key]
        if m.get("unit",unit)!=unit:
            raise ValueError("单位不一致")
        if m.get("delta") is not None and m["delta"]!=round(m["after"]-m["before"],3):
            raise ValueError("差值不一致")
    return metrics


def fmt(n):
    s=format(Decimal(str(n)),"f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def compare(question,data,original,plans,call=None):
    """返回用户可读说明与调试信息，排名不改变原方案顺序或 ID。"""
    requested=bool(re.search(r"方案|对策|推荐|怎么处理|如何优化|怎么优化|怎么调整",question))
    compact = re.sub(r"\s+", "", question)
    # 只限制“推荐”时仍保留用户主动要求的比较，不按告警类型推断首选。
    negative = r"(?:不需要|无需|不要|不用|别|不必|暂不|不)"
    compare_only = bool(
        re.search(r"(?:比较|对比)[^，。！？；]{0,12}方案|方案(?:的)?(?:比较|对比)|仅比较|只比较|只对比|仅对比", compact)
        and re.search(negative + r"(?:给我|给出|做|进行)?(?:推荐|排名|排序|指定首选)", compact)
    )
    decline = re.search(
        negative + r"(?:给我|给出|提供|推荐|比较|对比|展示|列出|生成|考虑|显示|看|给|任何|处理|优化|具体|候选|的)*"
        r"(?:方案|建议|对策)(?!中|里|的)", compact)
    if decline and (not compare_only or "推荐" not in decline.group()):
        return "", {"status": "declined"}
    requested = requested or compare_only
    if requested and re.search(negative + r"(?:给我|给出|做|进行)?(?:推荐|排名|排序|指定首选)",compact):
        compare_only=True
    if not plans and not original:
        if not requested:
            return "",{"status":"not_requested"}
        return "本次没有可供比较的候选方案。",{"status":"empty"}
    try:
        raw={p["id"]:p for p in original}
        if not plans or len(raw)!=len(original) or len(raw)!=len(plans) or set(raw)!={p["id"] for p in plans}:
            raise ValueError("方案集合不一致")
        metrics=[verify(raw[p["id"]],p,data) for p in plans]
        if (len({p["target_ap"] for p in plans})!=1
                or len({p["configRevision"] for p in original})!=1
                or any(any(ms[k]["before"]!=metrics[0][k]["before"] for k,_,_,_ in GOALS.values())
                       for ms in metrics)):
            raise ValueError("不同对象、配置版本或仿真基线")
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
        return "候选方案的对象、参数或仿真基线未能核实，已暂停方案展示和推荐。",{"status":"invalid"}
    if not requested:
        return "",{"status":"not_requested","verified":True}
    goal=None if compare_only else objective(question,data["risk"]["alerts"])
    info={"status":"compared","goal":goal,"recommended_id":None,"ranking":[]}
    if compare_only:
        info["compare_only"] = True
    ap=plans[0]["target_ap"]
    hist=data["history_window"]
    lines=[f'{ap} 方案比较（历史基线 {hist["start"]} 至 {hist["end"]}）']
    def change(i,name):
        m=metrics[i][GOALS[name][0]]
        return Decimal(str(m["after"]))-Decimal(str(m["before"]))
    def benefit(i):
        return change(i,goal)*GOALS[goal][2]
    order=list(range(len(plans)))
    from .forecast_constraints import evaluate
    from .goal_interpretation import interpret, explain
    spec, trace=interpret(question,GOALS,ap,call) if not compare_only else (None,{})
    if spec is not None:
        result, notes=evaluate(spec,plans,raw,metrics,GOALS)
        info.update(result)
        info["goal"]=goal=next(iter(spec.get("goal_metric",[])),None)
        extra, explanation=explain(info,call)
        info["goal_interpretation"]=trace
        info["explanation"]=explanation
        if extra: notes.append(extra)
        info["constraint_notes"]=notes
        lines.extend(notes)
    elif goal:
        order.sort(key=benefit,reverse=True)
        info["ranking"]=[plans[i]["id"] for i in order]
        if len(order)<2:
            lines.append("仅一个候选，无法横向排名。")
        elif benefit(order[0])<=0:
            lines.append(f"没有方案改善{goal}，暂不推荐。")
        elif benefit(order[0])==benefit(order[1]):
            lines.append(f"最优{goal}收益并列，暂不指定首选。")
        else:
            best=plans[order[0]]
            info["recommended_id"]=best["id"]
            lines.append(f'仅按{goal}改善幅度，建议优先复核「{best["name"]}」。')
    elif compare_only:
        lines.append("按要求仅比较效果和代价，不推荐或排名。")
    else:
        lines.append("没有明确的单一可比目标或缺少约束数据，仅列出效果和代价，不作综合排名。")
    for i in order:
        plan=plans[i]
        params="、".join(_parameter_text(r, q) for r, q in
                        zip(raw[plan["id"]]["parameters"], plan["parameters"], strict=True))
        details=[]
        for label in dict.fromkeys([goal,*info.get("goal_metric",[]),"RSRP","吞吐量"]):
            if not label:
                continue
            key,unit,_,_=GOALS[label]
            m=metrics[i][key]
            diff=change(i,label)
            du={"dBm":"dB","%":"个百分点"}.get(unit,unit)
            details.append(f'{label} {fmt(m["before"])}→{fmt(m["after"])} {unit}（{"+" if diff>0 else ""}{fmt(diff)} {du}）')
        worse=[label for label in GOALS if change(i,label)*GOALS[label][2]<0]
        warning="、".join(worse)+"可能变差。" if worse else ""
        trade="，".join(raw[plan["id"]].get("tradeoffs") or []) or "代价未量化"
        cond="，".join(plan["prerequisites"]) or "适用条件待确认"
        lines.append(f'「{plan["name"]}」{params}。'+"，".join(details)+f"。需确认{cond}。{warning}{trade}。")
    lines.append("以上为历史基线仿真，不保证未来收益，未修改配置。")
    return "\n".join(lines),info


def attach(view,plans,question,data,original,call=None):
    text,info=compare(question,data,original,plans,call)
    if info["status"]=="declined" or info.get("compare_only"):
        view["recommendations"]=[]
    elif info["status"]=="invalid":
        view["recommendations"]=[]
        view["limitations"]=list(view.get("limitations") or [])+[text]
    elif "constraint_notes" in info:
        view["limitations"]=list(view.get("limitations") or [])+info["constraint_notes"]
        selected=[p for p in plans if p["id"]==info["recommended_id"]]
        view["recommendations"]=build_recommendations(selected)
    elif info["status"]=="compared" and info["recommended_id"]:
        cards=build_recommendations(plans)
        for card in cards:
            if card.get("plan_id")==info["recommended_id"]:
                card["detail"]=f'按{info["goal"]}改善幅度优先复核。'+(card.get("detail") or "")
        view["recommendations"]=cards
    elif plans and (info.get("verified") or info["status"]=="compared"):
        view["recommendations"]=build_recommendations(plans)
    return text,info
