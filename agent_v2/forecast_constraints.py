"""预测候选约束。仅接受可完整解析的明确条件，不用推测的成本或偏好填空。"""
import re
from decimal import Decimal as D
from fractions import Fraction
import operator

METRIC = r"RSRP|SINR|吞吐量|时延|丢包率|PRB利用率"
NUM = r"-?\d{1,6}(?:\.\d{1,4})?"
OPS = {"至少":">=","不低于":">=","不超过":"<=","至多":"<=","不高于":"<=",
       "大于":">","小于":"<","高于":">","低于":"<","≥":">=","≤":"<="}
TEST={">=":operator.ge,"<=":operator.le,">":operator.gt,"<":operator.lt}
LIMIT="|".join([*OPS,">=","<=",">","<"])
TRIGGER=r"至少|至多|不允许|不调高|不上调|不升|不动|不改变|不能超过|不希望|必须|满足|成本|预算|功耗|耗电|能耗|费用|电费|避免|保持|限制|以内|禁止|不低于|不高于|高于|低于|大于|小于|不得|不能|不提高|不增加|禁止|不调整|不降低|不超过|以上|以下|不小于|最多|不少于|权重|仅观察|不处置|约束|[<>≥≤]"
OBS="__observe__"


def extract(question, goals, ap):
    q=re.sub(r"\s+","",question).upper()
    if not re.search(TRIGGER,q):
        return None
    if any(a!=ap for a in re.findall(r"AP-?\d+",q)):
        return {}
    if re.search(r"\d\s*[,，、]\s*\d|\d\s+\d",question) or re.search("仅观察|不处置",q) and not re.search("比较|对比|纳入",q):
        return {}
    q=q.replace(ap,"")
    q=re.sub(r"(?:纳入|作为基线|要求|请|给我|帮我|候选方案|预测方案|方案|比较|对比|推荐|排序|排名|优先考虑|优先|仅观察|不处置|是否|哪个更好|哪个更合适|如何选择|按照|以此为目标|为目标|改善幅度|按|的|[，,。；;：:、？?])","",q)
    rules=[]
    weights={}
    name=lambda x: "PRB 利用率" if x=="PRB利用率" else x
    # 每个条件完整消费一次，未识别的限制不能被剩余已知目标掩盖。
    while q:
        m=re.match(r"(?:不得|不能|禁止|不)(提高|增加|调整|调高|上调)(?:发射)?功率",q)
        if m:
            rules.append(dict(metric="发射功率",field="delta",op="==" if m[1]=="调整" else "<=",value="0",unit="dB"))
        else:
            m=re.match(f"({METRIC})(提升|提高|改善|降低|减少)?({LIMIT})(提升|提高|改善|降低|减少)?({NUM})(MBPS|DBM|DB|MS|个百分点|%)",q)
            if m:
                key=name(m[1])
                _,unit,direction,_=goals[key]
                verb=m[2] or m[4]
                if m[2] and m[4]:
                    return {}
                if verb:
                    if (verb in ("降低","减少") and direction>0 or verb in ("提升","提高") and direction<0 or D(m[5])<0):
                        return {}
                    unit={"dBm":"dB","%":"个百分点"}.get(unit,unit)
                if unit.upper()!=m[6]:
                    return {}
                rules.append(dict(metric=key,field="gain" if verb else "after",
                                  op=OPS.get(m[3],m[3]),value=m[5],unit=unit))
            else:
                m=re.match(f"(改善|提升|提高|降低|减少)?({METRIC})(?:权重({NUM})(%)?)?",q)
                if not m:
                    return {}
                key=name(m[2])
                if key in weights or (m[1] in ("降低","减少") and goals[key][2]>0
                                      or m[1] in ("提升","提高") and goals[key][2]<0):
                    return {}
                weights[key]=(m[3],m[4])
        q=q[m.end():]
        if q.startswith(("并且","同时","以及")):
            q=q[2:]
        elif q.startswith(("和","且","并","与")):
            q=q[1:]
    if len(rules)>10 or not weights or (not rules and len(weights)==1 and not re.search("仅观察|不处置",question)):
        return {}
    if len(weights)>1 and any(v[0] is None for v in weights.values()):
        return {}
    if len({v[1] for v in weights.values()})!=1:
        return {}
    w={k:D(v or "1") for k,(v,_) in weights.items()}
    if min(w.values())<=0 or next(iter(weights.values()))[1] and sum(w.values())!=100:
        return {}
    return dict(goal_metric=list(w),direction={k:"up" if goals[k][2]>0 else "down" for k in w},
                hard_constraints=rules,soft_weights={k:str(v) for k,v in w.items()})


def evaluate(spec,plans,raw,metrics,goals):
    if not spec or OBS in raw:
        return dict(decision="unknown",ranking=[],recommended_id=None),["目标、单位或限制条件未能完整核实，不作约束排名。"]
    rows=[]
    for i,p in enumerate([*plans,dict(id=OBS,name="仅观察（维持历史基线）")]):
        watch=i==len(plans)
        def read(k,field):
            if k=="发射功率":
                if watch:
                    return D(0)
                params=raw[p["id"]]["parameters"]
                if any(a["key"] not in ("tilt","tx_power","capacity","beam_gain","offload_pct") for a in params):
                    return None
                tx=next((a for a in params if a["key"]=="tx_power"),None)
                if tx is None:
                    return D(0)
                if tx.get("unit")!="dBm" or tx.get("type","number")!="number":
                    return None
                return D(str(tx["suggestedValue"]))-D(str(tx["currentValue"]))
            key,_,sign,_=goals[k]
            m=metrics[0 if watch else i][key]
            before=D(str(m["before"]))
            after=before if watch else D(str(m["after"]))
            return after if field=="after" else sign*(after-before)
        checks=[]
        for c in spec["hard_constraints"]:
            val=read(c["metric"],c["field"])
            ok=None if val is None else TEST.get(c["op"],operator.eq)(val,D(c["value"]))
            checks.append(dict(**c,actual=None if val is None else str(val),ok=ok))
        rows.append(dict(id=p["id"],name=p["name"],checks=checks,eligible=all(c["ok"] is True for c in checks),
                         gains={k:str(read(k,"gain")) for k in spec["goal_metric"]}))
    eligible=[r for r in rows if r["eligible"]]
    weights={k:Fraction(v) for k,v in spec["soft_weights"].items()}
    scale={k:max([abs(Fraction(r["gains"][k])) for r in eligible] or [0]) or 1 for k in weights}
    def score(r):
        return sum(w*Fraction(r["gains"][k])/scale[k] for k,w in weights.items())/sum(weights.values())
    eligible.sort(key=score,reverse=True)
    for r in eligible:
        r["score"]=round(float(score(r)),6)
    top=eligible[0] if eligible else None
    decision="infeasible"
    if top:
        winners=[r for r in eligible if score(r)==score(top)]
        if any(r["id"]==OBS for r in winners):
            decision="observe"
        elif len(winners)>1:
            decision="tie"
        else:
            decision="recommend"
    best=top["id"] if decision=="recommend" else None
    lines=["先核对硬约束，再按改善幅度排序。仅观察以历史基线不变计，不代表未来不会变化。"]
    if len(weights)>1:
        lines.append("各指标按可行候选的最大绝对改善幅度归一化，再按权重加权平均："+"、".join(k+" "+v for k,v in spec["soft_weights"].items())+"。")
    for r in rows:
        details=[]
        for c in r["checks"]:
            label=c["metric"]+dict(after="调整后",gain="改善量",delta="变动")[c["field"]]
            outcome=("未知" if c["ok"] is None else "满足" if c["ok"] else "不满足")
            details.append(f'{label}要求 {c["op"]} {c["value"]} {c["unit"]}，实际 {c["actual"] or "未知"}（{outcome}）')
        details.append("入选，得分 "+str(r["score"]) if r["eligible"] else "不进入排名")
        lines.append("「"+r["name"]+"」"+"，".join(details)+"。")
    lines.append(dict(observe="仅观察达到最高分，建议保持配置并继续观察。",tie="最高分并列，不指定首选。",
                      infeasible="没有候选能确认满足全部条件，暂不推荐。").get(decision,
                      "建议优先复核「"+(top or {}).get("name","")+"」。"))
    return dict(**spec,decision=decision,candidates=rows,ranking=[r["id"] for r in eligible if r["id"]!=OBS],
                recommended_id=best),lines
