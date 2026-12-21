"""默认离线，使用实际工具和固定答案；--llm 向本机发 4 条真实请求。"""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from urllib.error import URLError

START, END = "2026-01-03 09:00:00", "2026-01-03 10:00:00"
CASES = {
    "query_spectrum": ("仅查询校园 AP-01 频谱。按原始精度回答：功率均值 … dBm，占用率均值 …%，"
                       "共 … 条频谱采样，覆盖 … 个频段。", {
                           ("功率","mean"),("占用率","mean"),("频谱采样","count"),("频段","count")}),
    "get_topology": ("仅查询 AP-01 的拓扑，按模板回答：… 个 AP、… 个 UE、… 个节点、… 条连接。",
                     {(k,"count") for k in ("AP","UE","节点","连接")}),
    "get_heatmap": ("仅查询校园整网 RSRP 热力图。照录原始精度，按模板回答：… 个网格，"
                    "RSRP 均值 … dBm，最低 … dBm，最高 … dBm，中位数 … dBm。",
                    {("网格","count")} | {("RSRP",s) for s in ("mean","min","max","median")}),
    "compare_windows": ("查询校园整网吞吐量，和前一等长时段比较。照录原始精度和正负号，"
                        "只写吞吐量均值差 … Mbps，变化率 …%。",
                        {("吞吐量","mean_delta"),("吞吐量","mean_change_pct")}),
}


def draft(tool, d, wrong):
    if tool == "query_spectrum":
        s=d["statistics"]
        return (f"功率均值 {s['power_dbm']['mean']} dBm，占用率均值 "
                f"{999 if wrong else s['occupancy_pct']['mean']}%，共 {d['scope']['samples']} 条频谱采样，"
                f"覆盖 {d['scope']['band_count']} 个频段")
    if tool == "get_topology":
        t=d["detail"]
        return (f"{t['ap_count']} 个 AP、{t['ue_count']+int(wrong)} 个 UE、"
                f"{t['node_count']} 个节点、{t['link_count']} 条连接")
    if tool == "get_heatmap":
        t=d["value_stats"]
        return (f"{t['grid_count']} 个网格，RSRP 均值 {t['mean']} dBm，最低 {t['min']} dBm，"
                f"最高 {t['max']} dBm，中位数 {999 if wrong else t['median']} dBm")
    t=d["comparison"]["throughput"]
    return f"吞吐量均值差 {t['mean_delta']} Mbps，变化率 {999 if wrong else t['mean_change_pct']}%"


def replay(payload, tool, registry, wrong):
    from agent_v2.api import analyze, AnalysisRequest
    def plan(state):
        if not state["evidence"]:
            args = {"ap_id":"AP-01"} if tool in ("query_spectrum","get_topology") else {}
            return {"type":"tool_call","tool":tool,"arguments":args}
        return {"type":"final","answer":draft(tool,state["evidence"][0]["data"],wrong)+" E001 。"}
    return analyze(AnalysisRequest(**payload),registry,plan)


def audit(r,tool,required,wrong):
    if not isinstance(r,dict):
        raise ValueError("执行失败，请核对工具、项目数据和版本")
    d=r.get("data") or {}
    a=d.get("answer_validation") or {}
    m=a.get("metrics") or {}
    checks=m.get("checks",[])
    ids={e["id"] for e in d.get("evidence",[]) if e["tool"]==tool and e.get("cited") and e["status"]=="success"}
    got={(c["metric"],c["stat"]) for c in checks if c["ok"] and
         any(path.split(".")[0] in ids for path in c["sources"])}
    if wrong:
        bad={"query_spectrum":"占用率","get_topology":"UE","get_heatmap":"RSRP","compare_windows":"吞吐量"}[tool]
        ok=(r.get("code")==40901 and d.get("answer") is None and m.get("status")=="failed"
            and any(not c["ok"] and c["metric"]==bad for c in checks))
    else:
        w=a.get("window") or {}
        ok=(r.get("code")==0 and d.get("status")=="success" and a.get("ok") is True
            and m.get("status")=="passed" and w.get("status")=="passed"
            and list(w.get("requested") or [])==[START,END] and required<=got)
    print("[通过]" if ok else "[失败]",tool,"错值拦截" if wrong else "正例",r.get("code"),"核对项",len(checks))
    if not ok:
        print("缺失",sorted(required-got),"校验问题",a.get("violations"),"回答",str(d.get("answer") or "")[:300])
    return ok


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm",action="store_true")
    parser.add_argument("--case",choices=CASES)
    opts=parser.parse_args()
    if not opts.llm:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from agent_v2.registry import create_default_registry
        registry=create_default_registry()
    failed=0
    for tool,(message,required) in CASES.items():
        if opts.case and tool!=opts.case:
            continue
        payload=dict(scenario="校园",window_start=START,window_end=END,
                     message=message+" 每句必须引用对应证据编号，两侧留空格。")
        for wrong in ([False] if opts.llm else [False,True]):
            if opts.llm:
                req=Request("http://127.0.0.1:8000/api/v2/agent/chat",data=json.dumps({**payload, "include_debug": True}).encode(),
                            headers={"Content-Type":"application/json"})
                try:
                    with urlopen(req,timeout=240) as response:
                        r=json.load(response)
                except (URLError,TimeoutError) as e:
                    print("请求失败，请检查 v2_main:app",e)
                    return 1
            else:
                r=replay(payload,tool,registry,wrong)
            failed+=not audit(r,tool,required,wrong)
    return int(bool(failed))


if __name__=="__main__":
    sys.exit(main())
