"""V2 工具注册中心。"""
import importlib
import inspect
from typing import Any, Callable, get_type_hints
from .schemas import ParameterSpec, ToolSpec


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Callable] = {}
        self._specs: dict[str, ToolSpec] = {}

    def register(
        self,
        name: str,
        func: Callable,
        description: str = "",
        *,
        param_schema: dict[str, Any] | None = None,
        access: str = "read",
    ) -> None:
        if not name or not callable(func):
            raise ValueError("工具名称不能为空，且必须提供可调用函数")
        if name in self._tools:
            raise ValueError(f"工具重复注册：{name}")
        signature = inspect.signature(func)
        try:
            hints = get_type_hints(func)
        except Exception:
            hints = {}
        params = []
        for p in signature.parameters.values():
            if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                continue
            ann = hints.get(p.name, p.annotation)
            ann_name = "未标注" if ann is inspect.Parameter.empty else (
                ann.__name__ if isinstance(ann, type) else str(ann))
            required = p.default is inspect.Parameter.empty
            params.append(ParameterSpec(p.name, ann_name, required,
                                        None if required else p.default))
        self._tools[name] = func
        self._specs[name] = ToolSpec(name, description or inspect.getdoc(func) or "", params,
                                     access=access, param_schema=param_schema)

    def get(self, name: str) -> Callable:
        if name not in self._tools:
            raise KeyError(f"未注册的工具：{name}")
        return self._tools[name]

    def get_spec(self, name: str) -> ToolSpec:
        if name not in self._specs:
            raise KeyError(f"未注册的工具：{name}")
        return self._specs[name]

    def list_tools(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    @classmethod
    def from_mapping(cls, mapping: dict[str, Callable]):
        obj = cls()
        for name, func in mapping.items():
            obj.register(name, func)
        return obj

    @classmethod
    def from_main(cls):
        return create_default_registry()


def create_default_registry() -> ToolRegistry:
    """基于 main.TOOLS 自动注册 7 个 V1 工具，并叠加 P0 Schema/权限；
    额外注册 V2 方向二的多假设核查工具 run_registered_test。"""
    from .tool_specs import (
        RUN_REGISTERED_TEST_DESCRIPTION,
        RUN_REGISTERED_TEST_SCHEMA,
        TOOL_SCHEMA_OVERRIDES,
    )
    from .hypothesis import run_registered_test

    module = importlib.import_module("main")
    mapping = getattr(module, "TOOLS", None)
    if not isinstance(mapping, dict):
        raise RuntimeError("main.py 中没有找到有效的 TOOLS 字典")

    registry = ToolRegistry()
    for name, func in mapping.items():
        override = TOOL_SCHEMA_OVERRIDES.get(name, {})
        registry.register(
            name,
            func,
            param_schema=override.get("param_schema"),
            access=override.get("access", "read"),
        )
    registry.register(
        "run_registered_test",
        run_registered_test,
        description=RUN_REGISTERED_TEST_DESCRIPTION,
        param_schema=RUN_REGISTERED_TEST_SCHEMA,
        access="read",
    )
    return registry