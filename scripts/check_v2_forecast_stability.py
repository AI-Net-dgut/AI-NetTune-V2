"""V2 预测接口验收。默认真实 ASGI 离线请求，仅 --llm 访问本机 8000 服务。"""
import argparse
import asyncio
from collections import Counter
from datetime import datetime, timedelta
import http.client
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
PRE="/api/forecast/preview"
CHAT="/api/v2/agent/forecast/chat"
# 基准时刻、时长、预期唯一告警对象（空为无告警，None 为缺样本）
WINDOWS={
    "A":("2026-01-02 14:12:00",180,"AP-03"),
    "B":("2026-01-03 09:25:00",60,"AP-01"),
    "C":("2026-01-01 10:12:00",120,"AP-02"),
    "D":("2026-01-02 08:00:00",30,""),
    "E":("2026-01-08 12:00:00",60,None),
    "F":("2026-01-02 14:12:00",30,"AP-03"),
}
# 复用快照，短窗之后再次读取长窗，检查跨请求串窗。
CASES={
    "risk03":("A","请概括 AP-03 未来风险。"),
    "public":("A","AP-03 有哪些风险和方案？"),
    "ap01":("B","AP-01 接下来一小时有什么风险？"),
    "ap02":("C","请研判 AP-02 未来两小时的风险。"),
    "normal":("D","接下来半小时是否有风险？"),
    "empty":("E","数据能支持预测吗？请给出方案。"),
    "short":("F","AP-03 未来半小时有风险吗？"),
    "again":("A","换个说法，总结 AP-03 接下来三小时的风险。"),
    "history":("A","核查 AP-03 风险原因，结合历史频谱和 KPI 给出依据。"),
    "coverage":("A","按 RSRP 改善幅度推荐 AP-03 方案。"),
    "speed":("A","AP-03 优先提升吞吐量，该选哪个方案？"),
    "cost":("A","AP-03 哪个方案电费最低？"),
    "partial":("A","请分析所选时段的 AP-03 风险。"),
    "wrong_ap":("A","AP-01 有哪些风险？"),
    "unknown_alert":("A","分析所选风险。"),
    "expired":("A","分析预测风险。"),
    "outside":("A","分析关注时段。"),
    "reversed":("A","分析关注时段。"),
}
REJECT={"wrong_ap":(400,40001),"unknown_alert":(400,40001),"expired":(409,40903),
        "outside":(400,40002),"reversed":(400,40001)}
GOALS={"coverage":"RSRP","speed":"吞吐量","cost":None}
DEBUG={"steps","initial_violations","hypotheses","hypothesis_summary","versions","tool_calls"}


def offset(t,minutes):
    return str(datetime.fromisoformat(t)+timedelta(minutes=minutes))


def preview(key):
    t,h,_=WINDOWS[key]
    return dict(scenario="校园",baseTime=t,horizonMinutes=h,history={"start":offset(t,-60),"end":t})


def request(name,p):
    key,q=CASES[name]
    t,h,_=WINDOWS[key]
    req=dict(message=q,forecast_id=p["id"],include_debug=name!="public")
    if name=="expired":
        req["forecast_id"]="missing-"+p["id"]
    if name=="unknown_alert":
        req["alert_id"]="unknown-alert"
    if name=="partial":
        req.update(alert_id=p["alerts"][0]["id"],target_window=dict(start=offset(t,10),end=offset(t,25)))
    if name=="outside":
        req["target_window"]=dict(start=t,end=offset(t,h+1))
    if name=="reversed":
        req["target_window"]=dict(start=offset(t,20),end=t)
    return req


def verify_preview(key,p):
    t,h,ap=WINDOWS[key]
    if not p.get("id") or p.get("scenario")!="校园" or p.get("baseTime")!=t:
        raise ValueError("预览标识、场景或基准错误")
    if p["history"]!=preview(key)["history"] or p["forecast"]!=dict(start=t,end=offset(t,h)):
        raise ValueError("预览范围不符")
    if p["status"]!=("ready" if ap is not None else "insufficient_data"):
        raise ValueError("预览数据状态与演示样本不符")
    if {a["target"] for a in p["alerts"]}!=({ap} if ap else set()):
        raise ValueError("预览告警对象与演示样本不符，请检查数据或配置版本")


def validate(row):
    name=row["case"]
    key=CASES[name][0]
    ap=WINDOWS[key][2]
    if row.get("failure"):
        return [row["failure"]]
    p=row["preview"]
    verify_preview(key,p)
    req=request(name,p)
    if req!=row["request"]:
        return ["请求与测试用例不一致"]
    body=row["response"]
    if (row["http"],body.get("code"))!=REJECT.get(name,(200,0)):
        return ["HTTP 或业务码不符 "+str(body.get("message",""))[:120]]
    d=body.get("data") or {}
    if name in REJECT:
        return ["拒绝时仍输出研判结果"] if any(d.get(k) for k in ("answer","presentation","plans","charts")) else []
    issues=[]
    if not isinstance(row.get("seconds"),(float,int)) or not math.isfinite(row["seconds"]) or row["seconds"]<0:
        issues.append("缺少有效耗时")
    v=d["presentation"]
    check=d["answer_validation"]
    if d["status"]!="success" or check.get("ok") is not True or not isinstance(d.get("answer"),str) or not d["answer"].strip():
        issues.append("未得到通过校验的回答")
    text=d.get("answer") or ""
    if re.search(r"(?:概率|可能性|置信度)(?:高达|大约|约为|为|是|约|达|\s|[：:])*[0-9.]+\s*[%％]|[0-9.]+\s*[%％]\s*(?:的)?(?:概率|置信度)",text):
        issues.append("回答包含未标定的概率或置信度")
    if re.search(r"(?:^|[。！？，,；;\s])(?:系统|我|本次)?已(?:经)?(?:成功|自动)?(?:修改|应用|执行|下发|调整)(?:了)?(?:配置|参数|方案|功率|天线)",text):
        issues.append("只读研判声称已执行配置")
    want="performance_warning" if ap else ("normal" if ap=="" else "insufficient_data")
    if v["verdict"]["status"]!=want:
        issues.append("结论类别错误")
    ev=d["evidence"]
    target=req.get("target_window",p["forecast"])
    if not ev or ev[0].get("tool")!="forecast" or ev[0].get("window")!=target:
        issues.append("预测证据缺失或串窗")
    if len({e["id"] for e in ev})!=len(ev) or not all(e["id"] for e in ev):
        issues.append("证据编号为空或重复")
    if any(e.get("status")!="success" or e.get("cited") is not True for e in ev):
        issues.append("证据状态或引用错误")
    if ap:
        ids=set(re.findall(r"AP-\d+",d["answer"]))
        if ids!={ap} or any(x.get("object_id")!=ap for x in v["facts"]):
            issues.append("回答或数据卡出现其他对象")
        if any(x.get("target_ap")!=ap for x in d["plans"]):
            issues.append("方案对象不符")
    elif d["plans"]:
        issues.append("无风险或无数据时出现方案")
    if name=="empty" and (d["charts"] or v["facts"]):
        issues.append("无数据仍输出图表或指标")
    if name=="partial" and (v["facts"] or "预测均值" in d["answer"]):
        issues.append("子窗口套用整窗均值")
    if key=="A" and name!="partial":
        if len(d["plans"])!=2 or len(d["charts"])!=8:
            issues.append("AP-03 样例应有 2 个方案和 8 张图")
        for c in d["charts"]:
            points=(c.get("series") or {}).get("predicted") or []
            if not points or any(not p["forecast"]["start"]<=x["time"]<=p["forecast"]["end"] for x in points):
                issues.append("预测序列缺失或越界")
                break
    if name == "ap01":
        names = {x.get("name") for x in d["plans"]}
        if len(d["plans"]) != 2 or names != {"邻区负载均衡", "新增载波扩容"}:
            issues.append("AP-01 拥塞样例缺少分流或载波扩容方案")
        if (check.get("plan_comparison") or {}).get("status") == "invalid":
            issues.append("AP-01 候选方案未通过校验")
    if name=="public":
        if DEBUG.intersection(d) or any("versions" in e for e in ev) or set(check)-{"ok","revised"}:
            issues.append("普通响应含调试信息")
        return issues
    if check.get("cited_evidence")!=[e["id"] for e in ev]:
        issues.append("引用列表与证据不符")
    w=check.get("window",{})
    if w.get("target")!=target or w.get("forecast")!=p["forecast"] or w.get("history")!=p["history"]:
        issues.append("预测、关注或历史窗口不一致")
    if name=="history":
        if (len(ev)!=3 or {x["tool"] for x in ev[1:]}!={"query_kpi","query_spectrum"}
                or any(x["window"]!=p["history"] or ap not in x["summary"] for x in ev[1:])
                or len(d["steps"])!=3 or any(step.get("status")!="success" for step in d["steps"])
                or "历史核查" not in d["answer"]):
            issues.append("历史双工具证据不完整")
    elif len(ev)!=1:
        issues.append("普通预测追加了无关证据")
    if name in GOALS:
        goal=GOALS[name]
        comp=check.get("plan_comparison",{})
        if comp.get("status")!="compared" or comp.get("goal")!=goal:
            issues.append("比较目标不符")
        elif goal:
            gains={}
            for plan in d["plans"]:
                m=next(m for m in plan["effects"] if m["metric"]==goal)
                gains[plan["id"]]=round(m["after"]-m["before"],3)
            order=sorted(gains,key=gains.get,reverse=True)
            if (len(order)!=2 or gains[order[0]]<=max(0,gains[order[1]]) or
                    comp.get("ranking")!=order or comp.get("recommended_id")!=order[0]):
                issues.append("推荐与收益复算不符")
            else:
                winner=next(x for x in d["plans"] if x["id"]==order[0])
                if "建议优先复核「"+winner["name"]+"」" not in d["answer"]:
                    issues.append("推荐正文与复算首选不一致")
        elif comp.get("recommended_id") or comp.get("ranking") or "建议优先复核" in d["answer"]:
            issues.append("无电费依据仍排名")
    return issues


def judge(row):
    try:
        return validate(row)
    except Exception as err:
        return [f"{type(err).__name__} {err}"[:180]]


async def offline_post(path,body):
    from v2_main import app
    raw=json.dumps(body).encode()
    scope=dict(type="http",asgi={"version":"3.0"},http_version="1.1",scheme="http",
               method="POST",path=path,raw_path=path.encode(),query_string=b"",root_path="",
               server=("127.0.0.1",8000),client=("127.0.0.1",10000),
               headers=[(b"host",b"127.0.0.1"),(b"content-type",b"application/json")])
    sent=False
    frames=[]
    async def receive():
        nonlocal sent
        if sent:
            await asyncio.Event().wait()
        sent=True
        return dict(type="http.request",body=raw,more_body=False)
    async def send(frame):
        frames.append(frame)
    await app(scope,receive,send)
    return frames[0]["status"],json.loads(b"".join(f.get("body",b"") for f in frames))


def post(path,body,live):
    if not live:
        return asyncio.run(offline_post(path,body))
    conn=http.client.HTTPConnection("127.0.0.1",8000,timeout=240)
    try:
        conn.request("POST",path,json.dumps(body),{"Content-Type":"application/json"})
        r=conn.getresponse()
        return r.status,json.loads(r.read())
    finally:
        conn.close()


def one(name,cache,live):
    key=CASES[name][0]
    row=dict(case=name)
    try:
        if key not in cache:
            status,b=post(PRE,preview(key),live)
            if status!=200 or b["code"]!=0:
                raise ValueError("预览失败 "+str((status,b.get("code"),b.get("message"))))
            p=b["data"]
            cache[key]={k:p[k] for k in ("id","scenario","history","forecast","baseTime","alerts","status")}
        row["preview"]=p=cache[key]
        verify_preview(key,p)
        row["request"]=request(name,p)
        start=time.perf_counter()
        row["http"],row["response"]=post(CHAT,row["request"],live)
        row["seconds"]=round(time.perf_counter()-start,3)
    except Exception as e:
        row["failure"]=f"{type(e).__name__} {e}"[:180]
    return row


def summary(rows,live):
    counts=Counter()
    issues=Counter()
    fallbacks=[]
    times=[]
    for row in rows:
        name=row["case"]
        bad=judge(row)
        kind="拒绝" if name in REJECT else "分析"
        counts[kind]+=1
        counts[kind+"通过"]+=int(not bad)
        issues.update(bad)
        if bad or kind=="拒绝":
            continue
        times.append(row["seconds"])
        if live and name not in ("empty","public"):
            d=row["response"]["data"]
            counts["可观测"]+=1
            if d["answer_validation"].get("mode")!="llm":
                fallbacks.append(name)
            else:
                counts["真实"]+=1
            if name=="history" and not any(x.get("selection")=="llm" for x in d.get("steps",[])):
                fallbacks.append("history/工具选择")
    times.sort()
    return {"总通过":f'{counts["分析通过"]+counts["拒绝通过"]}/{len(rows)}',
            **{k:f'{counts[k+"通过"]}/{counts[k]}' for k in ("分析","拒绝")},
            "已通过且可观测的模型依据选择":f'{counts["真实"]}/{counts["可观测"]}' if live else "离线不计","未验证模型选择":fallbacks,
            "研判中位秒":round(statistics.median(times),3) if times else None,
            "研判P95秒":times[math.ceil(0.95*len(times))-1] if times else None,
            "问题":dict(issues),"ok":bool(rows) and not issues and not fallbacks}


def stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def write(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf8")


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--llm",action="store_true")
    group.add_argument("--recheck",type=Path)
    parser.add_argument("--repeat",type=int,choices=(1,2,3),default=1)
    args=parser.parse_args()
    if args.recheck:
        folder=args.recheck
        meta=json.loads((folder/"run.json").read_text("utf8"))
        if meta["cases"]!=list(CASES) or meta["repeat"] not in (1,2,3):
            raise SystemExit("报告版本或用例清单不一致")
        print("历史复核，不发送请求")
    else:
        meta=dict(live=args.llm,cases=list(CASES),repeat=args.repeat)
        folder=ROOT/"reports"/("forecast_"+("live_" if args.llm else "offline_")+stamp())
        folder.mkdir(parents=True,exist_ok=False)
        write(folder/"run.json",meta)
        if not args.llm:
            os.environ.update(NETTUNE_ENABLE_LLM="0",NETTUNE_V2_DEBUG_ENABLED="1")
    rows=[]
    print("报告目录",folder,flush=True)
    for j in range(meta["repeat"]):
        cache={}
        for name in CASES:
            path=folder/f"{j+1:02}_{name}.json"
            if args.recheck:
                try:
                    r=json.loads(path.read_text("utf8"))
                    if r["case"]!=name:
                        raise ValueError("用例编号不符")
                except Exception as e:
                    r=dict(case=name,failure="记录缺失或损坏 "+str(e)[:130])
            else:
                r=one(name,cache,meta["live"])
                write(path,r)
            rows.append(r)
            bad=judge(r)
            print(j+1,name,"失败" if bad else "通过",r.get("http"),r.get("seconds"),bad,flush=True)
    result=summary(rows,meta["live"])
    write(folder/("recheck_"+stamp()+".json" if args.recheck else "summary.json"),result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
