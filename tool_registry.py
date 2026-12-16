# tool_registry.py —— V2 工具注册表（唐苗 · 后端地基）
# 解决的问题：main.py 现有 7 个工具函数签名各不相同（有的要 ap_id、有的要 message、有的要 question），
# 编排器无法用统一方式调用。本模块把每个工具收敛成一份"契约"：
#   名字 + 给模型看的说明 + 标准 JSON Schema（类型/必填/取值范围）+ 调用权限 + 统一 runner。
#
# P0 升级：参数采用标准 JSON Schema（type=object + properties + required + additionalProperties=false），
#   模型能严格按 schema 填参；invoke 会过滤 schema 外的非法字段。
#
# 关键解耦：本模块**不 import main**，只定义元数据和调用流程；真实函数由 main.py 启动时
# 通过 bind_runner 注入，从而避免"main 导入 registry、registry 又导入 main"的循环导入。
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

# V2 方向二（唐苗新增）：注册检验编号来自 hypothesis_verifier（纯标准库模块，无循环导入）
import hypothesis_verifier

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


# ===== 字段级属性（JSON Schema property），统一复用，保证各工具口径一致 =====
FIELD_AP_ID = {
    "type": "string",
    "pattern": "^AP-\\d{2}$",
    "description": "AP 编号，如 AP-01；不指定则整网（大小写/补零由后端归一）",
}
FIELD_USER_ID = {
    "type": "string",
    "pattern": "^UE-\\d{2}$",
    "description": "用户/UE 编号，如 UE-03",
}
FIELD_METRIC = {
    "type": "string",
    "enum": ["rsrp", "sinr", "throughput"],
    "default": "rsrp",
    "description": "指标类型，默认 rsrp",
}


def object_schema(properties: dict[str, dict[str, Any]],
                  required: tuple[str, ...] = ()) -> dict[str, Any]:
    """构造标准对象 JSON Schema；additionalProperties=false 禁止模型填无关参数。"""
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


# 各工具的完整参数 Schema（P0）
SCHEMA_QUERY_KPI = object_schema(
    {"ap_id": FIELD_AP_ID, "user_id": FIELD_USER_ID, "metric": FIELD_METRIC})
SCHEMA_FAULT_DIAGNOSIS = object_schema(
    {"ap_id": FIELD_AP_ID, "user_id": FIELD_USER_ID})
SCHEMA_USER_EXPERIENCE = object_schema(
    {"user_id": FIELD_USER_ID, "ap_id": FIELD_AP_ID}, required=("user_id",))
SCHEMA_HEATMAP = object_schema({"metric": FIELD_METRIC})
SCHEMA_EMPTY = object_schema({})
SCHEMA_FORECAST = object_schema({"ap_id": FIELD_AP_ID})
# V2 方向二：注册检验工具。test_id 只能从已注册枚举里选（模型不能自造检验/阈值）
SCHEMA_RUN_REGISTERED_TEST = object_schema({
    "test_id": {
        "type": "string",
        "enum": hypothesis_verifier.test_ids(),
        "description": "已注册检验编号（" + hypothesis_verifier.tests_brief() + "）",
    },
    "ap_id": FIELD_AP_ID,
    "user_id": FIELD_USER_ID,
    "statement": {
        "type": "string",
        "maxLength": 200,
        "description": "候选原因命题（可选，仅回显留痕；不参与判据）",
    },
}, required=("test_id",))


@dataclass
class ToolSpec:
    name: str                                  # 工具名（与 V1 TOOLS 键保持一致）
    description: str                           # 给大模型看的能力说明
    param_schema: dict[str, Any]               # 标准 JSON Schema
    access: str = "read"                       # 调用权限：read=只读分析；write=会变更配置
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


def _filter_args(schema: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """按 schema 只保留声明过的字段（additionalProperties=false 的落地）。"""
    allowed = set((schema.get("properties") or {}).keys())
    if not allowed:
        return {}
    return {k: v for k, v in args.items() if k in allowed}


ENVELOPE_SCHEMA_VERSION = "v2.1"


def build_envelope(name: str, spec: ToolSpec, context: ToolContext, args: dict[str, Any],
                   raw: dict[str, Any], status: str, summary: str) -> dict[str, Any]:
    """统一返回 envelope（P1）：外层字段固定，原始业务结果完整保留。

    结构：
      schema_version / tool / data_status / access / reply / meta（统一外层）
      data：完整原始结果（detail/chart/assessment/plans/query_ref 等一个不丢）
      同时把原始字段平铺到顶层，保证现有前端读 data.reply / data.plans 等不受影响。
    """
    envelope: dict[str, Any] = {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "tool": name,
        "data_status": status,
        "access": spec.access,
        "reply": raw.get("reply") if isinstance(raw, dict) else summary,
        "meta": {
            "scenario": context.scenario,
            "window": {"start": context.window_start, "end": context.window_end},
            "args": args,
        },
        "data": raw,
    }
    # 平铺原始业务字段（setdefault 不覆盖统一外层的同名字段），保持向后兼容
    if isinstance(raw, dict):
        for key, value in raw.items():
            envelope.setdefault(key, value)
    return envelope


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
        """生成给大模型看的工具清单：说明 + 权限 + 必填 + 参数，模型据此选择工具。"""
        lines = []
        for name, spec in self._tools.items():
            props = spec.param_schema.get("properties") or {}
            required = spec.param_schema.get("required") or []
            param_names = ", ".join(props.keys()) or "无"
            req_note = f"，必填：{', '.join(required)}" if required else ""
            lines.append(f"- {name}（权限={spec.access}{req_note}）：{spec.description}（参数：{param_names}）")
        return "\n".join(lines)

    def invoke(self, name: str, args: dict[str, Any] | None,
               context: ToolContext) -> dict[str, Any]:
        """统一调用入口：校验 → 过滤非法参数 → 执行 → 捕获异常并标准化，单工具出错不会炸掉整个编排。

        返回固定结构：
          {"ok": bool, "status": str, "result": 原始结果, "summary": str, "data_ref": dict}
        """
        args = dict(args or {})
        if name not in self._tools:
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"模型请求了不存在的工具 {name}",
                    "data_ref": {}, "envelope": None}
        spec = self._tools[name]
        if not spec.is_bound():
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"工具 {name} 尚未绑定执行函数",
                    "data_ref": {}, "envelope": None}
        clean_args = _filter_args(spec.param_schema, args)
        try:
            result = spec.runner(context, clean_args)  # type: ignore[misc]
            summarizer = spec.summarizer or default_summarize
            status, summary, data_ref = summarizer(result)
            envelope = build_envelope(name, spec, context, clean_args, result, status, summary)
            return {"ok": status != "failed", "status": status, "result": result,
                    "summary": summary, "data_ref": data_ref, "envelope": envelope}
        except Exception as exc:  # noqa: BLE001 - 编排器需要把工具异常转成可控证据
            return {"ok": False, "status": "failed", "result": None,
                    "summary": f"工具 {name} 执行异常：{type(exc).__name__}",
                    "data_ref": {}, "envelope": None}


def build_empty_registry() -> ToolRegistry:
    """建好 7 个工具的元数据（说明 + 完整 schema + 权限），runner 留空，由 main.py 绑定。

    工具名与 V1 main.TOOLS 的键完全一致，便于对照和后续逐工具回迁。
    7 个对话工具均为只读分析（access=read），真正的写操作在 /api/sim/apply。
    """
    registry = ToolRegistry()
    specs = [
        ToolSpec(
            name="query_kpi",
            description="查询 KPI 指标数据（RSRP/SINR/吞吐），用于看具体数值、趋势或某对象指标",
            param_schema=SCHEMA_QUERY_KPI,
        ),
        ToolSpec(
            name="fault_diagnosis",
            description="网络故障研判：分析异常/卡顿/掉线/拥塞/信号差的原因，给出候选原因、证据与处理方案",
            param_schema=SCHEMA_FAULT_DIAGNOSIS,
        ),
        ToolSpec(
            name="user_experience",
            description="分析具体用户（UE）的体验与吞吐优化",
            param_schema=SCHEMA_USER_EXPERIENCE,
        ),
        ToolSpec(
            name="get_heatmap",
            description="获取信号热力图/覆盖分布图数据",
            param_schema=SCHEMA_HEATMAP,
        ),
        ToolSpec(
            name="get_topology",
            description="获取网络拓扑（AP、UE 及其连接关系）数据",
            param_schema=SCHEMA_EMPTY,
        ),
        ToolSpec(
            name="forecast",
            description="未来预测/预警：预测未来时段的信号、频谱与风险",
            param_schema=SCHEMA_FORECAST,
        ),
        ToolSpec(
            name="chat",
            description="闲聊、概念解释或无法判断时的兜底回答",
            param_schema=SCHEMA_EMPTY,
        ),
        # V2 方向二（唐苗新增）：多假设核查工具——对候选原因做注册检验，四态由程序算，模型不能自定阈值
        ToolSpec(
            name="run_registered_test",
            description=("候选原因核查（假设检验）：给定已注册检验 test_id 与对象（ap_id/user_id），"
                         "由程序按固定判据算出 supported/refuted/inconclusive 及支持/反驳证据，"
                         "用于逐条验证候选原因是否成立；每次核查一条假设，多条候选原因分多次调用；"
                         "判据不由模型自定义。检验清单：" + hypothesis_verifier.tests_brief()),
            param_schema=SCHEMA_RUN_REGISTERED_TEST,
        ),
    ]
    for spec in specs:
        registry.register(spec)
    return registry
