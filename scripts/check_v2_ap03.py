"""默认使用项目真实数据和固定决策。--llm 只发送一次前端原始请求。"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]
REQUEST = dict(message="分析 AP-03 当前性能问题的原因，给出处理方案并比较仿真预计效果",
               scenario="校园", window_start="2026-01-02 13:16:12", window_end="2026-01-02 14:16:12")


def replay():
    os.environ["NETTUNE_ENABLE_LLM"]="0"
    sys.path.insert(0,str(ROOT))
    from agent_v2.api import AnalysisRequest, analyze
    from agent_v2.registry import create_default_registry
    registry = create_default_registry()
    actions = [
        ("fault_diagnosis",{}),
        ("run_registered_test",{"test_id":"interference"}),
        ("run_registered_test",{"test_id":"low_throughput"}),
        ("simulate_plan_candidates",{"candidates":[
            {"id":"A","name":"调整倾角","parameters":{"tilt":4.0}},
            {"id":"B","name":"调整发射功率","parameters":{"tx_power":36.0}}]})]
    def planner(payload):
        rows = payload["evidence"]
        if len(rows)<len(actions):
            name, args = actions[len(rows)]
            return {"type":"tool_call","tool":name,"arguments":{"ap_id":"AP-03",**args}}
        detail=rows[0]["data"]["detail"]
        aps=detail["ap_comparison"]
        if len({ap["ap_id"] for ap in aps})<3:
            raise ValueError("缺少多 AP 对比数据")
        values="，".join(f'{ap["ap_id"]} RSRP均值 {ap["rsrp_avg"]}dBm' for ap in aps)
        return {"type":"final","answer":values+" E001 。数据范围 2026-01-01 至 2026-01-30 E001 。"
                "已核查干扰与吞吐量，仍需现场确认 E002 E003 。以下为仿真预计效果。\n[仿真对比 E004]"}
    result=analyze(AnalysisRequest(**REQUEST),registry,planner)
    if not isinstance(result,dict):
        raise RuntimeError("编排失败，请核对数据和工具版本")
    return result


def audit(result, live):
    d=result.get("data") or {}
    p=d.get("presentation") or {}
    v=p.get("verdict") or {}
    check=d.get("answer_validation") or {}
    w=check.get("window") or {}
    metrics=(check.get("metrics") or {}).get("checks",[])
    rows=d.get("evidence") or []
    sim_ids={e["id"] for e in rows if e.get("tool")=="simulate_plan_candidates"
             and e.get("status")=="success" and e.get("cited")}
    checks={
        "有效回答": result.get("code")==0 and d.get("status")=="success" and check.get("ok") is True
                   and bool(d.get("answer")) and "[仿真对比" not in d["answer"],
        "请求窗口": w.get("status")=="passed" and list(w.get("requested") or [])==[REQUEST["window_start"],REQUEST["window_end"]],
        "展示字段": set(p)>={"verdict","facts","causes","limitations","recommendations","data_quality","coverage"}
                   and v.get("target")=="AP-03" and bool(p.get("facts")),
        "可读证据": bool(rows) and all({"title","summary","targets","window","data_status"}<=set(e) for e in rows),
        "图表引用字段":isinstance(d.get("charts"),list),
        "本次仿真方案":any(x.get("target_ap")=="AP-03" and x.get("effects")
                            and sim_ids.intersection(x.get("evidence_ids",[])) for x in d.get("plans",[])),
        "仿真前后核对": all(any(m.get("period")==period and m.get("ok") and m.get("ap_ids")==["AP-03"]
                          and sim_ids.intersection(m.get("references",[])) for m in metrics)
                          for period in ("simulation_before","simulation_after")),
    }
    if not live:
        checks["同句三对象"]={a for m in metrics if m.get("period")=="current_window" and m.get("ok")
                               for a in m.get("ap_ids",[])}=={"AP-01","AP-02","AP-03"}
        checks["末步范围纠正"]=d.get("retry_count")==1 and check.get("revision_kind")=="range_cleanup"
    print("业务码",result.get("code"),"调用",d.get("tool_calls"),"修订",d.get("retry_count"),"核对项",len(metrics))
    print("结论",v.get("status"),v.get("target"),"方案",len(d.get("plans",[])),"图表",len(d.get("charts",[])))
    print("未通过项",[k for k,ok in checks.items() if not ok],"校验原因",check.get("violations"))
    return all(checks.values())


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--llm",action="store_true")
    args=cli.parse_args()
    if args.llm:
        req=Request("http://127.0.0.1:8000/api/v2/agent/chat",data=json.dumps({**REQUEST, "include_debug": True}).encode(),
                    headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=240) as res:
            result=json.load(res)
        path=ROOT/"reports"/datetime.now().strftime("v2_ap03_%Y%m%d_%H%M%S_%f.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"request":{**REQUEST,"include_debug":True},"response":result},ensure_ascii=False,indent=2),encoding="utf8")
        print("本机复测记录（无需提交）",path)
    else:
        result=replay()
    passed=audit(result,args.llm)
    print("[通过]" if passed else "[待检查]", "AP-03 真实请求" if args.llm else "AP-03 固定决策回放")
    return 0 if passed else 1


if __name__=="__main__":
    try:
        sys.exit(main())
    except (URLError,TimeoutError) as exc:
        sys.exit(f"请检查 8000 端口的 v2_main:app：{exc}")
