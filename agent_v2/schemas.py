"""V2 工具接口的数据结构定义。"""
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParameterSpec:
    """描述一个工具参数。"""
    name: str
    annotation: str
    required: bool
    default: Any = None
    description: str = ""


@dataclass
class ToolSpec:
    """描述一个可供 Agent 调用的工具。"""
    name: str
    description: str
    parameters: list[ParameterSpec] = field(default_factory=list)

    def to_json_schema(self) -> dict:
        """生成适用于工具参数描述的 JSON Schema。"""
        properties = {}
        required = []
        for param in self.parameters:
            properties[param.name] = {
                "type": "string",
                "description": param.description or param.annotation,
            }
            if param.required:
                required.append(param.name)
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }


@dataclass
class ToolResult:
    """统一封装工具执行结果。"""
    tool_name: str
    status: str
    data: Any = None
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "tool_name": self.tool_name,
            "status": self.status,
            "data": self.data,
            "error": self.error,
        }
