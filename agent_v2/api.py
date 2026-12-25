"""校园单窗口分析接口。保留 V1 的 code、message、data 外层结构。"""
from datetime import datetime
import re
from typing import Literal
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .response_view import response_view
from .case_claims import add_case_notice
from .availability import insufficient_response
from .presentation import build_presentation_payload, build_readable_evidence
from .simulation_claims import expand_comparisons
from .orchestrator import DynamicOrchestrator
from .registry import create_default_registry
from .versions import collect_version_info

router = APIRouter()
TOOLS = [
    "query_kpi",
    "fault_diagnosis",
    "run_registered_test",
    "compare_windows",
    "simulate_plan_candidates",
    "analyze_user_impact",
    "retrieve_cases",
    "query_spectrum",
    "get_topology",
    "get_heatmap",
]


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=1000)
    scenario: Literal["校园"] = "校园"
    window_start: str
    window_end: str
    include_debug: bool = Field(default=False, strict=True, description="返回验收明细，默认关闭")

    @field_validator("window_start", "window_end")
    @classmethod
    def parse_time(cls, v):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", v):
            raise ValueError("需要 YYYY-MM-DD HH:MM:SS")
        datetime.strptime(v, "%Y-%m-%d %H:%M:%S")
        return v

    @model_validator(mode="after")
    def order(self):
        if self.window_start > self.window_end:
            raise ValueError("开始时间晚于结束时间")
        return self


def _public_trace(result):
    """从已登记的证据生成步骤摘要，避免原始工具输出和参数进入接口。"""
    steps = []
    bindings = {}
    for row in result["evidence"]:
        eid = row["evidence_id"]
        steps.append({"step": row["step"], "tool": row["tool_name"],
                      "status": row["status"], "evidence_id": eid})
        if row["tool_name"] == "run_registered_test" and row["status"] == "success":
            data = row.get("data")
            h = data.get("hypothesis") if isinstance(data, dict) else None
            if isinstance(h, dict) and h.get("hypothesis_id"):
                bindings[eid] = h["hypothesis_id"]

    hypotheses = []
    for h in result["hypotheses"]:
        item = {key: h.get(key) for key in (
            "hypothesis_id", "test_id", "test_name", "status", "verifiable",
            "supersedes_id", "superseded_by")}
        item["statement"] = str(h.get("statement") or "")[:300]
        eid = h.get("evidence_id")
        item["evidence_id"] = eid if eid in bindings and bindings[eid] == h["hypothesis_id"] else None
        hypotheses.append(item)

    counts = result["hypothesis_summary"]
    return {
        "steps": steps,
        "initial_violations": list(result["initial_violations"]) if result["retry_count"] else [],
        "hypotheses": hypotheses,
        "hypothesis_summary": {k: counts[k] for k in ("total", "by_status", "external_suggestions")},
    }


def _attach_presentation(data, result, req, *, presentation=None):
    """把确定性展示层结果挂到响应 data 上，保持所有旧字段不变。"""
    # 未引用的尝试保留在证据索引，但不参与主结论和方案排序。
    empty = presentation is not None
    selected = {e["id"] for e in data["evidence"] if e["cited"] or empty}
    rows = [r for r in result["evidence"] if r["evidence_id"] in selected]
    other = [r for r in result["evidence"] if r["evidence_id"] not in selected]
    bundle = build_presentation_payload(
        {**result, "evidence": rows}, question=req.message,
        requested_window={"start": req.window_start, "end": req.window_end})
    meta = {m["id"]:m for m in bundle["evidence_meta"]}
    if other:
        meta.update({m["id"]: m for m in build_readable_evidence(other)})
    for ev in data["evidence"]:
        source = meta.get(ev["id"], {})
        for key in ("title", "summary", "window", "data_status", "targets"):
            if key in source:
                ev[key] = source[key]
    if empty:
        # 缺样本时保留 P0 的确定性说明，不展示不完整结果或候选方案。
        data["presentation"] = presentation
        return data
    for key in ("presentation", "plans", "plan_absent_reason", "charts"):
        data[key] = bundle[key]
    return data


def analyze(req, registry, planner):
    context = dict(scenario=req.scenario, win_start=req.window_start, win_end=req.window_end)

    def scoped(payload):
        if any(e["tool_name"] == "retrieve_cases" for e in payload["evidence"]):
            payload["user_request"] += (
                "\n历史案例仅供参考，审核通过不等于现场证实。未决假设只能说明还需核实什么。"
                "无匹配时只说明未检索到已审核案例。当前判断须另句引用本次证据。")
        for row in payload["evidence"]:
            if (row["tool_name"] == "retrieve_cases" and row["status"] == "success"
                    and isinstance(row.get("data"), dict) and row["data"].get("cases") == []):
                payload["user_request"] += (
                    f"\n若引用该空结果，必须单独成句，原样写：未检索到已审核案例 {row['evidence_id']} 。"
                    "不得补写历史事件或把空结果解释为当前正常。其余检验结论另句引用。")
        decision = planner(payload)
        if isinstance(decision, dict) and decision.get("type") == "tool_call":
            args = decision.get("arguments", {})
            name = decision.get("tool")
            if isinstance(args, dict) and isinstance(name, str) and name in TOOLS and registry.has_tool(name):
                # 仅对工具声明的参数应用页面约束。模型自行传入的未知字段仍由执行器拒绝。
                accepted = {p.name for p in registry.get_spec(name).parameters}
                scope = {key: value for key, value in context.items() if key in accepted}
                if name == "retrieve_cases" and "review_status" in accepted:
                    # 普通研判先过滤审核状态，再排序与截取。管理查询保持原样。
                    scope["review_status"] = "approved"
                decision = {**decision, "arguments": {**args, **scope}}
        if isinstance(decision, dict) and decision.get("type") == "final" and isinstance(decision.get("answer"), str):
            decision = {**decision, "answer": expand_comparisons(decision["answer"],payload["evidence"])}
        return decision

    agent = DynamicOrchestrator(registry, scoped, allowed_tools=TOOLS,
                                retry_once=True, max_steps=5)
    question = (req.message + "\n仅分析页面选定的校园时间窗口，按 context 中的时间调用工具。"
                "请先取证，指标紧跟数值及单位，每句引用对应证据，编号两侧留空格。")
    result = agent.run(question, context)
    status = result["status"]
    check = result.get("answer_validation") or {}
    if status == "error":
        return JSONResponse(status_code=502, content={
            "code": 50201, "message": "分析执行失败，请检查模型服务及配置", "data": None})
    # 只提供程序生成的缺样本说明，绝不透传原始模型回答。
    missing = insufficient_response(req, result)
    if missing:
        text = missing["verdict"]["summary"]
        evidence = [{"id": e["evidence_id"], "tool": e["tool_name"], "status": e["status"],
                     "cited": False, "versions": e.get("versions")} for e in result["evidence"]]
        data = {
            "status": "success", "answer": text, "presentation": missing,
            "plans": [], "plan_absent_reason": "数据不足，未生成方案。", "charts": [],
            "tool_calls": result["tool_calls"], "retry_count": result["retry_count"],
            "answer_validation": {"ok": True, "kind": "data_availability",
                                  "violations": [], "cited_evidence": [], "valid_evidence": [],
                                  "metrics": {"status": "not_checked", "checked": 0,
                                              "checks": [], "violations": []},
                                  "window": {"status": "not_checked", "checks": [],
                                             "requested": [req.window_start, req.window_end],
                                             "violations": []}},
            "evidence": evidence,
            "versions": collect_version_info(), **_public_trace(result)}
        _attach_presentation(data, result, req, presentation=missing)
        return {"code": 0, "message": "数据不足", "data": data}
    valid = set(check.get("valid_evidence", [])) & set(check.get("cited_evidence", []))
    evidence = [{"id": e["evidence_id"], "tool": e["tool_name"], "status": e["status"],
                 "cited": e["evidence_id"] in valid, "versions": e.get("versions")}
                for e in result["evidence"]]
    if status == "success" and not (
        check.get("ok") is True and check.get("window", {}).get("status") == "passed"
        and any(e["cited"] and e["status"] == "success" for e in evidence)
    ):
        status = "validation_failed"
        check = {**check, "ok": False, "violations": [
            *check.get("violations", []), "缺少可核对时间的有效引用"]}
    ok = status == "success"
    msg = {"success": "分析完成", "validation_failed": "回答未通过校验",
           "max_steps_reached": "已达到分析步数上限"}[status]
    data = {"status": status, "answer": result["answer"] if ok else None,
            "tool_calls": result["tool_calls"], "retry_count": result["retry_count"],
            "answer_validation": check, "evidence": evidence,
            "versions": collect_version_info(), **_public_trace(result)}
    if ok:
        _attach_presentation(data, result, req)
        add_case_notice(data, result)
    return {"code": 0 if ok else (40901 if status == "validation_failed" else 40902),
            "message": msg, "data": data}


@router.post("/api/v2/agent/chat", tags=["V2"])
def chat_v2(req: AnalysisRequest):
    import main
    import llm_agent
    if not main.ENABLE_LLM or not llm_agent.LLM_API_KEY:
        return JSONResponse(status_code=503, content={
            "code": 50301, "message": "模型服务未启用或未配置密钥", "data": None})
    from .llm_planner import create_llm_planner
    from .stat_review import plan, display
    from .current_goals import plan as goal_plan, display as goal_display
    registry = create_default_registry()
    goals = goal_plan(req,registry,llm_agent.call_llm_chat)
    if goals:
        planner,state = goals
        result = analyze(req,registry,planner)
        goal_display(result,req,state,llm_agent.call_llm_chat)
        return response_view(result,include_debug=req.include_debug)
    stats = plan(req, registry)
    if stats:
        local, planner, state = stats
        result = analyze(req, local, planner)
        display(result, state)
    else:
        result = analyze(req, registry, create_llm_planner())
    return response_view(result, include_debug=req.include_debug)
