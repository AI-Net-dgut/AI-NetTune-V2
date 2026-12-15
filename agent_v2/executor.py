"""V2 工具执行器：参数校验、执行和结果封装。"""
import inspect
import types
from typing import Union, get_args, get_origin, get_type_hints

from .registry import ToolRegistry
from .schemas import ToolResult


def _matches_type(value, annotation) -> bool:
    """对常见 Python 注解进行运行时类型检查。"""
    if annotation is inspect.Parameter.empty:
        return True
    if value is None:
        return type(None) in get_args(annotation) or annotation is type(None)

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin in (Union, types.UnionType):
        return any(_matches_type(value, item) for item in args)

    if origin is not None:
        # 第一版不对复杂泛型（如 list[str]）做元素级校验。
        return isinstance(value, origin)

    if isinstance(annotation, type):
        # bool 是 int 的子类，但不应被误认为普通整数参数。
        if annotation is int and isinstance(value, bool):
            return False
        return isinstance(value, annotation)

    return True


class ToolExecutor:
    """执行已注册工具；不负责决定调用哪个工具。"""

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def _validate(self, name: str, arguments: dict) -> None:
        if not isinstance(arguments, dict):
            raise TypeError("工具参数必须是字典")

        func = self.registry.get(name)
        signature = inspect.signature(func)
        parameters = signature.parameters

        unknown = set(arguments) - set(parameters)
        if unknown:
            raise ValueError(f"工具 {name} 收到未知参数：{sorted(unknown)}")

        for param_name, param in parameters.items():
            if (
                param.default is inspect.Parameter.empty
                and param.kind not in (
                    inspect.Parameter.VAR_POSITIONAL,
                    inspect.Parameter.VAR_KEYWORD,
                )
                and param_name not in arguments
            ):
                raise ValueError(f"工具 {name} 缺少必填参数：{param_name}")

        try:
            hints = get_type_hints(func)
        except Exception:
            hints = {}

        for param_name, value in arguments.items():
            annotation = hints.get(param_name)
            if annotation is not None and not _matches_type(value, annotation):
                raise TypeError(
                    f"参数 {param_name} 类型错误，收到 {type(value).__name__}"
                )

    def execute(self, name: str, arguments: dict) -> ToolResult:
        try:
            self._validate(name, arguments)
            result = self.registry.get(name)(**arguments)
            return ToolResult(tool_name=name, status="success", data=result)
        except Exception as exc:
            return ToolResult(
                tool_name=name,
                status="error",
                error=f"{type(exc).__name__}: {exc}",
            )
