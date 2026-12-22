"""三种提问共享同一预测快照。--llm 会向本机服务发送一次预览和三次研判请求。"""
import argparse
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.check_v2_forecast_bridge import PREVIEW,post


def run(live):
    if live:
        p=post("forecast/preview",PREVIEW)["data"]
    else:
        os.environ.update(NETTUNE_ENABLE_LLM="0", NETTUNE_V2_DEBUG_ENABLED="1")
        import main
        from agent_v2.forecast_api import ForecastChat,forecast_chat
        p=main.forecast_preview(main.ForecastPreviewRequest(**PREVIEW))["data"]
    for goal,q in [("RSRP","按 RSRP 改善幅度比较 AP-03 的候选方案，说明优先级和代价。"),
                   ("吞吐量","优先提升吞吐量，AP-03 哪个方案更合适？"),
                   (None,"AP-03 哪个方案电费成本最低？")]:
        body=dict(forecast_id=p["id"],message=q,include_debug=True)
        r=post("v2/agent/forecast/chat",body) if live else forecast_chat(ForecastChat(**body))
        if not isinstance(r,dict):
            raise SystemExit(r.body.decode()[:400])
        if r.get("code")!=0:
            raise SystemExit(str(r.get("message")))
        d=r["data"]
        check=d["answer_validation"]
        comp=check.get("plan_comparison",{})
        print("目标",goal,"比较",comp.get("status"),"模型依据选择",check.get("mode"))
        print(d["answer"])
        plans=d["plans"]
        if (not check.get("ok") or comp.get("status")!="compared" or comp.get("goal")!=goal
                or len(plans)!=2 or not d["charts"]
                or any(x["target_ap"]!="AP-03" or x["name"] not in d["answer"] for x in plans)):
            raise SystemExit("方案或展示校验失败，请确认算法版本、数据与调试开关")
        if goal:
            def gain(plan):
                metric=next(m for m in plan["effects"] if m["metric"]==goal)
                return round(metric["after"]-metric["before"],3)
            ranking=sorted(plans,key=gain,reverse=True)
            if (gain(ranking[0])<=max(0,gain(ranking[1]))
                    or comp["recommended_id"]!=ranking[0]["id"]
                    or comp["ranking"]!=[x["id"] for x in ranking]
                    or "建议优先复核「"+ranking[0]["name"]+"」" not in d["answer"]):
                raise SystemExit("未通过独立收益复算或当前样例无唯一优胜方案")
        elif comp.get("recommended_id") or "建议优先复核" in d["answer"]:
            raise SystemExit("不应推断电费排名")
        if live and check.get("mode")!="llm":
            raise SystemExit("本次模型依据选择未通过，检查密钥、调试开关和模型服务")
        print("[通过]",goal or "无成本数据时不排名")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--llm",action="store_true")
    run(parser.parse_args().llm)
