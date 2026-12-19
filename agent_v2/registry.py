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
    额外注册 V2 多假设核查、统计、方案仿真、用户影响与历史案例工具。"""
    from .tool_specs import (
        ANALYZE_USER_IMPACT_SCHEMA,
        COMPARE_WINDOWS_SCHEMA,
        RETRIEVE_CASES_SCHEMA,
        REVIEW_CASE_SCHEMA,
        RUN_REGISTERED_TEST_DESCRIPTION,
        RUN_REGISTERED_TEST_SCHEMA,
        SAVE_CASE_SCHEMA,
        SIMULATE_PLAN_CANDIDATES_SCHEMA,
        TOOL_SCHEMA_OVERRIDES,
    )
    from .case_repository import retrieve_cases, review_case, save_case
    from .hypothesis import run_registered_test
    from .plan_simulation import simulate_plan_candidates
    from .statistics import compare_windows
    from .user_impact import analyze_user_impact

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
    registry.register(
        "compare_windows",
        compare_windows,
        description="统计方法管理：计算均值/中位数/分位数，并与历史基准窗口对比（窗口默认取当前窗口之前等长时段）。",
        param_schema=COMPARE_WINDOWS_SCHEMA,
        access="read",
    )
    registry.register(
        "simulate_plan_candidates",
        simulate_plan_candidates,
        description="优化方案仿真：校验候选参数、同基线逐样本仿真、计算收益分并按确定性规则排序。",
        param_schema=SIMULATE_PLAN_CANDIDATES_SCHEMA,
        access="read",
    )
    registry.register(
        "analyze_user_impact",
        analyze_user_impact,
        description="用户影响分析：基于同基线仿真把 UE 分为 benefited/degraded/unknown/unchanged 四类。",
        param_schema=ANALYZE_USER_IMPACT_SCHEMA,
        access="read",
    )
    registry.register(
        "retrieve_cases",
        retrieve_cases,
        description="检索历史案例（带来源、复核状态、版本与适用性提示）。",
        param_schema=RETRIEVE_CASES_SCHEMA,
        access="read",
    )
    registry.register(
        "save_case",
        save_case,
        description="保存历史案例（v1，默认待复核）。",
        param_schema=SAVE_CASE_SCHEMA,
        access="write",
    )
    registry.register(
        "review_case",
        review_case,
        description="更新历史案例复核状态并生成新版本。",
        param_schema=REVIEW_CASE_SCHEMA,
        access="write",
    )
    return registry