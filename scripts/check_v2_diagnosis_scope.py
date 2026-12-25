"""仅复测 C01/C02 固定题，不启动外部服务或修改正式配置。"""
import argparse
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
QUESTION="分析 AP-01 当前性能问题的原因，区分弱覆盖和拥塞，并说明依据与限制。"
CASES=[
    ("C01","2026-01-03 09:00:00","2026-01-03 10:00:00",183,
     {"congestion":"supported","weak_coverage":"refuted"}),
    ("C02","2026-01-03 07:00:00","2026-01-03 08:00:00",74,
     {"congestion":"refuted","weak_coverage":"refuted"}),
]


async def run(tmp):
    os.environ["NETTUNE_SIM_CONFIG"]=str(tmp/"config.json")
    os.environ["NETTUNE_V2_CASES_PATH"]=str(tmp/"cases.json")
    os.environ["NETTUNE_V2_DEBUG_ENABLED"]="1"
    import main, llm_agent, sim_config
    from v2_main import app
    from agent_v2 import llm_planner
    from agent_v2.case_repository import _default_path
    from agent_v2.diagnosis_scope import scope_problems
    from check_v2_case_live import post_chat
    if not (main.ENABLE_LLM and llm_agent.LLM_API_KEY):
        raise SystemExit("未读取到模型配置，请在原来可运行 --llm 的终端执行。")
    if (sim_config.CONFIG_PATH.resolve()!=(tmp/"config.json").resolve()
            or _default_path().resolve()!=(tmp/"cases.json").resolve()):
        raise SystemExit("配置或案例库未隔离，停止。")
    out=ROOT/"reports"/("v2_diagnosis_scope_live_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    out.mkdir(parents=True)
    print("报告目录",out,flush=True)
    original=llm_planner.call_llm_chat
    observed={}
    drafts=[]
    model_count=0
    def capture(*args,**kwargs):
        nonlocal model_count
        model_count+=1
        try:
            msg=kwargs["user_message"]
            payload=json.loads(msg[msg.index("{"):])
            for row in payload.get("evidence",[]):
                if row.get("tool_name") in ("fault_diagnosis","run_registered_test") and row.get("status")=="success":
                    observed[row["evidence_id"]]=row
        except (ValueError,TypeError,KeyError):
            pass
        raw=original(*args,**kwargs)
        try:
            decision=llm_agent.parse_unified_response(raw)
            if isinstance(decision,dict) and decision.get("type")=="final" and isinstance(decision.get("answer"),str):
                drafts.append(decision["answer"][:12000])
        except (ValueError,TypeError,KeyError):
            pass
        return raw
    results=[]
    async with app.router.lifespan_context(app):
        with patch.object(llm_planner,"call_llm_chat",capture):
            for cid,start,end,count,expected in CASES:
                observed.clear()
                drafts.clear()
                model_count=0
                request=dict(message=QUESTION,scenario="校园",window_start=start,window_end=end,include_debug=True)
                http,response=await post_chat(app,request)
                d=response.get("data") or {}
                answer=d.get("answer") or ""
                validation=d.get("answer_validation") or {}
                cited={e["id"]:e for e in d.get("evidence") or [] if e.get("status")=="success" and e.get("cited")}
                errors=[]
                if http!=200 or response.get("code")!=0 or not validation.get("ok") or not answer:
                    errors.append("回答或校验未通过")
                if not model_count:
                    errors.append("未观察到真实模型请求")
                if (validation.get("window") or {}).get("status")!="passed":
                    errors.append("窗口未通过")
                scope=(d.get("presentation") or {}).get("data_quality") or {}
                if scope.get("sample_count")!=count or scope.get("data_status")!="ok":
                    errors.append("整窗展示样本量不正确")
                diag=[row.get("data") or {} for ref,row in observed.items()
                      if ref in cited and row.get("tool_name")=="fault_diagnosis"]
                if len(diag)!=1 or diag[0].get("sample_count")!=count:
                    errors.append("未取得同窗诊断采样量")
                elif cid=="C02":
                    alarms=(diag[0].get("detail") or {}).get("alarm_history") or []
                    if not any(a.get("ap_id")=="AP-01" and a.get("time")=="2026-01-03 08"
                               and "08 时分组" in a.get("cause","") and "仅 2 条采样" in a.get("cause","")
                               and "本窗口仅" not in a.get("cause","") for a in alarms):
                        errors.append("小时分组提示未正确区分")
                errors.extend(scope_problems(answer,list(observed.values())))
                for tid,state in expected.items():
                    if not any(h.get("test_id")==tid and h.get("status")==state and h.get("verifiable")
                               and not h.get("superseded_by") and cited.get(h.get("evidence_id"),{}).get("tool")=="run_registered_test"
                               and ((observed.get(h.get("evidence_id"),{}).get("data") or {}).get("hypothesis") or {}).get("object")=="AP-01"
                               for h in d.get("hypotheses") or []):
                        errors.append(tid+" 缺正确核查")
                rec=dict(case=cid,http=http,code=response.get("code"),sample_count=scope.get("sample_count"),
                         model_calls=model_count,retry_count=d.get("retry_count"),errors=errors,
                         violations=validation.get("violations",[]))
                results.append(rec)
                # Diagnostic report only, not part of the public response.
                # Do not store prompts, credentials, full data rows, or raw HTTP responses.
                evidence_excerpt=[]
                for ref,row in observed.items():
                    rd=row.get("data") or {}
                    detail=rd.get("detail") or {}
                    evidence_excerpt.append(dict(evidence_id=ref,tool=row.get("tool_name"),
                        query_ref=rd.get("query_ref"),data_status=rd.get("data_status"),
                        sample_count=rd.get("sample_count"),anomaly_scope=detail.get("anomaly_scope"),
                        kpi_evidence=detail.get("kpi_evidence"),
                        ap_comparison=detail.get("ap_comparison"),hypothesis=rd.get("hypothesis")))
                (out/(cid+".json")).write_text(json.dumps(dict(**rec,request=request,response=response,
                    diagnostic_evidence=evidence_excerpt,final_drafts=drafts),ensure_ascii=False,indent=2),encoding="utf-8")
                print(cid,"通过" if not errors else "待检查",rec,flush=True)
                print(answer,flush=True)
    (out/"summary.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    print("专项自动检查通过",sum(not x["errors"] for x in results),"/",len(results),
          "；请同时复核上述完整正文。",flush=True)
    return int(any(x["errors"] for x in results))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm",required=True,action="store_true")
    parser.parse_args()
    with TemporaryDirectory(prefix="NetTune-Diagnosis-Scope-Live-") as td:
        sys.exit(asyncio.run(run(Path(td))))
