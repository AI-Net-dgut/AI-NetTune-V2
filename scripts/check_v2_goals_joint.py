"""当前窗口约束排序验收，进程内接口调用，无需另开后端。"""
import argparse,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
def run(live):
    if not live: os.environ["NETTUNE_ENABLE_LLM"]="0"
    os.environ["NETTUNE_V2_DEBUG_ENABLED"]="1"
    from agent_v2.api import AnalysisRequest,analyze,chat_v2
    from agent_v2.registry import create_default_registry
    from agent_v2.current_goals import plan,display
    cases=[
        ("AP-03 改善RSRP，不得提高发射功率，推荐方案","recommend"),
        ("AP-03 改善RSRP，吞吐量至少提升1000Mbps，推荐方案","infeasible"),
        ("AP-03 比较方案，RSRP权重70%，吞吐量权重30%","recommend"),
        ("AP-03 改善RSRP，成本最低，推荐方案","unknown"),
    ]
    failures=[]; llm=0; explanation=0
    for q,expected in cases:
        req=AnalysisRequest(message=q,window_start="2026-01-02 13:16:12",
                window_end="2026-01-02 14:16:12",include_debug=True)
        if live: result=chat_v2(req)
        else:
            reg=create_default_registry()
            planner,state=plan(req,reg)
            result=analyze(req,reg,planner)
            display(result,req,state)
        if not isinstance(result,dict): raise SystemExit(result.body.decode()[:500])
        d=result.get("data") or {}; check=d.get("answer_validation") or {}; c=check.get("plan_comparison") or {}
        chosen=c.get("recommended_id"); cards=d.get("presentation",{}).get("recommendations") or []
        trace=c.get("goal_interpretation",{})
        selector=trace.get("selection")
        exp=c.get("explanation",{}).get("selection")
        print(q,"业务码",result["code"],"决策",c.get("decision"),"首选",chosen,"目标识别",selector,"解释",exp)
        if trace.get("disagreement"): print("目标回退原因",trace["disagreement"])
        if trace.get("first_issue"): print("首次校验",trace["first_issue"],"复核后通过")
        for r in c.get("candidates",[]):
            if r.get("id") in c.get("ranking",[])[:2]:
                print(r["name"],(r.get("user_impact") or {}).get("counts"))
        ok=(result["code"]==0 and check.get("ok") and c.get("decision")==expected and
            ((chosen and [p.get("plan_id") for p in cards]==[chosen]) if expected=="recommend" else (not chosen and not cards)))
        if expected=="recommend":
            ok=ok and all(r.get("user_impact") for r in c.get("candidates",[]) if r["id"] in c["ranking"][:2])
        if q==cases[0][0]: ok=ok and chosen=="tilt"
        if not ok: failures.append(q)
        llm+=selector=="llm_verified"; explanation+=exp=="llm_verified"
        print("[通过]" if ok else "[待检查]")
    print("当前窗口通过",len(cases)-len(failures),"/",len(cases),"模型目标核实",llm,"模型解释核实",explanation)
    return not failures and (not live or bool(llm and explanation))
def run_forecast(live):
    from scripts.check_v2_forecast_bridge import PREVIEW
    import main
    from agent_v2.forecast_api import ForecastChat,forecast_chat
    preview=main.forecast_preview(main.ForecastPreviewRequest(**PREVIEW))["data"]
    questions=[
        ("AP-03 改善RSRP，不得提高发射功率，推荐方案","recommend"),
        ("AP-03 改善RSRP，吞吐量至少提升1000Mbps，推荐方案","infeasible"),
    ]
    failures=[]
    for q,expected in questions:
        result=forecast_chat(ForecastChat(forecast_id=preview["id"],message=q,include_debug=True))
        if not isinstance(result,dict): raise SystemExit(result.body.decode()[:500])
        d=result["data"]; check=d["answer_validation"]; c=check.get("plan_comparison") or {}
        trace=c.get("goal_interpretation",{})
        sel=trace.get("selection"); exp=c.get("explanation",{}).get("selection")
        print(q,"预测决策",c.get("decision"),"目标识别",sel,"解释",exp,"模型依据选择",check.get("mode"))
        if trace.get("disagreement"): print("目标回退原因",trace["disagreement"])
        if trace.get("first_issue"): print("首次校验",trace["first_issue"],"复核后通过")
        ok=result["code"]==0 and check.get("ok") and c.get("decision")==expected
        if expected=="recommend":
            top=next((r for r in c.get("candidates",[]) if r["id"]==c.get("recommended_id")),{})
            ref=top.get("impact_evidence_id")
            ev=next((e for e in d.get("evidence",[]) if e["id"]==ref),{})
            print("历史基线用户影响", (top.get("user_impact") or {}).get("counts"),"证据",ref)
            ok=ok and bool(top.get("user_impact")) and ev.get("cited") and ev.get("window")==preview["history"]
            ok=ok and (not live or sel=="llm_verified" and exp=="llm_verified")
        else: ok=ok and not c.get("recommended_id")
        print("[通过]" if ok else "[待检查]")
        if not ok: failures.append(q)
    print("预测通过",len(questions)-len(failures),"/",len(questions))
    return not failures

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--llm",action="store_true");p.add_argument("--all",action="store_true")
    a=p.parse_args()
    # 即使当前窗口未验收也继续独立检查预测，保留两部分完整结果。
    current=run(a.llm)
    forecast=run_forecast(a.llm) if a.all else None
    print("当前窗口验收", "通过" if current else "未通过",
          "预测验收", "未执行" if forecast is None else "通过" if forecast else "未通过")
    if not current or forecast is False:
        raise SystemExit("仍有场景或真实模型决策未验收")
