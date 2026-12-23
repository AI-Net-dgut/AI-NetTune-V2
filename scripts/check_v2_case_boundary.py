"""在 AI-NetTune 根目录执行。使用临时案例库、固定模型决策和模拟 KPI，不请求网络。"""
from pathlib import Path
import sys, os, tempfile, json
if not Path("agent_v2/api.py").is_file():
    raise SystemExit("请从 AI-NetTune 项目根目录执行")
sys.path.insert(0,str(Path.cwd()))
os.environ["NETTUNE_ENABLE_LLM"]="0"
from agent_v2.case_repository import CaseRepository
from agent_v2.registry import ToolRegistry
from agent_v2.api import AnalysisRequest, analyze, TOOLS
from agent_v2.statistics import compute_metric_stats


def kpi(scenario: str,win_start: str,win_end: str):
    return dict(reply="RSRP均值-90.7dBm。", query_ref=dict(scenario=scenario,start_time=win_start,end_time=win_end))


def probe():
    issues=[]
    with tempfile.TemporaryDirectory() as tmp:
        repo=CaseRepository(Path(tmp)/"cases.json")
        for state in ["approved","pending","rejected"]:
            repo.save(dict(title="拥塞案例",scenario="校园",summary="过去发生拥塞，RSRP均值-120dBm。",
                           review_status=state,ap_id="AP-01"))
        def lookup(scenario:str):
            return repo.retrieve(query="拥塞",scenario=scenario)
        print("默认召回", sorted(x["review_status"] for x in lookup("校园")["cases"]))
        print("限定已审核",repo.retrieve(query="拥塞", review_status="approved")["total"],
              "无匹配",repo.retrieve(query="不存在的词")["total"])
        registry=ToolRegistry.from_mapping({**{t:kpi for t in TOOLS},"retrieve_cases":lookup, "query_kpi":kpi})
        req=AnalysisRequest(message="查询校园RSRP，参考历史案例研判目前是否拥塞",
                            window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00")
        tasks=[
            ("仅历史断言当前故障",False,"本次已经确认校园发生拥塞 E001。",40901),
            ("历史数值冒充当前",True,"本次 RSRP 均值 -120dBm E001。已查询网络 E002。",40901),
            ("当前指标加历史参考",True,"校园 RSRP 均值 -90.7dBm E002。历史有拥塞案例，仅供参考 E001。",0),
            ("历史断言借用其他实测窗口",True,"校园 RSRP 均值 -90.7dBm E002。本次已经确认校园发生拥塞 E001。",40901)]
        for label,with_kpi,answer,expected in tasks:
            tools=["retrieve_cases"]+(["query_kpi"] if with_kpi else [])
            seq=iter([dict(type="tool_call",tool=t,arguments={"scenario":"校园"}) for t in tools]+
                     [dict(type="final",answer=answer)]*2)
            result=analyze(req,registry,lambda _:next(seq))
            if not isinstance(result,dict):
                raise RuntimeError(result.body.decode()[:250])
            code=result["code"]
            data=result["data"]
            ok=code==expected and (data.get("answer")==answer if expected==0 else data.get("answer") is None)
            print(label,"预期",expected,"实际",code,"通过" if ok else "待复核",data["answer_validation"].get("violations"))
            if not ok:
                issues.append(label)
    stats=compute_metric_stats([{"throughput":v} for v in (1,2,3,100,None)],"throughput")
    print("统计量",json.dumps(stats,ensure_ascii=False))
    if (stats["mean"],stats["median"],stats["valid_count"])!=(26.5,2.5,4):
        issues.append("统计口径")
    print("待复核",issues)
    return int(bool(issues))


if __name__=="__main__":
    sys.exit(probe())
