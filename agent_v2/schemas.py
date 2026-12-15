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

@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: list[ParameterSpec] = field(default_factory=list)

    def to_json_schema(self) -> dict:
        properties, required = {}, []
        for p in self.parameters:
            properties[p.name] = {"type": "string", "description": p.description or p.annotation}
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

    def to_dict(self) -> dict:
        return {"tool_name": self.tool_name, "status": self.status,
                "data": self.data, "error": self.error}
