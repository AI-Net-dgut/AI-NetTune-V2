"""仅复测固定对照 C01/C03/C04；不修改项目工参或案例库，不需要启动 HTTP 服务。"""
import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("C01", "AP-01", "2026-01-03 09:00:00", "2026-01-03 10:00:00",
     "分析 AP-01 当前性能问题的原因，区分弱覆盖和拥塞，并说明依据与限制。"),
    ("C03", "AP-02", "2026-01-01 10:30:00", "2026-01-01 11:30:00",
     "AP-02 的网络性能下降是弱覆盖还是容量拥塞？结合数据核查，并说明依据。"),
    ("C04", "AP-03", "2026-01-02 13:16:12", "2026-01-02 14:16:12",
     "分析 AP-03 当前性能问题的原因，给出处理方案并比较仿真预计效果"),
]


async def run(tmp):
    sys.path.insert(0, str(ROOT))
    os.environ["NETTUNE_SIM_CONFIG"] = str(tmp/"config.json")
    os.environ["NETTUNE_V2_CASES_PATH"] = str(tmp/"cases.json")
    # 本机进程内专项诊断，不更改正式服务的配置。
    os.environ["NETTUNE_V2_DEBUG_ENABLED"] = "1"
    import main
    import llm_agent
    import sim_config
    from v2_main import app
    from agent_v2 import llm_planner
    from agent_v2.case_repository import _default_path
    from check_v2_case_live import post_chat
    if not (main.ENABLE_LLM and llm_agent.LLM_API_KEY):
        raise SystemExit("模型未启用或未读取到密钥，请使用原来可跑 --llm 的终端。")
    if (sim_config.CONFIG_PATH.resolve() != (tmp/"config.json").resolve()
            or _default_path().resolve() != (tmp/"cases.json").resolve()):
        raise SystemExit("隔离配置未生效，停止验收。")
    out = ROOT/"reports"/("v2_final_closure_live_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    out.mkdir(parents=True)
    print("报告目录", out, flush=True)
    original = llm_planner.call_llm_chat
    trace = []
    observed_tests = {}
    def observed(*args, **kwargs):
        try:
            msg = kwargs["user_message"]
            payload = json.loads(msg[msg.index("{"):])
            for row in payload.get("evidence", []):
                if row.get("tool_name")=="run_registered_test" and row.get("status")=="success":
                    h = (row.get("data") or {}).get("hypothesis") or {}
                    observed_tests[row["evidence_id"]] = dict(
                        object=h.get("object"), params=h.get("params"), test_id=h.get("test_id"),
                        status=h.get("status"), hypothesis_id=h.get("hypothesis_id"))
        except (ValueError, KeyError, TypeError):
            pass
        raw = original(*args, **kwargs)
        try:
            parsed = llm_planner.parse_unified_response(raw)
            if isinstance(parsed, dict):
                # 仅留模型决策与最终稿，不保存 API key、请求头或完整系统提示词。
                trace.append({k: parsed[k] for k in ("type","tool","arguments","answer") if k in parsed})
        except (ValueError, TypeError, KeyError):
            pass
        return raw
    results = []
    async with app.router.lifespan_context(app):
        with patch.object(llm_planner, "call_llm_chat", observed):
            for cid, ap, start, end, q in CASES:
                trace.clear()
                observed_tests.clear()
                request = dict(message=q,scenario="校园",window_start=start,window_end=end,include_debug=True)
                t = time.monotonic()
                http, result = await post_chat(app, request)
                data = result.get("data") or {}
                validation = data.get("answer_validation") or {}
                evidence = data.get("evidence") or []
                used = {e["id"]:e for e in evidence if e.get("status")=="success" and e.get("cited")}
                errors = []
                if http!=200 or result.get("code")!=0 or data.get("status")!="success" or not validation.get("ok") or not data.get("answer"):
                    errors.append("回答未通过")
                if (validation.get("window") or {}).get("status")!="passed":
                    errors.append("窗口未通过")
                if cid in ("C01", "C03"):
                    expected = ({"congestion":"supported","weak_coverage":"refuted"} if cid=="C01" else
                                {"congestion":"refuted","weak_coverage":"supported"})
                    for test_id, state in expected.items():
                        if not any(h.get("test_id")==test_id and h.get("status")==state and h.get("verifiable")
                                   and not h.get("superseded_by")
                                   and observed_tests.get(h.get("evidence_id"),{}).get("object")==ap
                                   and used.get(h.get("evidence_id"),{}).get("tool")=="run_registered_test"
                                   for h in data.get("hypotheses") or []):
                            errors.append(test_id+" 缺相应同对象检验状态与引用")
                else:
                    sim = {k for k,e in used.items() if e.get("tool")=="simulate_plan_candidates"}
                    plans = [p for p in data.get("plans") or [] if p.get("target_ap")==ap
                             and p.get("source")=="simulate_plan_candidates"
                             and sim.intersection(p.get("evidence_ids") or [])]
                    if len(plans)<2:
                        errors.append("缺两套已引用仿真方案")
                    for p in plans:
                        for param in p.get("parameters") or []:
                            if param.get("name")=="发射功率":
                                try:
                                    a,b=float(param["current"]),float(param["suggested"])
                                    name=p["name"]
                                    up=("提高发射功率" in name or "提升发射功率" in name)
                                    down=("降低发射功率" in name or "下调发射功率" in name)
                                    if (b>a and (not up or down)) or (b<a and (not down or up)):
                                        errors.append("名称与功率调整方向不一致："+name)
                                except (ValueError,KeyError,TypeError):
                                    errors.append("功率参数不可核对")
                    checks = (validation.get("metrics") or {}).get("checks") or []
                    if not any(c.get("ok") and sim.intersection(c.get("references") or []) for c in checks):
                        errors.append("无已核对仿真指标")
                elapsed=round(time.monotonic()-t,3)
                rec=dict(case=cid,http=http,code=result.get("code"),seconds=elapsed,
                         errors=errors,violations=validation.get("violations",[]))
                results.append(rec)
                (out/(cid+".json")).write_text(json.dumps(dict(**rec,request=request,response=result,
                    model_decisions=list(trace),registered_tests=observed_tests),ensure_ascii=False,indent=2,default=str),encoding="utf-8")
                print(cid,"通过" if not errors else "待检查","业务码",rec["code"],"修订",data.get("retry_count"),
                      "核对项",(validation.get("metrics") or {}).get("checked"),"秒",elapsed,
                      "问题",errors,"校验",rec["violations"],flush=True)
    (out/"summary.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    print("通过",sum(not r["errors"] for r in results),"/",len(results),flush=True)
    return int(any(r["errors"] for r in results))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm",action="store_true",required=True)
    parser.parse_args()
    with TemporaryDirectory(prefix="NetTune-Final-Closure-Live-") as tmp:
        sys.exit(asyncio.run(run(Path(tmp))))
