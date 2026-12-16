
"""AI-NetTune V2：动态工具编排器与证据管理集成。"""

from __future__ import annotations

from typing import Any, Callable

from .executor import ToolExecutor
from .registry import ToolRegistry
from .evidence import EvidenceManager
from .hypothesis import (
    HypothesisStore,
    reset_current_store,
    set_current_store,
)


Planner = Callable[[dict[str, Any]], dict[str, Any]]


class DynamicOrchestrator:
    """动态调用工具，并自动记录每次工具执行证据。"""

    def __init__(
        self,
        registry: ToolRegistry,
        planner: Planner,
        *,
        allowed_tools: list[str] | None = None,
        max_steps: int = 6,
    ):
        if max_steps < 1:
            raise ValueError("max_steps 必须大于等于 1")

        self.registry = registry
        self.executor = ToolExecutor(registry)
        self.planner = planner

        registered = {
            spec.name for spec in registry.list_tools()
        }

        # 默认不开放 chat，避免普通对话入口递归调用。
        self.allowed_tools = (
            set(allowed_tools)
            if allowed_tools is not None
            else registered - {"chat", "tool_chat"}
        )

        unknown = self.allowed_tools - registered
        if unknown:
            raise ValueError(
                f"允许列表包含未注册工具：{sorted(unknown)}"
            )

        self.max_steps = max_steps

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
        ) -> dict[str, Any]:
            """统一构造编排结果，确保所有出口都包含证据。"""

            return {
                "status": status,
                "answer": answer,
                "steps": history,
                "tool_calls": sum(
                    item.get("type") == "tool_result"
                    for item in history
                ),
                "evidence": evidence_manager.list_evidence(),
                "evidence_summary": evidence_manager.summary(),
                # 多假设核查：让规划器每步都能看到当前假设集合及程序算出的状态
                "hypotheses": hypothesis_store.snapshots(),
                "hypothesis_summary": hypothesis_store.summary(),
                "error": error,
            }

        for step in range(1, self.max_steps + 1):

            # 每轮都向模型提供历史记录和结构化证据。
            payload = {
                "user_request": user_request,
                "context": context or {},
                "history": list(history),
                "evidence": evidence_manager.list_evidence(),
                "evidence_summary": evidence_manager.summary(),
                "hypotheses": hypothesis_store.snapshots(),
                "hypothesis_summary": hypothesis_store.summary(),
                "available_tools": available_tools,
                "step": step,
                "max_steps": self.max_steps,
            }

            try:
                decision = self.planner(payload)

            except Exception as exc:
                return build_response(
                    "error",
                    error=(
                        f"planner 执行失败："
                        f"{type(exc).__name__}: {exc}"
                    ),
                )

            if not isinstance(decision, dict):
                return build_response(
                    "error",
                    error="planner 返回值必须是字典",
                )

            decision_type = decision.get("type")

            # 模型决定结束。
            if decision_type == "final":

                answer = decision.get("answer")

                if not isinstance(answer, str) or not answer.strip():
                    return build_response(
                        "error",
                        error="final 决策缺少有效 answer",
                    )

                return build_response(
                    "success",
                    answer=answer.strip(),
                )

            # 模型决定调用工具。
            if decision_type != "tool_call":
                return build_response(
                    "error",
                    error="决策类型必须为 tool_call 或 final",
                )

            tool_name = decision.get("tool")
            arguments = decision.get("arguments", {})

            if (
                not isinstance(tool_name, str)
                or tool_name not in self.allowed_tools
            ):
                history.append({
                    "type": "tool_rejected",
                    "tool": tool_name,
                    "error": "工具未注册或不在允许调用列表中",
                })

                return build_response(
                    "error",
                    error=f"拒绝调用未授权工具：{tool_name}",
                )

            # 执行真实工具。
            # 唐苗补：scenario / win_start / win_end 若模型未填，而后端上下文已给出，
            # 用上下文补齐（模型显式传入的值优先，不覆盖）。避免模型漏一个字段就白跑一步。
            if isinstance(arguments, dict) and isinstance(context, dict):
                arguments = dict(arguments)
                ctx_defaults = {
                    "scenario": context.get("scenario"),
                    "win_start": context.get("win_start") or context.get("window_start"),
                    "win_end": context.get("win_end") or context.get("window_end"),
                }
                for key, default_value in ctx_defaults.items():
                    if not arguments.get(key) and default_value:
                        arguments[key] = default_value

            token = set_current_store(hypothesis_store)
            try:
                result = self.executor.execute(
                    tool_name,
                    arguments,
                )
            finally:
                reset_current_store(token)

            result_dict = result.to_dict()

            # 假设核查工具：证据编号与 step 一一对应（E{step:03d}），先回填到假设记录，
            # 再登记证据，保证 planner / 证据链 / 前端看到同一份 evidence_id 绑定。
            if (
                tool_name == "run_registered_test"
                and result.status == "success"
                and isinstance(result.data, dict)
            ):
                hypothesis = result.data.get("hypothesis")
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
                        # result.data / result_dict["data"] / envelope["data"] 是同一引用
                        result.data["hypothesis"] = refreshed

            # 每次工具执行后立即登记证据，包括失败结果。
            evidence_record = evidence_manager.add_tool_result(
                step=step,
                tool_name=tool_name,
                arguments=arguments,
                result=result_dict,
            )

            # 保留原有 history 结构，增加证据编号。
            history.append({
                "type": "tool_result",
                "tool": tool_name,
                "arguments": arguments,
                "result": result_dict,
                "evidence_id": evidence_record["evidence_id"],
            })

        # 达到最大决策次数，不伪造最终答案。
        return build_response(
            "max_steps_reached",
            error=(
                f"达到最大决策步数（{self.max_steps}），"
                "未生成最终答复"
            ),
        )
