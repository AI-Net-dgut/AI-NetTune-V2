"""V2 动态工具编排器（模型无关核心）。"""
from __future__ import annotations
from typing import Any, Callable
from .executor import ToolExecutor
from .registry import ToolRegistry

Planner = Callable[[dict[str, Any]], dict[str, Any]]


class DynamicOrchestrator:
    """根据 planner 的动态决策循环调用工具。"""

    def __init__(self, registry: ToolRegistry, planner: Planner, *,
                 allowed_tools: list[str] | None = None, max_steps: int = 6):
        if max_steps < 1:
            raise ValueError("max_steps 必须大于等于 1")
        self.registry = registry
        self.executor = ToolExecutor(registry)
        self.planner = planner
        registered = {spec.name for spec in registry.list_tools()}
        # 默认不开放 chat，避免普通对话入口递归调用。
        self.allowed_tools = set(allowed_tools) if allowed_tools is not None else registered - {"chat", "tool_chat"}
        unknown = self.allowed_tools - registered
        if unknown:
            raise ValueError(f"允许列表包含未注册工具：{sorted(unknown)}")
        self.max_steps = max_steps

    def run(self, user_request: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("user_request 不能为空")

        history = []
        available_tools = []
        for spec in self.registry.list_tools():
            if spec.name in self.allowed_tools:
                available_tools.append({
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": [
                        {"name": p.name, "annotation": p.annotation,
                         "required": p.required, "default": p.default}
                        for p in spec.parameters
                    ],
                })

        for step in range(1, self.max_steps + 1):
            payload = {
                "user_request": user_request,
                "context": context or {},
                "history": list(history),
                "available_tools": available_tools,
                "step": step,
                "max_steps": self.max_steps,
            }
            try:
                decision = self.planner(payload)
            except Exception as exc:
                return {"status": "error", "answer": None, "steps": history,
                        "error": f"planner 执行失败：{type(exc).__name__}: {exc}"}

            if not isinstance(decision, dict):
                return {"status": "error", "answer": None, "steps": history,
                        "error": "planner 返回值必须是字典"}

            kind = decision.get("type")
            if kind == "final":
                answer = decision.get("answer")
                if not isinstance(answer, str) or not answer.strip():
                    return {"status": "error", "answer": None, "steps": history,
                            "error": "final 决策缺少有效 answer"}
                return {"status": "success", "answer": answer, "steps": history,
                        "tool_calls": sum(x["type"] == "tool_result" for x in history)}

            if kind != "tool_call":
                return {"status": "error", "answer": None, "steps": history,
                        "error": "决策类型必须为 tool_call 或 final"}

            name = decision.get("tool")
            args = decision.get("arguments", {})
            if not isinstance(name, str) or name not in self.allowed_tools:
                return {"status": "error", "answer": None,
                        "steps": history,
                        "error": f"拒绝调用未授权工具：{name}"}

            result = self.executor.execute(name, args)
            history.append({"type": "tool_result", "tool": name,
                            "arguments": args, "result": result.to_dict()})

        return {"status": "max_steps_reached", "answer": None,
                "steps": history,
                "error": f"达到最大决策步数（{self.max_steps}），未生成最终答复"}
