# evidence_store.py —— V2 受控编排器的证据登记模块（唐苗 · 后端地基）
# 职责：编排器每调用一次工具，就把"用了什么工具、入参、对象、时间范围、指标、单位、口径、
# 结果状态、关键结论"登记成一条证据。
# 两个用途：
#   1. 喂给大模型：让模型每一步都看得到此前的真实结果，据此决定下一步（而不是凭空规划）；
#   2. 回传给前端：在"分析过程"面板里逐步展示证据链，支撑"AI 深度 = 可追溯的动态决策"。
#
# P1 升级：在 evidence_id/step/tool 基础上补齐统一标识五字段——
#   object（分析对象）、window（时间范围）、metric（指标）、unit（单位）、caliber（计算口径）。
#
# 设计边界：
#   * 只存"精简结论 + 结构化关键值"，不存完整 series/大数组，避免 prompt 膨胀、内存失控；
#   * 按 run（一次提问 = 一个 run_id）隔离，互不串话；
#   * 纯内存实现，预留 to_dict / 持久化入口，后续要落库时不改调用方。
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

# 指标 → 单位映射（统一口径，前端/模型直接引用）
METRIC_UNITS = {
    "rsrp": "dBm",
    "sinr": "dB",
    "throughput": "Mbps",
    "prb_usage": "%",
}


@dataclass
class EvidenceRecord:
    """一条工具调用证据。data_ref 只放结构化关键值，不放原始序列。"""
    step: int                          # 第几步（从 1 开始）
    tool: str                          # 工具名（与 tool_registry 注册名一致）
    args: dict[str, Any]               # 调用入参（已归一化）
    status: str                        # ok / no_data / failed
    summary: str                       # 给模型看的一句话结论
    data_ref: dict[str, Any]           # 结构化关键结果（精简）
    evidence_id: str                   # 证据唯一编号
    timestamp: float                   # 登记时间（time.time）
    # ===== 统一标识五字段（P1）=====
    object: str | None = None          # 分析对象：AP-01 / UE-03 / 整网
    window: dict[str, Any] | None = None   # 时间范围 {"start": ..., "end": ...}
    metric: str | None = None          # 指标：rsrp/sinr/throughput
    unit: str | None = None            # 单位：dBm/dB/Mbps/%
    caliber: str | None = None         # 计算口径/方法：均值/IDW/规则引擎等

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "step": self.step,
            "tool": self.tool,
            "args": self.args,
            "status": self.status,
            "summary": self.summary,
            "data_ref": self.data_ref,
            "timestamp": self.timestamp,
            "object": self.object,
            "window": self.window,
            "metric": self.metric,
            "unit": self.unit,
            "caliber": self.caliber,
        }


def build_evidence_meta(context: Any, args: dict[str, Any],
                        caliber: str | None = None) -> dict[str, Any]:
    """从运行上下文和参数自动提取统一标识五字段，供 add 时传入。

    依赖鸭子类型：context 需有 scenario/window_start/window_end/message。
    """
    ap_id = args.get("ap_id")
    user_id = args.get("user_id")
    obj = user_id or ap_id or "整网"
    metric = args.get("metric")
    return {
        "object": obj,
        "window": {"start": getattr(context, "window_start", None),
                   "end": getattr(context, "window_end", None)},
        "metric": metric,
        "unit": METRIC_UNITS.get(metric) if metric else None,
        "caliber": caliber,
    }


class EvidenceStore:
    """一次分析运行的证据容器。线程安全（FastAPI 多线程下也能安全追加）。"""

    def __init__(self, run_id: str | None = None) -> None:
        self.run_id: str = run_id or f"run-{uuid.uuid4().hex[:12]}"
        self._records: list[EvidenceRecord] = []
        self._lock = threading.Lock()

    def add(self, tool: str, args: dict[str, Any] | None, status: str,
            summary: str, data_ref: dict[str, Any] | None = None,
            object: str | None = None, window: dict[str, Any] | None = None,
            metric: str | None = None, unit: str | None = None,
            caliber: str | None = None) -> EvidenceRecord:
        """登记一条证据，step 自动递增；统一标识五字段可选。"""
        with self._lock:
            record = EvidenceRecord(
                step=len(self._records) + 1,
                tool=tool,
                args=dict(args or {}),
                status=str(status or "ok"),
                summary=str(summary or ""),
                data_ref=dict(data_ref or {}),
                evidence_id=f"ev-{uuid.uuid4().hex[:10]}",
                timestamp=time.time(),
                object=object,
                window=window,
                metric=metric,
                unit=unit,
                caliber=caliber,
            )
            self._records.append(record)
            return record

    def all(self) -> list[EvidenceRecord]:
        with self._lock:
            return list(self._records)

    def count(self) -> int:
        with self._lock:
            return len(self._records)

    def latest(self) -> EvidenceRecord | None:
        with self._lock:
            return self._records[-1] if self._records else None

    def snapshots(self) -> list[dict[str, Any]]:
        """给前端的可序列化快照（分析过程面板直接用）。"""
        with self._lock:
            return [r.to_dict() for r in self._records]

    def to_brief_text(self) -> str:
        """压缩成喂给模型的文本：每条证据一行，模型据此判断下一步。
        没有证据时返回空串，编排器据此知道这是第一步。"""
        with self._lock:
            if not self._records:
                return ""
            lines = []
            for r in self._records:
                lines.append(f"[步骤{r.step}] 工具={r.tool} 状态={r.status}；{r.summary}")
            return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        """整运行快照（预留持久化/导出用）。"""
        with self._lock:
            return {"run_id": self.run_id, "records": [r.to_dict() for r in self._records]}
