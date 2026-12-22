"""本机校园预测样例。默认进程内离线，--llm 调用 8000 端口。"""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
PREVIEW = dict(scenario="校园", baseTime="2026-01-02 14:12:00",
               history=dict(start="2026-01-02 13:12:00", end="2026-01-02 14:12:00"),
               horizonMinutes=180)


def post(path, body):
    req = Request("http://127.0.0.1:8000/api/"+path,
                  data=json.dumps(body).encode(), headers={"Content-Type":"application/json"})
    try:
        with urlopen(req, timeout=240) as response:
            return json.load(response)
    except HTTPError as e:
        raise SystemExit(f"HTTP {e.code} "+e.read().decode(errors="replace")[:360])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--llm",action="store_true")
    live=parser.parse_args().llm
    if live:
        r=post("forecast/preview",PREVIEW)
    else:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
        os.environ["NETTUNE_V2_DEBUG_ENABLED"]="1"
        import main as backend
        from agent_v2.forecast_api import ForecastChat,forecast_chat
        r=backend.forecast_preview(backend.ForecastPreviewRequest(**PREVIEW))
    if not isinstance(r,dict) or r.get("code")!=0:
        raise SystemExit("预览失败，请确认校园数据和时间范围")
    p=r["data"]
    print("预览",p["status"],p["forecast"],"风险数",len(p["alerts"]))
    body=dict(forecast_id=p["id"],message="分析预测窗口内的主要风险、影响和可选方案",include_debug=True)
    r=post("v2/agent/forecast/chat",body) if live else forecast_chat(ForecastChat(**body))
    if not isinstance(r,dict):
        raise SystemExit(r.body.decode()[:360])
    if r["code"]!=0:
        raise SystemExit(str(r["message"]))
    d=r["data"]
    v=d["presentation"]["verdict"]
    check=d["answer_validation"]
    print("结论",v["status"],"方案",len(d["plans"]),"图表",len(d["charts"]),"依据选择",check.get("mode"))
    print(d["answer"][:400])
    if not (check["ok"] and check.get("window",{}).get("forecast")==p["forecast"]
            and d["evidence"][0]["cited"] and d["evidence"][0]["tool"]=="forecast"
            and v["status"]=="performance_warning" and d["plans"]
            and {"forecast_trend","forecast_coverage"} <= {c["kind"] for c in d["charts"]}
            and all(c.get("series",{}).get("predicted") for c in d["charts"])):
        raise SystemExit("样例与预期不符，请检查数据、图表序列及调试开关")
    if live and check.get("mode")!="llm":
        raise SystemExit("没有获得有效模型选择，请检查模型配置、调试开关及日志")
    print("[通过]", "真实模型选择" if live else "离线预测研判")


if __name__=="__main__":
    main()
