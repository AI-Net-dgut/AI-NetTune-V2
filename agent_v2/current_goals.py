"""同窗方案约束研判：注册候选、统一仿真、程序排序、原有引用校验。"""
import re
from .forecast_compare import GOALS
from .forecast_constraints import evaluate, TRIGGER
from .goal_interpretation import normalized,interpret,explain
from .simulation_claims import _FIELDS, _num, _ranking
from .presentation import build_recommendations, _plan_sim_facts

FIELD={"rsrpDbm":"rsrp","sinrDb":"sinr","throughputMbps":"throughput",
       "latencyMs":"latency","packetLossPct":"packet_loss","resourceUtilizationPct":"prb_usage"}

def target(question):
    # 专项入口只处理明确单 AP 的方案约束；保留一般故障/历史/预测编排。
    if not re.search("方案|推荐|对策",question) or not re.search(TRIGGER,normalized(question)):
        return None
    if re.search(r"未来|预测|历史|原因|根因|案例|诊断|故障|频谱|拓扑|热力|UE|\d{4}-|\d[:：]\d|昨天|上周",question,re.I):
        return None
    ids=set(re.findall(r"(?<![A-Z0-9])AP-\d{2,3}(?![0-9])",question.upper()))
    return next(iter(ids)) if len(ids)==1 else None

def registered(ap):
    import plan_model
    from simulation_engine import DEFAULT_PARAMS
    base=dict(tilt=DEFAULT_PARAMS["tilt"],power=DEFAULT_PARAMS["tx_power"])
    templates=[t for kind in ("覆盖故障","网络拥塞","边缘弱用户") for t in plan_model._templates(ap,kind,base)]
    rows=[]; details={}
    for t in templates:
        params={p["key"] if "key" in p else p["id"]:p["suggestedValue"] for p in t["parameters"]}
        cid=t["slug"]
        rows.append(dict(id=cid,name=t["name"],parameters=params))
        details[cid]=t
    return rows,details

def plan(req,registry,call=None):
    ap=target(req.message)
    if not ap: return None
    candidates,templates=registered(ap)
    spec,trace=interpret(req.message,GOALS,ap,call)
    # 明确禁止推荐时宁可只展示仿真。
    if re.search("不推荐|不要推荐|不用推荐|无需推荐|不排名|只比较|仅比较",req.message):
        spec={}
    state=dict(ap=ap,spec=spec,interpretation=trace,templates=templates,comparison=None)
    def planner(p):
        rows=p["evidence"]
        if not rows:
            return dict(type="tool_call",tool="simulate_plan_candidates",arguments=dict(ap_id=ap,candidates=candidates))
        row=rows[-1]
        if row["status"]!="success": raise ValueError("候选仿真执行失败")
        d=row["data"]
        if d.get("data_status")!="ok":
            return dict(type="final",answer=f"本次窗口缺少有效方案仿真样本 {row['evidence_id']} 。")
        state["row"]=row
        a,ranks=_ranking(row)
        if a!=ap or not ranks: raise ValueError("方案仿真对象或排名缺失")
        text=[]
        # 原仿真排名只是证据坐标，不是用户约束排名。
        for rank,(_,r) in sorted(ranks.items()):
            for label,(field,unit) in _FIELDS.items():
                before,after=(_num(r[k].get(field)) for k in ("before","after"))
                if before is not None and after is not None:
                    text.append(f"{ap} 仿真排名第{rank}，{label} {before:f} {unit} → {after:f} {unit} {row['evidence_id']} 。")
        if not text: raise ValueError("缺少可核对仿真数值")
        return dict(type="final",answer="\n".join(text))
    return planner,state

def user_line(impact):
    if not impact or not isinstance(impact.get("counts"),dict):
        return "用户影响未核实。"
    fields=("benefited","degraded","unknown","unchanged")
    labels=("受益","受损","未知","未变化")
    values=[]
    for k,label in zip(fields,labels):
        ids=impact.get(k+"_ues")
        if not isinstance(ids,list) or len(ids)!=impact["counts"].get(k):
            return "用户影响未核实。"
        values.append(f"{label} {len(ids)} 个 UE"+("（"+ "、".join(ids[:12])+("等" if len(ids)>12 else "")+"）" if ids else ""))
    return "同基线用户影响："+"；".join(values)+"。"

def decision(spec, row, req, templates, call=None):
    data=row["data"]; ap,ranks=_ranking(row)
    expected={"start":req.window_start,"end":req.window_end}
    if (not ranks or data.get("effective_window")!=expected or data["scope"]["window"]!=expected
            or data["scope"]["scenario"]!=req.scenario or data["scope"]["ap_id"]!=ap
            or data.get("query_ref",{}).get("scenario")!=req.scenario):
        return {"decision":"unknown","ranking":[],"recommended_id":None},["缺少完整同窗仿真，暂不排序。"]
    base=data["baseline"]
    cards=[]; raw={}; metrics=[]
    for _,(_,r) in sorted(ranks.items()):
        cid=r["candidate_id"]; t=templates[cid]
        if cid in raw or t["name"]!=r["name"]: raise ValueError("候选不一致")
        params=r["parameters"]
        template_params={p.get("key",p.get("id")):p for p in t["parameters"]}
        if params.keys()!=template_params.keys(): raise ValueError("参数集合不一致")
        for k,v in params.items():
            if v!=template_params[k]["suggestedValue"]: raise ValueError("仿真未使用注册建议值")
        cards.append(dict(id=cid,name=r["name"]))
        raw[cid]={"parameters":[dict(key=k,type="enum" if isinstance(v,str) else "number",
                currentValue=base[k],suggestedValue=v,unit="dBm" if k=="tx_power" else "")
                for k,v in params.items()]}
        m={key:{phase:r[phase].get(field) for phase in ("before","after")} for key,field in FIELD.items()}
        metrics.append(m)
    required=set(spec.get("goal_metric",[]))|{x["metric"] for x in spec.get("hard_constraints",[]) if x["metric"] in GOALS}
    keys=[GOALS[k][0] for k in required]
    if any(_num(m[k][p]) is None for m in metrics for k in keys for p in ("before","after")) or any(
            any(m[k]["before"]!=metrics[0][k]["before"] for k in keys) for m in metrics):
        return {"decision":"unknown","ranking":[],"recommended_id":None},["必需指标缺失或不同基线，暂不排序。"]
    info,notes=evaluate(spec,cards,raw,metrics,GOALS)
    notes=[x.replace("历史基线","本次实测基线") for x in notes]
    info["evidence_id"]=row["evidence_id"]
    for r in info.get("candidates",[]):
        item=next((rr for _,rr in ranks.values() if rr["candidate_id"]==r["id"]),None)
        if item:
            r["user_impact"]=item.get("user_impact")
            r["tradeoffs"]=templates[r["id"]].get("tradeoffs",[])
    text,trace=explain(info,call)
    info["explanation"]=trace
    if text: notes.append(text)
    for cid in info.get("ranking",[])[:2]:
        r=next(x for x in info["candidates"] if x["id"]==cid)
        t=templates[cid]
        notes.append(f'「{r["name"]}」{user_line(r.get("user_impact"))}适用条件：{"；".join(t.get("conditions",[]))}。代价：{"；".join(t.get("tradeoffs",[]))}。')
    return info,notes

def display(result,req,state,call=None):
    if not isinstance(result,dict) or result.get("code")!=0 or "row" not in state:
        return
    data=result["data"]; row=state["row"]
    try:
        info,notes=decision(state["spec"] or {},row,req,state["templates"],call)
    except (ValueError,KeyError,TypeError,ArithmeticError):
        info={"decision":"unknown","ranking":[],"recommended_id":None}
        notes=["方案参数或证据无法核实，暂不推荐。"]
    info["goal_interpretation"]=state["interpretation"]
    cards=data.get("plans") or []
    # 防止展示层方案映射与已核对候选错绑。
    valid_ids={r["candidate_id"] for r in row["data"]["ranking"]}
    if ({p["id"] for p in cards}!={*valid_ids} or len(cards)!=len(valid_ids)
        or any(p.get("target_ap")!=state["ap"] or row["evidence_id"] not in p.get("evidence_ids",[]) for p in cards)):
        info["recommended_id"]=None;info["decision"]="unknown";info["ranking"]=[]
        notes=["方案展示与本次仿真证据未能对应，暂不推荐。"]
    view=data["presentation"]
    by_id={r["id"]:r for r in info.get("candidates",[])}
    priority=info.get("ranking",[])
    if priority:
        cards.sort(key=lambda p:priority.index(p["id"]) if p["id"] in priority else len(priority))
    for p in cards:
        cid=p["id"]
        if cid not in state["templates"]: continue
        t=state["templates"][cid]
        c=by_id.get(cid)
        p["rationale"]=("按用户目标排序第 "+str(priority.index(cid)+1)+"；" if cid in priority else
                         "未通过全部约束或不参与排名；") if c else "未核实约束排名；"
        p["rationale"]+="同一实测窗口、同一基线的候选仿真；不等于已实施。"
        p["prerequisites"]=t.get("conditions",[])
        p["risks"]=t.get("tradeoffs",[])
    selected=[p for p in cards if p["id"]==info["recommended_id"]]
    view["recommendations"]=build_recommendations(selected)
    # 原展示模块的默认关键数据取旧评分第一名。不得误当作用户约束首选。
    chosen=next((r for r in row["data"]["ranking"] if r["candidate_id"]==info["recommended_id"]),None)
    view["facts"]=_plan_sim_facts({**row,"data":{**row["data"],"ranking":[chosen]}}) if chosen else []
    reason={"recommend":"建议优先复核「"+(chosen or {}).get("name","")+"」。",
            "tie":"可行候选得分并列，不指定首选。","observe":"建议维持配置并继续观察。",
            "infeasible":"没有候选能确认满足全部硬约束。","unknown":"目标或约束无法完整核实，暂不推荐。"}
    summary=reason.get(info["decision"],reason["unknown"])
    view["verdict"]={**view["verdict"],"status":"info","label":"约束方案比较","summary":summary,
                     "confidence_note":"基于本次同基线仿真；未核实现场适用条件，未修改配置。"}
    for ev in data.get("evidence",[]):
        if ev["id"]==row["evidence_id"]:
            ev["summary"]="已完成注册候选的同窗仿真，用户约束排序见研判结论。原工具收益分不是用户目标排序。"
    view["limitations"]=list(view.get("limitations") or [])+notes+["仿真为经验模型估算，未执行配置变更。"]
    data["answer"]="原始仿真排名仅用于定位证据，不是用户目标的排名。\n"+data["answer"]
    data["answer"]+="\n用户目标与约束比较（本次实测窗口基线）\n"+"\n".join(notes)+"\n以上为同基线仿真，未修改配置。"
    data["answer_validation"]["plan_comparison"]=info
