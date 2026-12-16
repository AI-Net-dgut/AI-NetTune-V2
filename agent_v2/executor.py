"""V2 工具执行器。"""
import inspect
import types
from typing import Union, get_args, get_origin, get_type_hints
from .envelope import build_envelope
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
        # P0（唐苗补）：显式 Schema 里声明的 required 也要校验
        # （例如 user_experience 必须带 user_id、run_registered_test 必须带 test_id，
        #  这两个参数在函数签名里带默认值，仅靠 signature 拦不住）。
        spec = self.registry.get_spec(name)
        schema_required = (spec.param_schema or {}).get("required") or []
        for key in schema_required:
            if key not in arguments:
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
        has_tool = self.registry.has_tool(name)
        access = self.registry.get_spec(name).access if has_tool else "unknown"
        args_for_meta = arguments if isinstance(arguments, dict) else {}
        try:
            self._validate(name, arguments)
            data = self.registry.get(name)(**arguments)
            envelope = build_envelope(
                name, access, data, status="success",
                error=None, arguments=args_for_meta,
            )
            return ToolResult(name, "success", data=data, envelope=envelope)
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            envelope = build_envelope(
                name, access, None, status="error",
                error=message, arguments=args_for_meta,
            )
            return ToolResult(name, "error", error=message, envelope=envelope)