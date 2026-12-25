"""校园 AP-03 固定预览，进程内复测，无需启动服务。"""
import argparse
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.check_v2_forecast_bridge import PREVIEW


def run(live):
    if not live:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
    os.environ["NETTUNE_V2_DEBUG_ENABLED"]="1"
    import main
    from agent_v2.forecast_api import ForecastChat,forecast_chat
    preview=main.forecast_preview(main.ForecastPreviewRequest(**PREVIEW))["data"]
    cases=[
        ("AP-03 改善 RSRP，吞吐量至少提升 4 Mbps、不得提高发射功率，推荐方案","recommend"),
        ("AP-03 改善 RSRP，吞吐量至少提升 100 Mbps，推荐方案","infeasible"),
        ("AP-03 比较方案，RSRP 权重 70%，吞吐量权重 30%","recommend"),
        ("AP-03 改善 RSRP，吞吐量至少提升 4 Mbps，成本最低，推荐方案","unknown")]
    errors=[]
    for i,(question,expected) in enumerate(cases):
        r=forecast_chat(ForecastChat(forecast_id=preview["id"],message=question,include_debug=True))
        if not isinstance(r,dict):
            raise SystemExit(r.body.decode()[:320])
        data=r.get("data") or {}
        val=data.get("answer_validation") or {}
        comp=val.get("plan_comparison") or {}
        plans=data.get("plans") or []
        chosen=comp.get("recommended_id")
        cards=(data.get("presentation") or {}).get("recommendations") or []
        print(question,"决策",comp.get("decision"),"预测依据选择",val.get("mode"))
        print(*comp.get("constraint_notes",[]),sep="\n")
        ok=(r.get("code")==0 and val.get("ok") and len(plans)==2 and comp.get("decision")==expected
            and (not live or val.get("mode")=="llm"))
        if expected=="recommend":
            ok=ok and any(p["id"]==chosen and "下调天线下倾角" in p["name"] for p in plans)
            ok=ok and [a.get("plan_id") for a in cards]==[chosen]
        else:
            ok=ok and not chosen and not cards
        if i==0:
            ok=ok and comp.get("ranking")==[chosen] and len(comp.get("candidates",[]))==3
        if not ok:
            errors.append(i+1)
        print("[通过]" if ok else "[待检查]")
    if errors:
        raise SystemExit("未通过序号 "+str(errors))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--llm",action="store_true")
    run(p.parse_args().llm)
