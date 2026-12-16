"""V2 工具接口的数据结构定义。"""
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParameterSpec:
    name: str
    annotation: str
    required: bool
    default: Any = None
    description: str = ""
    # P0（唐苗补）：参数取值范围元数据；默认 string，兼容组长原反射实现。
    type: str = "string"
    enum: list[Any] | None = None
    pattern: str | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: list[ParameterSpec] = field(default_factory=list)
    # P0（唐苗补）：调用权限（当前全部只读）与显式 JSON Schema 覆盖。
    access: str = "read"
    param_schema: dict[str, Any] | None = None

    def to_json_schema(self) -> dict:
        # 有显式覆盖时直接返回（含 enum / pattern / default / required 完整约束）
        if isinstance(self.param_schema, dict):
            return self.param_schema
        properties, required = {}, []
        for p in self.parameters:
            prop: dict[str, Any] = {
                "type": p.type or "string",
                "description": p.description or p.annotation,
            }
            if p.enum is not None:
                prop["enum"] = list(p.enum)
            if p.pattern:
                prop["pattern"] = p.pattern
            if not p.required and p.default is not None:
                prop["default"] = p.default
            properties[p.name] = prop
            if p.required:
                required.append(p.name)
        return {"type": "object", "properties": properties, "required": required,
                "additionalProperties": False}


@dataclass
class ToolResult:
    tool_name: str
    status: str
    data: Any = None
    error: str | None = None
    envelope: dict[str, Any] | None = None

    def to_dict(self) -> dict:
        return {"tool_name": self.tool_name, "status": self.status,
                "data": self.data, "error": self.error,
                "envelope": self.envelope}