"""V2 工具执行器。"""
import inspect
import types
from typing import Union, get_args, get_origin, get_type_hints
from .registry import ToolRegistry
from .schemas import ToolResult

def _matches_type(value, annotation) -> bool:
    if annotation is inspect.Parameter.empty:
        return True
    if value is None:
        return type(None) in get_args(annotation) or annotation is type(None)
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (Union, types.UnionType):
        return any(_matches_type(value, item) for item in args)
    if origin is not None:
        return isinstance(value, origin)
    if isinstance(annotation, type):
        if annotation is int and isinstance(value, bool):
            return False
        return isinstance(value, annotation)
    return True

class ToolExecutor:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def _validate(self, name: str, arguments: dict) -> None:
        if not isinstance(arguments, dict):
            raise TypeError("工具参数必须是字典")
        func = self.registry.get(name)
        signature = inspect.signature(func)
        unknown = set(arguments) - set(signature.parameters)
        if unknown:
            raise ValueError(f"工具 {name} 收到未知参数：{sorted(unknown)}")
        for key, p in signature.parameters.items():
            if p.default is inspect.Parameter.empty and p.kind not in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD
            ) and key not in arguments:
                raise ValueError(f"工具 {name} 缺少必填参数：{key}")
        try:
            hints = get_type_hints(func)
        except Exception:
            hints = {}
        for key, value in arguments.items():
            ann = hints.get(key)
            if ann is not None and not _matches_type(value, ann):
                raise TypeError(f"参数 {key} 类型错误，收到 {type(value).__name__}")

    def execute(self, name: str, arguments: dict) -> ToolResult:
        try:
            self._validate(name, arguments)
            data = self.registry.get(name)(**arguments)
            return ToolResult(name, "success", data=data)
        except Exception as exc:
            return ToolResult(name, "error", error=f"{type(exc).__name__}: {exc}")
