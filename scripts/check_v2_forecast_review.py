"""真实数据验收。离线模式不调用外部模型。"""
import argparse
import sys
import os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.check_v2_forecast_bridge import PREVIEW,post


def check(live):
    if live:
        p=post("forecast/preview",PREVIEW)["data"]
    else:
        os.environ.update(NETTUNE_ENABLE_LLM="0",NETTUNE_V2_DEBUG_ENABLED="1")
        import main
        from agent_v2.forecast_api import ForecastChat,forecast_chat
        p=main.forecast_preview(main.ForecastPreviewRequest(**PREVIEW))["data"]
    body=dict(forecast_id=p["id"],message="请核查 AP-03 预测风险的原因，结合历史频谱和 KPI 给出依据。",
              include_debug=True)
    r=post("v2/agent/forecast/chat",body) if live else forecast_chat(ForecastChat(**body))
    if not isinstance(r,dict):
        raise SystemExit(r.body.decode()[:500])
    if r.get("code")!=0:
        raise SystemExit(r.get("message"))
    d=r["data"]
    print(d["answer"])
    steps=d.get("steps",[])
    ev=d["evidence"]
    print("调用",[(s["tool"],s["status"],s.get("selection")) for s in steps])
    print("方案",len(d["plans"]),"图表",len(d["charts"]))
    if (len(steps)!=3 or len(ev)!=3 or not d["answer_validation"]["ok"]
            or not d["plans"] or not d["charts"] or "AP-03" not in d["answer"]
            or "历史核查" not in d["answer"] or "AP-01" in d["answer"] or "AP-02" in d["answer"]
            or {e["tool"] for e in ev[1:]}!={"query_kpi","query_spectrum"}
            or any(e["window"]!=p["history"] or not e["cited"] or "AP-03" not in e["summary"]
                   for e in ev[1:])):
        raise SystemExit("核查未通过，请核对校园样例数据与调试开关")
    if live and (d["answer_validation"].get("mode")!="llm"
                 or not any(s.get("selection")=="llm" for s in steps[1:])):
        raise SystemExit("已获得结果，但未验证真实模型的依据和工具选择")
    print("[通过] AP-03 同对象预测与历史双工具核查")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--llm",action="store_true")
    check(parser.parse_args().llm)
