"""V2 批量验收。默认本地固定决策，--llm 才会向本机服务逐条发送请求。"""
import argparse
import http.client
import json
import math
import os
import statistics
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__:
    from . import check_v2_ap03 as ap03, check_v2_p1 as p1
else:
    import check_v2_ap03 as ap03, check_v2_p1 as p1

AP = {"ap01":"AP-01", "ap02":"AP-02"}
CORE = ["ap03","ap01","ap02","empty","invalid"]
ALL = CORE + list(p1.CASES)
SIM = "simulate_plan_candidates"
LIMIT = 240


def payload(case):
    if case == "ap03":
        return dict(ap03.REQUEST)
    a,b = p1.START,p1.END
    if case in AP:
        if case == "ap02":
            a,b = ap03.REQUEST["window_start"], ap03.REQUEST["window_end"]
        message = f"仅查询 {AP[case]} 的 RSRP 均值。按原始精度写出 AP 编号、RSRP 均值、单位和证据编号，放在同一句。"
    elif case in ("empty","invalid"):
        message = "仅查询整网 RSRP 均值，无采样时说明数据不足。"
        if case == "empty":
            a,b = "2026-02-10 09:00:00","2026-02-10 10:00:00"
        else:
            a,b = b,a
    else:
        message = p1.CASES[case][0]
    return dict(message=message,scenario="校园",window_start=a,window_end=b)


def live(case, req):
    conn = http.client.HTTPConnection("127.0.0.1",8000,timeout=LIMIT)
    try:
        conn.request("POST","/api/v2/agent/chat",json.dumps(req).encode(),
                     {"Content-Type":"application/json"})
        res = conn.getresponse()
        raw = res.read()
        try:
            return res.status,json.loads(raw)
        except ValueError:
            return res.status,{"message":"非 JSON 响应","preview":raw[:300].decode(errors="replace")}
    finally:
        conn.close()


def offline(case, req):
    from agent_v2.api import AnalysisRequest, analyze
    from agent_v2.registry import create_default_registry
    from pydantic import ValidationError
    try:
        model = AnalysisRequest(**req)
    except ValidationError as exc:
        # 先确认唯一错误确实来自时间顺序，再走项目注册的全局处理器。
        errors=exc.errors(include_context=False)
        if case!="invalid" or len(errors)!=1 or "开始时间晚于结束时间" not in errors[0]["msg"]:
            raise
        import asyncio
        from fastapi.exceptions import RequestValidationError
        from main import app
        handler=app.exception_handlers[RequestValidationError]
        response=asyncio.run(handler(None,RequestValidationError(errors)))
        return response.status_code,json.loads(response.body)
    if case == "ap03":
        return 200,ap03.replay()
    reg = create_default_registry()
    if case in p1.CASES:
        return 200,p1.replay(req,case,reg,False)
    def planner(state):
        if not state["evidence"]:
            args = {"ap_id":AP[case]} if case in AP else {}
            return dict(type="tool_call",tool="query_kpi",arguments=args)
        text = "没有采样。"
        if case in AP:
            from agent_v2.metric_validator import _extract
            reply = state["evidence"][0]["data"]["reply"]
            value = next(x for name,x,u in _extract(reply) if name=="RSRP")
            text = f"{AP[case]} RSRP 均值 {value} dBm E001 。"
        return dict(type="final",answer=text)
    return 200,analyze(model,reg,planner)


def audit(case, req, http, body):
    if case=="invalid":
        if req!=payload("invalid") or req["window_start"]<=req["window_end"]:
            return ["倒置窗口测试输入不符合预期"]
        if (http==400 and body.get("code")==40001 and body.get("message")=="参数校验失败"
                and "data" in body and body["data"] is None):
            return []
        return [f"倒置窗口应返回 HTTP 400、40001、参数校验失败及空 data，实际 {http} / {body.get('code')} / {body.get('message')}"]
    d=body.get("data") or {}
    c=d.get("answer_validation") or {}
    if http!=200 or body.get("code")!=0 or d.get("status")!="success":
        return [f"HTTP {http} 业务码 {body.get('code')} {body.get('message','')}"]+list(c.get("violations") or [])
    issues=[]
    def need(ok, reason):
        if not ok:
            issues.append(reason)
    p=d.get("presentation") or {}
    v=p.get("verdict") or {}
    rows=d.get("evidence") or []
    w=c.get("window") or {}
    m=c.get("metrics") or {}
    checks=m.get("checks") or []
    need(c.get("ok") is True and not c.get("violations"),"回答校验失败")
    need(isinstance(d.get("answer"),str) and d["answer"].strip() and "[仿真对比" not in d["answer"],"回答为空或存在占位符")
    need(set(p)>={"verdict","facts","causes","limitations","recommendations","data_quality","coverage"}
         and v.get("status"),"展示字段缺失")
    need(isinstance(d.get("plans"),list) and isinstance(d.get("charts"),list),"方案或图表字段类型错误")
    need(rows and len(rows)==d.get("tool_calls") and len({e["id"] for e in rows})==len(rows),"证据数量或编号异常")
    need(d.get("retry_count") in (0,1) and bool(d.get("initial_violations"))==bool(d.get("retry_count")),"修订记录不一致")
    need(list(w.get("requested") or [])==[req["window_start"],req["window_end"]],"请求窗口不一致")
    if case=="empty":
        need(v.get("status")=="insufficient_data" and c.get("kind")=="data_availability"
             and p.get("data_quality",{}).get("data_status")=="no_data"
             and any(e.get("tool")=="query_kpi" and e.get("status")=="success" for e in rows),"无数据未正确识别")
        need(not d.get("plans") and not d.get("charts") and not p.get("facts"),"无数据仍展示数据或方案")
        return issues
    need(w.get("status")=="passed" and not w.get("violations"),"窗口校验失败")
    ids=set(c.get("valid_evidence") or []) & set(c.get("cited_evidence") or [])
    cited={e["id"]:e["tool"] for e in rows if e.get("status")=="success" and e.get("cited") and e["id"] in ids}
    need(v.get("status")!="insufficient_data","正常窗口意外返回数据不足")
    need(bool(d.get("versions")) and all(e.get("versions")==d["versions"] for e in rows),
         "证据版本缺失或与响应版本不符")
    need(bool(cited) and all({"title","summary","targets","window","data_status"}<=set(e) for e in rows),"缺少有效引用或可读证据")
    need(m.get("status")=="passed" and len(checks)==m.get("checked") and checks and
         all(x.get("ok") is True for x in checks),"指标未核实")
    def bound(x,tool):
        return any(cited.get(path.split(".")[0])==tool and path.split(".")[0] in x.get("references",[])
                   for path in x.get("sources",[]))
    if case in AP:
        need(v.get("target")==AP[case] and any(x.get("metric")=="RSRP" and x.get("stat")=="mean"
             and x.get("period")=="current_window" and x.get("ap_ids")==[AP[case]] and bound(x,"query_kpi")
             for x in checks),"目标 AP 或 RSRP 实测证据未绑定")
        need(all(not x.get("ap_ids") or x["ap_ids"]==[AP[case]] for x in checks),"单 AP 请求混入其他对象的指标")
    elif case=="ap03":
        need(v.get("target")=="AP-03" and p.get("facts") and "fault_diagnosis" in cited.values(),"AP-03 研判证据缺失")
        sim={k for k,t in cited.items() if t==SIM}
        need(any(x.get("target_ap")=="AP-03" and x.get("effects") and sim.intersection(x.get("evidence_ids",[]))
                 for x in d.get("plans",[])),"缺少 AP-03 本次仿真方案")
        pairs={"before":set(),"after":set()}
        for x in checks:
            for phase in pairs:
                if x.get("period")!="simulation_"+phase:
                    continue
                need(x.get("ap_ids")==["AP-03"] and bound(x,SIM),"仿真对象或引用错误")
                for path in x.get("sources",[]):
                    if path.split(".")[0] in sim and "."+phase+"." in path:
                        pairs[phase].add((x["metric"],path.replace("."+phase+".",".")))
        need(pairs["before"] and pairs["before"]==pairs["after"],"仿真前后值没有按方案配对")
    else:
        got={(x.get("metric"),x.get("stat")) for x in checks if bound(x,case)}
        need(p1.CASES[case][1]<=got,"缺少已绑定工具的指定统计量")
    return issues


def execute(case, send):
    req=payload(case)
    if send is live and case!="invalid":
        req["include_debug"]=True
    start=time.monotonic()
    result={"case":case,"request":req,"http":None,"code":None,"calls":None,"retry":None,"issues":[]}
    try:
        status,body=send(case,req)
        result.update(http=status,response=body)
        d=body.get("data") or {}
        v=(d.get("presentation") or {}).get("verdict") or {}
        result.update(code=body.get("code"),calls=d.get("tool_calls"),retry=d.get("retry_count"),
                      verdict=v.get("status"),target=v.get("target"),plans=len(d.get("plans") or []),
                      charts=len(d.get("charts") or []),versions=d.get("versions"))
        result["issues"]=audit(case,req,status,body)
    except Exception as exc:
        result["issues"]=[f"{type(exc).__name__} {exc}"]
    result["seconds"]=round(time.monotonic()-start,3)
    if result["seconds"]>=LIMIT:
        result["issues"].append("达到前端 240 秒超时线")
    result["passed"]=not result["issues"]
    return result


def summary(rows):
    normal=[r for r in rows if r["case"]!="invalid"]
    retried=[r for r in normal if r["retry"]==1]
    times=sorted(r["seconds"] for r in normal if r["http"] is not None)
    calls=[r["calls"] for r in normal if type(r["calls"]) is int and r["calls"]>=0]
    def ratio(items):
        return f"{sum(r['passed'] for r in items)}/{len(items)}" if items else "无样本"
    verdicts=sorted({str(r.get("verdict")) for r in normal if r["case"]=="ap03" and r["passed"]})
    versions={json.dumps(r["versions"],sort_keys=True) for r in normal if r.get("versions")}
    return {"逐场景":{k:ratio([r for r in rows if r["case"]==k]) for k in dict.fromkeys(r["case"] for r in rows)},
            "总通过":ratio(rows),"分析通过":ratio(normal),"首次通过":ratio([dict(r,passed=r["passed"] and r["retry"]==0) for r in normal]),
            "修订后通过":ratio(retried),"平均工具次数":round(statistics.mean(calls),2) if calls else None,
            "响应耗时样本":len(times),"中位秒":round(statistics.median(times),3) if times else None,
            "P95秒":times[math.ceil(.95*len(times))-1] if times else None,
            "AP03通过次数":ratio([r for r in normal if r["case"]=="ap03"]),
            "AP03结论类别":verdicts,"版本组数":len(versions),
            "失败原因":dict(Counter(str(i) for r in rows for i in set(map(str,r["issues"]))))}


def recheck(path):
    """只读复核原始 live 记录。调用原有判定逻辑，保留当次耗时和超时判定。"""
    meta=json.loads((path/"summary.json").read_text(encoding="utf8"))
    order=meta["planned"]
    if (meta["mode"]!="live" or not isinstance(order,list) or not order
            or meta["completed"]!=len(order) or any(case not in ALL for case in order)):
        raise ValueError("请选择一次已完整执行的 live 报告目录")
    rows=[]
    for i,case in enumerate(order,1):
        name=f"{i:02}_{case}.json"
        old=json.loads((path/name).read_text(encoding="utf8"))
        expected=payload(case)
        recorded=old["request"]
        if isinstance(recorded,dict) and recorded.get("include_debug") is True and case!="invalid":
            expected["include_debug"]=True
        if old["case"]!=case or recorded!=expected:
            raise ValueError(name+" 与预定场景不匹配")
        sec=old["seconds"]
        if type(sec) not in (int,float) or not math.isfinite(sec) or sec<0:
            raise ValueError(name+" 耗时无效")
        if "response" not in old:
            r={**old,"passed":False,"issues":old.get("issues") or ["缺少原始响应"]}
        else:
            r=execute(case,lambda *_:(old["http"],old["response"]))
            r["seconds"]=sec
            if sec>=LIMIT:
                r["issues"].append("达到前端 240 秒超时线")
                r["passed"]=False
        rows.append(r)
        print(name, "通过" if r["passed"] else "待检查", r["http"], r["code"], str(r["issues"])[:200])
    stats=summary(rows)
    passed=all(r["passed"] for r in rows) and len(stats["AP03结论类别"])<=1 and stats["版本组数"]<=1
    dest=path/datetime.now().strftime("recheck_%Y%m%d_%H%M%S_%f.json")
    report={"mode":"recheck","passed":passed,"planned":order,**stats,
            "results":[{k:r.get(k) for k in ("case","passed","http","code","issues","seconds")} for r in rows]}
    with dest.open("x",encoding="utf8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(stats,ensure_ascii=False,indent=2))
    print("[通过]" if passed else "[待检查]", "历史响应复核（未发送请求）",dest)
    return int(not passed)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--llm",action="store_true")
    group=cli.add_mutually_exclusive_group()
    group.add_argument("--all",action="store_true",help="增加频谱、拓扑、热力、窗口对比")
    group.add_argument("--case",choices=ALL)
    cli.add_argument("--repeat",type=int,choices=range(1,11),help="每个选中场景的轮数")
    cli.add_argument("--recheck",type=Path,help="从完整 live 报告目录复核，不发送请求")
    args=cli.parse_args()
    if args.recheck:
        if args.llm or args.all or args.repeat or args.case:
            cli.error("--recheck 需单独使用")
        try:
            return recheck(args.recheck)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            cli.error(f"复核未完成，检查原始记录：{exc}")
    if not args.llm:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
        sys.path.insert(0,str(ROOT))
    cases=[args.case] if args.case else ALL if args.all else CORE
    order=cases*(args.repeat or 1)
    if not args.repeat and not args.case and args.llm:
        order=[*cases[:2],"ap03",*cases[2:],"ap03"]
    mode="live" if args.llm else "offline"
    path=ROOT/"reports"/("v2_stability_"+mode+"_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    path.mkdir(parents=True)
    print(mode,"共",len(order),"项，报告目录",path,flush=True)
    rows=[]
    for i,case in enumerate(order,1):
        r=execute(case,live if args.llm else offline)
        rows.append(r)
        (path/f"{i:02}_{case}.json").write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str),encoding="utf8")
        report=summary(rows)
        (path/"summary.json").write_text(json.dumps({"mode":mode,"planned":order,"completed":i,**report},ensure_ascii=False,indent=2),encoding="utf8")
        print(f"[{i}/{len(order)}]",case,"通过" if r["passed"] else "失败",r["http"],r["code"],
              r["seconds"],"秒 工具",r["calls"],"修订",r["retry"],str(r["issues"])[:240],flush=True)
        if args.llm and (r["http"] is None or r["http"] in (401,403,404,429,503)):
            print("服务异常，停止后续请求。")
            break
    print(json.dumps(report,ensure_ascii=False,indent=2))
    passed = (len(rows)==len(order) and all(r["passed"] for r in rows) and
              len(report["AP03结论类别"])<=1 and report["版本组数"]<=1)
    if report["版本组数"]>1:
        print("数据或配置版本变化，请固定版本再复测。")
    if len(report["AP03结论类别"])>1:
        print("同一 AP-03 请求的结论类别发生变化，请检查明细。")
    print("[通过]" if passed else "[待检查]", "真实接口批量验收" if args.llm else "离线固定决策回放")
    return int(not passed)


if __name__=="__main__":
    sys.exit(main())
