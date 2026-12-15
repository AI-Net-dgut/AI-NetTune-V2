"""V2 工具注册中心：复用 main.py 中现有 TOOLS，不重写业务函数。"""
import importlib
import inspect
from typing import Callable, get_type_hints

from .schemas import ParameterSpec, ToolSpec


class ToolRegistry:
    """管理允许 Agent 调用的工具。"""

    def __init__(self):
        self._tools: dict[str, Callable] = {}
        self._specs: dict[str, ToolSpec] = {}

    def register(self, name: str, func: Callable, description: str = "") -> None:
        if not name or not callable(func):
            raise ValueError("工具名称不能为空，且必须提供可调用函数")
        if name in self._tools:
            raise ValueError(f"工具重复注册：{name}")

        signature = inspect.signature(func)
        try:
            hints = get_type_hints(func)
        except Exception:
            hints = {}

        parameters = []
        for param in signature.parameters.values():
            if param.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue

            annotation = hints.get(param.name, param.annotation)
            if annotation is inspect.Parameter.empty:
                annotation_name = "未标注"
            elif isinstance(annotation, type):
                annotation_name = annotation.__name__
            else:
                annotation_name = str(annotation)

            required = param.default is inspect.Parameter.empty
            parameters.append(ParameterSpec(
                name=param.name,
                annotation=annotation_name,
                required=required,
                default=None if required else param.default,
            ))

        self._tools[name] = func
        self._specs[name] = ToolSpec(
            name=name,
            description=description or inspect.getdoc(func) or "",
            parameters=parameters,
        )

    def get(self, name: str) -> Callable:
        try:
            return self._tools[name]
        except KeyError:
            raise KeyError(f"未注册的工具：{name}") from None

    def get_spec(self, name: str) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError:
            raise KeyError(f"未注册的工具：{name}") from None

    def list_tools(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    @classmethod
    def from_mapping(cls, mapping: dict[str, Callable]):
        registry = cls()
        for name, func in mapping.items():
            registry.register(name, func)
        return registry

    @classmethod
    def from_main(cls):
        """导入 main 模块并读取其 TOOLS 字典。"""
        main_module = importlib.import_module("main")
        mapping = getattr(main_module, "TOOLS", None)
        if not isinstance(mapping, dict):
            raise RuntimeError("main.py 中没有找到有效的 TOOLS 字典")
        return cls.from_mapping(mapping)


def create_default_registry() -> ToolRegistry:
    """从现有 main.py 加载默认工具注册表。"""
    return ToolRegistry.from_main()
