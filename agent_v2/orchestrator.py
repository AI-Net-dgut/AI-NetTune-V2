"""AI-NetTune V2 动态编排器，负责工具调用、证据记录和最终回答校验。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable

from .answer_validator import AnswerValidator
from .metric_validator import validate_final
from .window_validator import validate_window
from .evidence import EvidenceManager
from .executor import ToolExecutor
from .registry import ToolRegistry
from .retry import correction_request, ensure_preserved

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
        # 默认排除聊天工具，防止模型反复调用自身。
        self.allowed_tools = (
            set(allowed_tools)
            if allowed_tools is not None
            else registered - {"chat", "tool_chat"}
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
        correction = None
        first_failure = None
        available_tools = [
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": [
                    {
                        "name": p.name,
                        "annotation": p.annotation,
                        "required": p.required,
                        "default": p.default,
                    }
                    for p in spec.parameters
                ],
            }
            for spec in self.registry.list_tools()
            if spec.name in self.allowed_tools
        ]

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
                if correction is not None:
                    check = ensure_preserved(check, correction)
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

            result = self.executor.execute(tool_name, arguments).to_dict()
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
