# tool_registry.py —— V2 工具注册表（唐苗 · 后端地基）
# 解决的问题：main.py 现有 7 个工具函数签名各不相同（有的要 ap_id、有的要 message、有的要 question），
# 编排器无法用统一方式调用。本模块把每个工具收敛成一份"契约"：
#   名字 + 给模型看的说明 + 参数 JSON Schema + 一个统一 runner（在 main.py 里绑定真实函数）。
#
# 关键解耦：本模块**不 import main**，只定义元数据和调用流程；真实函数由 main.py 启动时
# 通过 bind_runner 注入，从而避免"main 导入 registry、registry 又导入 main"的循环导入。
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# ===== 统一运行上下文：无论哪个工具，公共环境都从这里取 =====
@dataclass
class ToolContext:
    scenario: str                 # 场景（校园/商场/体育馆）
    window_start: str             # 查询窗口起
    window_end: str               # 查询窗口止
    message: str                  # 用户原始提问（研判/预测/闲聊生成文字时需要）


# runner 统一签名：拿到上下文 + 模型给的参数，返回工具结果 dict
ToolRunner = Callable[[ToolContext, dict[str, Any]], dict[str, Any]]
# 摘要器：把工具结果转成 (状态, 一句话摘要, 精简关键值)
Summarizer = Callable[[dict[str, Any]], tuple[str, str, dict[str, Any]]]


# ===== 可复用的参数片段（JSON Schema），模型据此知道怎么填参 =====
PARAM_AP_ID = {
    "ap_id": {"type": "string", "description": "AP 编号，如 AP-01；不指定则整网", "default": None},
}
PARAM_USER_ID = {
    "user_id": {"type": "string", "description": "用户/UE 编号，如 UE-03", "default": None},
}
PARAM_METRIC = {
    "metric": {"type": "string", "enum": ["rsrp", "sinr", "throughput"],
               "description": "指标类型，默认 rsrp", "default": "rsrp"},
}


@dataclass
class ToolSpec:
    name: str                                  # 工具名（与 V1 TOOLS 键保持一致）
    description: str                           # 给大模型看的能力说明
    param_schema: dict[str, Any]              # 参数 JSON Schema
    runner: ToolRunner | None = None           # main.py 绑定的真实执行函数
    summarizer: Summarizer | None = None       # 可选自定义摘要器；不填用通用版

    def is_bound(self) -> bool:
        return self.runner is not None


def infer_status(result: dict[str, Any]) -> str:
    """从工具返回里推断执行状态，统一成 ok / no_data / failed 三态。"""
    if not isinstance(result, dict):
        return "failed"
    if result.get("error"):
        return "failed"
    raw = str(result.get("data_status") or result.get("status") or "")
    if raw in ("no_data", "insufficient_data"):
        return "no_data"
    if raw == "failed":
        return "failed"
    return "ok"


def default_summarize(result: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """通用摘要：提取状态、一句话结论和少量关键值，供证据登记与模型决策。"""
    status = infer_status(result)
    summary = str(result.get("reply") or result.get("assessment") or "").strip()
    if not summary:
        summary = {"ok": "执行完成", "no_data": "该时段无可用数据", "failed": "执行失败"}[status]
    # 只挑通用关键字段，避免把大结构塞进 prompt
    keys = ("anomaly_type", "level", "ap_id", "apId", "data_status", "status",
            "filteredAlertCount", "allAlertCount", "worst_ap")
    data_ref = {k: result.get(k) for k in keys if result.get(k) is not None}
    return status, summary[:200], data_ref


class ToolRegistry:
    """工具注册表：负责登记、查询、给模型的清单文本，以及统一调用。"""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def contains(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise KeyError(f"未注册的工具：{name}")
        return self._tools[name]

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def bind_runner(self, name: str, runner: ToolRunner,
                    summarizer: Summarizer | None = None) -> None:
        """main.py 启动时把真实工具函数（适配后）绑进来。"""
        spec = self.get(name)
        spec.runner = runner
        if summarizer is not None:
            spec.summarizer = summarizer

    def all_bound(self) -> bool:
        return bool(self._tools) and all(s.is_bound() for s in self._tools.values())

    def catalog_text(self) -> str:
        """生成给大模型看的工具清单：每个工具说明 + 参数 schema，模型据此选择工具。"""
        lines = []
        for name, spec in self._tools.items():
            params = ", ".join(spec.param_schema.keys()) or "无"
            lines.append(f"- {name}：{spec.description}（参数：{params}）")
        return "\n".join(lines)

    def invoke(self, name: str, args: dict[str, Any] | None,
               context: ToolContext) -> dict[str, Any]:
        """统一调用入口：校验 → 执行 → 捕获异常并标准化，单工具出错不会炸掉整个编排。

        返回固定结构：
          {"ok": bool, "status": str, "result": 原始结果, "summary": str, "data_ref": dict}
        """
        args = dict(args or {})
        if name not in self._tools:
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"模型请求了不存在的工具 {name}", "data_ref": {}}
        spec = self._tools[name]
        if not spec.is_bound():
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"工具 {name} 尚未绑定执行函数", "data_ref": {}}
        try:
            result = spec.runner(context, args)  # type: ignore[misc]
            summarizer = spec.summarizer or default_summarize
            status, summary, data_ref = summarizer(result)
            return {"ok": status != "failed", "status": status, "result": result,
                    "summary": summary, "data_ref": data_ref}
        except Exception as exc:  # noqa: BLE001 - 编排器需要把工具异常转成可控证据
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"工具 {name} 执行异常：{type(exc).__name__}", "data_ref": {}}


def build_empty_registry() -> ToolRegistry:
    """建好 7 个工具的元数据（说明 + 参数 schema），runner 留空，由 main.py 绑定。

    工具名与 V1 main.TOOLS 的键完全一致，便于对照和后续逐工具回迁。
    """
    registry = ToolRegistry()
    specs = [
        ToolSpec(
            name="query_kpi",
            description="查询 KPI 指标数据（RSRP/SINR/吞吐），用于看具体数值、趋势或某对象指标",
            param_schema={**PARAM_AP_ID, **PARAM_USER_ID, **PARAM_METRIC},
        ),
        ToolSpec(
            name="fault_diagnosis",
            description="网络故障研判：分析异常/卡顿/掉线/拥塞/信号差的原因，给出候选原因、证据与处理方案",
            param_schema={**PARAM_AP_ID, **PARAM_USER_ID},
        ),
        ToolSpec(
            name="user_experience",
            description="分析具体用户（UE）的体验与吞吐优化，必须提供 user_id",
            param_schema={**PARAM_USER_ID, **PARAM_AP_ID},
        ),
        ToolSpec(
            name="get_heatmap",
            description="获取信号热力图/覆盖分布图数据",
            param_schema={**PARAM_METRIC},
        ),
        ToolSpec(
            name="get_topology",
            description="获取网络拓扑（AP、UE 及其连接关系）数据",
            param_schema={},
        ),
        ToolSpec(
            name="forecast",
            description="未来预测/预警：预测未来时段的信号、频谱与风险",
            param_schema={**PARAM_AP_ID},
        ),
        ToolSpec(
            name="chat",
            description="闲聊、概念解释或无法判断时的兜底回答",
            param_schema={},
        ),
    ]
    for spec in specs:
        registry.register(spec)
    return registry
