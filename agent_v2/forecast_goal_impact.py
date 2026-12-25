"""复用历史基线仿真：只有全部前后指标复算一致才允许关联 UE 集合。"""
from .current_goals import FIELD,user_line
from .user_impact import classify_user_impact

def impact(backend, raw, data):
    import plan_model
    ap=raw["objectIds"][0]
    hist=data["history_window"]
    rows=backend.filter_rows(data["scenario"],hist["start"],hist["end"],ap_id=ap)
    if not rows: raise ValueError("无样本")
    delta=plan_model._deltas_from_values(raw["simulation"]["parameterValues"],raw)
    adjusted=plan_model.apply_deltas(rows,*delta,ap)
    for m in raw["simulation"]["metrics"]:
        key=FIELD.get(m["key"])
        if not key: continue
        if (m["objectId"]!=ap or plan_model._mean(rows,key)!=m["before"]
                or plan_model._mean(adjusted,key)!=m["after"]):
            raise ValueError("本次样本复算与预测方案历史基线不一致")
    return classify_user_impact(rows,adjusted)

def attach_impacts(backend, originals, data, comparison, review):
    """仅在约束排序请求中核查前两名；不把历史 UE 影响冒充未来受益人数。"""
    if not comparison.get("goal_metric") or not comparison.get("ranking"):
        return
    by_id={r["id"]:r for r in originals}
    items={r["id"]:r for r in comparison.get("candidates",[])}
    for cid in comparison["ranking"][:2]:
        raw=by_id[cid]; hist=data["history_window"]; ap=raw["objectIds"][0]
        eid=f'E{len(review["steps"])+2:03d}'
        step=dict(tool="forecast_plan_user_impact",status="unavailable",plan_id=cid)
        review["steps"].append(step)
        try:
            result=impact(backend,raw,data)
            if not result.get("per_ue"):
                raise ValueError("缺少用户样本")
            info={k:v for k,v in result.items() if k!="per_ue"}
        except (ValueError,TypeError,AttributeError,KeyError,ArithmeticError):
            review["limitations"].append(f'「{raw["name"]}」未能核实同历史基线的用户影响，不估计未来受益或受损用户。')
            continue
        note=f'「{raw["name"]}」历史基线仿真：'+user_line(info)+f"（{eid}，不是未来实测）。"
        items[cid]["user_impact"]=info
        items[cid]["impact_evidence_id"]=eid
        step.update(status="success",evidence_id=eid)
        review["evidence"].append(dict(id=eid,tool="forecast_plan_user_impact",status="success",cited=True,
            title="方案历史基线用户影响",summary=note,window=hist,data_status="ok",
            targets=[dict(object_type="ap",object_id=ap)]))
        review["notes"].append(note)
