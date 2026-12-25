"""AI-NetTune V2 动态编排器，负责工具调用、证据记录、多假设核查和最终回答校验。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from .answer_validator import AnswerValidator
from .metric_validator import validate_final
from .window_validator import validate_window, remove_unasked_range
from .evidence import EvidenceManager
from .executor import ToolExecutor
from .registry import ToolRegistry
from .retry import correction_request, ensure_preserved
from .hypothesis import (
    HypothesisStore,
    reset_current_store,
    set_current_store,
)

Planner = Callable[[dict[str, Any]], dict[str, Any]]


class DynamicOrchestrator:
    """每次 run 独立管理证据，避免不同请求之间混用证据编号。"""

    def __init__(
        self,
        registry: ToolRegistry,
        planner: Planner,
        *,
        allowed_tools: list[str] | None = None,
        max_steps: int = 6,
        retry_once: bool = False,
    ):
        if max_steps < 1:
            raise ValueError("max_steps 必须至少为 1")

        self.registry = registry
        self.executor = ToolExecutor(registry)
        self.planner = planner
        if not isinstance(retry_once, bool):
            raise TypeError('retry_once 必须是布尔值')
        self.retry_once = retry_once
        self.max_steps = max_steps

        registered = {spec.name for spec in registry.list_tools()}
        # 未显式指定工具的兼容入口也只开放只读工具。
        self.allowed_tools = (
            set(allowed_tools)
            if allowed_tools is not None
            else {name for name in registered if name not in {"chat", "tool_chat"}
                  and registry.get_spec(name).access == "read"}
        )
        unknown = self.allowed_tools - registered
        if unknown:
            raise ValueError(f"允许列表中存在未注册工具 {sorted(unknown)}")

    def run(
        self,
        user_request: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("user_request 不能为空")

        history: list[dict[str, Any]] = []
        evidence_manager = EvidenceManager()
        # 一次分析运行内的多假设容器：跨步骤保留假设集合、修订关系与检验事件；
        # 通过 ContextVar 供 run_registered_test 使用，避免工具函数变成有状态全局变量。
        hypothesis_store = HypothesisStore()
        correction = None
        first_failure = None
        available_tools = []
        for spec in self.registry.list_tools():
            if spec.name not in self.allowed_tools:
                continue
            available_tools.append({
                "name": spec.name,
                "description": spec.description,
                "access": spec.access,
                # P0（唐苗补）：给规划器完整 JSON Schema（类型/枚举/格式/必填/默认值）
                "schema": spec.to_json_schema(),
                "parameters": [
                    {
                        "name": p.name,
                        "annotation": p.annotation,
                        "required": p.required,
                        "default": p.default,
                    }
                    for p in spec.parameters
                ],
            })

        def build_response(
            status: str,
            answer: str | None = None,
            error: str | None = None,
            answer_validation: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            """所有退出路径保留相同字段，未执行校验时返回 None。"""
            return {
                "status": status,
                "answer": answer,
                "steps": history,
                "tool_calls": sum(item["type"] == "tool_result" for item in history),
                "evidence": evidence_manager.list_evidence(),
                "evidence_summary": evidence_manager.summary(),
                # 多假设核查：让规划器每步都能看到当前假设集合及程序算出的状态
                "hypotheses": hypothesis_store.snapshots(),
                "hypothesis_summary": hypothesis_store.summary(),
                "answer_validation": answer_validation,
                "retry_count": int(correction is not None),
                "initial_violations": (first_failure or {}).get("violations", []),
                "error": error,
            }

        for step in range(1, self.max_steps + 1):
            payload = {
                "user_request": user_request,
                "context": deepcopy(context or {}),
                "history": deepcopy(history),
                "evidence": evidence_manager.list_evidence(),
                "evidence_summary": evidence_manager.summary(),
                "hypotheses": hypothesis_store.snapshots(),
                "hypothesis_summary": hypothesis_store.summary(),
                "available_tools": available_tools,
                "step": step,
                "max_steps": self.max_steps,
            }
            if correction is not None:
                payload["context"]["answer_correction"] = deepcopy(correction)
                payload["available_tools"] = []
                payload["user_request"] = user_request + "\n请按 context.answer_correction 修订原答案，只返回 final。"
            try:
                decision = self.planner(payload)
            except Exception as exc:
                if correction is not None:
                    return build_response("validation_failed", error=f"修订失败 {type(exc).__name__}",
                                          answer_validation=first_failure)
                return build_response("error", error=f"规划器异常 {type(exc).__name__}: {exc}")

            if correction is not None and (
                not isinstance(decision, dict) or decision.get("type") != "final"
                or not isinstance(decision.get("answer"), str) or not decision["answer"].strip()
            ):
                return build_response("validation_failed", error="修订阶段仅接受非空最终回答",
                                      answer_validation=first_failure)
            if not isinstance(decision, dict):
                return build_response("error", error="规划器必须返回字典")

            decision_type = decision.get("type")
            if decision_type == "final":
                answer = decision.get("answer")
                if not isinstance(answer, str) or not answer.strip():
                    return build_response("error", error="最终回答必须是非空字符串")

                # 只使用本次执行实际产生的证据，忽略模型自报的校验结果。
                answer = answer.strip()
                try:
                    evidence = evidence_manager.list_evidence()
                    check = validate_final(answer, evidence, AnswerValidator())
                    check = validate_window(check, answer, evidence, user_request, context)
                except Exception as exc:
                    return build_response("error", error=f"答案校验异常 {type(exc).__name__}: {exc}")

                if not isinstance(check, dict) or not isinstance(check.get("ok"), bool):
                    return build_response("error", error="答案校验器返回格式异常")
                # 末步也可删除孤立的错误元数据句。只做一次完整复核，不消耗额外工具或模型调用。
                if self.retry_once and correction is None and not check["ok"]:
                    from .hypothesis_refs import review_line
                    repaired = review_line(answer, evidence, check)
                    if repaired:
                        revised = validate_final(repaired, evidence, AnswerValidator())
                        revised = validate_window(revised, repaired, evidence, user_request, context)
                        if (revised.get("ok") and revised.get("window", {}).get("status") == "passed"
                                and set(revised["valid_evidence"]) == set(check["valid_evidence"])):
                            first_failure = check
                            correction = {"kind": "hypothesis_citation"}
                            revised["revision_kind"] = "hypothesis_citation"
                            return build_response("success", answer=repaired, answer_validation=revised)
                    cleaned = remove_unasked_range(answer, user_request, check)
                    if cleaned:
                        checked = validate_final(cleaned, evidence, AnswerValidator())
                        checked = validate_window(checked, cleaned, evidence, user_request, context)
                        if (checked.get("ok") and checked.get("window", {}).get("status") == "passed"
                                and set(checked["valid_evidence"]) == set(check["valid_evidence"])
                                and checked.get("metrics") == check.get("metrics")):
                            first_failure = check
                            correction = {"kind": "range_cleanup"}
                            checked["revision_kind"] = "range_cleanup"
                            return build_response("success", answer=cleaned, answer_validation=checked)
                if correction is not None:
                    check = ensure_preserved(check, correction, answer)
                if not check["ok"]:
                    if self.retry_once and correction is None and step < self.max_steps:
                        correction = correction_request(answer, evidence, user_request, context, check)
                        if correction is not None:
                            first_failure = check
                            continue
                    # 校验失败时保留原因和证据，避免前端直接显示未经验证的回答。
                    return build_response(
                        "validation_failed",
                        error="答案未通过证据校验，请查看 answer_validation.violations",
                        answer_validation=check,
                    )
                return build_response("success", answer=answer, answer_validation=check)

            if decision_type != "tool_call":
                return build_response("error", error="决策类型必须是 tool_call 或 final")

            tool_name = decision.get("tool")
            arguments = decision.get("arguments", {})
            if not isinstance(tool_name, str) or tool_name not in self.allowed_tools:
                history.append({
                    "type": "tool_rejected",
                    "tool": tool_name,
                    "error": "工具未注册或未获允许",
                })
                return build_response("error", error=f"不允许调用工具 {tool_name}")
            if not isinstance(arguments, dict):
                return build_response("error", error="工具参数 arguments 必须是字典")

            # 唐苗补：scenario / win_start / win_end 若模型未填，而后端上下文已给出，
            # 用上下文补齐（模型显式传入的值优先，不覆盖），避免不同工具各用默认窗口。
            if isinstance(context, dict):
                arguments = dict(arguments)
                spec = self.registry.get_spec(tool_name)
                accepted = {p.name for p in spec.parameters}
                ctx_defaults = {
                    "scenario": context.get("scenario"),
                    "win_start": context.get("win_start") or context.get("window_start"),
                    "win_end": context.get("win_end") or context.get("window_end"),
                }
                for key, default_value in ctx_defaults.items():
                    if key in accepted and not arguments.get(key) and default_value:
                        arguments[key] = default_value

            token = set_current_store(hypothesis_store)
            try:
                tool_result = self.executor.execute(tool_name, arguments)
            finally:
                reset_current_store(token)

            result = tool_result.to_dict()

            # 假设核查工具：证据编号与 step 一一对应（E{step:03d}），先回填到假设记录，
            # 再登记证据，保证 planner / 证据链 / 前端看到同一份 evidence_id 绑定。
            if (
                tool_name == "run_registered_test"
                and tool_result.status == "success"
                and isinstance(tool_result.data, dict)
            ):
                hypothesis = tool_result.data.get("hypothesis")
                if (
                    isinstance(hypothesis, dict)
                    and hypothesis.get("hypothesis_id")
                ):
                    hid = hypothesis["hypothesis_id"]
                    hypothesis_store.attach_evidence(hid, f"E{step:03d}")
                    try:
                        refreshed = hypothesis_store.get(hid).to_dict()
                    except KeyError:
                        refreshed = None
                    if refreshed is not None:
                        # result.data / result["data"] / envelope["data"] 是同一引用
                        tool_result.data["hypothesis"] = refreshed

            record = evidence_manager.add_tool_result(
                step=step,
                tool_name=tool_name,
                arguments=arguments,
                result=result,
            )
            history.append({
                "type": "tool_result",
                "tool": tool_name,
                "arguments": deepcopy(arguments),
                "result": result,
                "evidence_id": record["evidence_id"],
            })

        return build_response(
            "max_steps_reached",
            error=f"已达到最大编排步数 {self.max_steps}，仍未生成最终回答",
        )