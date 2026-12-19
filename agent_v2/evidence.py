
"""AI-NetTune V2：统一证据管理模块。

负责记录工具调用、原始返回数据、分析对象、时间窗口和执行状态。
不修改 V1 原始业务数据，不对工具结果进行二次编造。
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from .versions import collect_version_info


# P1（唐苗补）：指标 → 单位映射（证据五字段之一 unit 用）
METRIC_UNITS: dict[str, str] = {
    "rsrp": "dBm",
    "sinr": "dB",
    "throughput": "Mbps",
    "prb_usage": "%",
}


class EvidenceManager:
    """管理一次 Agent 任务中的全部工具证据。"""

    def __init__(self):
        self._records: list[dict[str, Any]] = []

    @staticmethod
    def _find_query_ref(data: Any) -> dict:
        """从工具返回结果中提取查询引用信息。"""
        if isinstance(data, dict):
            query_ref = data.get("query_ref")
            if isinstance(query_ref, dict):
                return query_ref

            for value in data.values():
                result = EvidenceManager._find_query_ref(value)
                if result:
                    return result

        elif isinstance(data, list):
            for item in data:
                result = EvidenceManager._find_query_ref(item)
                if result:
                    return result

        return {}

    @staticmethod
    def _extract_metadata(arguments: dict, data: Any) -> dict:
        """提取场景、对象和时间窗口。"""
        query_ref = EvidenceManager._find_query_ref(data)

        return {
            "scenario": (
                query_ref.get("scenario")
                or arguments.get("scenario")
            ),
            "ap_id": (
                query_ref.get("ap_id")
                or arguments.get("ap_id")
            ),
            "user_id": (
                query_ref.get("user_id")
                or arguments.get("user_id")
            ),
            "win_start": (
                query_ref.get("start_time")
                or query_ref.get("win_start")
                or arguments.get("win_start")
            ),
            "win_end": (
                query_ref.get("end_time")
                or query_ref.get("win_end")
                or arguments.get("win_end")
            ),
        }

    def add_tool_result(
        self,
        step: int,
        tool_name: str,
        arguments: dict,
        result: dict,
    ) -> dict:
        """将一次工具执行结果登记为一条证据。"""

        if not isinstance(result, dict):
            raise TypeError("工具执行结果必须为字典")

        data = deepcopy(result.get("data"))
        metadata = self._extract_metadata(arguments, data)

        # P1（唐苗补）：证据统一标识五字段 —— object / window / metric / unit / caliber
        # （caliber=产生该证据的工具名，即数据口径来源）
        metric = arguments.get("metric") if isinstance(arguments, dict) else None
        record = {
            "evidence_id": f"E{step:03d}",
            "step": step,
            "tool_name": tool_name,
            "arguments": deepcopy(arguments),
            "status": result.get("status", "unknown"),
            "error": result.get("error"),
            "metadata": metadata,
            # ---- 证据五字段（统一标识，前端/证据链面板可直接引用）----
            "object": metadata.get("user_id") or metadata.get("ap_id") or "整网",
            "window": {"start": metadata.get("win_start"), "end": metadata.get("win_end")},
            "metric": metric,
            "unit": METRIC_UNITS.get(metric) if isinstance(metric, str) else None,
            "caliber": tool_name,
            # P2：数据版本 / 仿真配置版本 / 算法与口径版本（与结果同时快照）
            "versions": collect_version_info(),
            "observed_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "data": data,
        }

        self._records.append(record)
        return deepcopy(record)

    def list_evidence(self) -> list[dict]:
        """返回当前任务的全部证据。"""
        return deepcopy(self._records)

    def successful_evidence(self) -> list[dict]:
        """只返回执行成功的证据。"""
        return [
            deepcopy(item)
            for item in self._records
            if item["status"] == "success"
        ]

    def failed_evidence(self) -> list[dict]:
        """返回执行失败的证据。"""
        return [
            deepcopy(item)
            for item in self._records
            if item["status"] != "success"
        ]

    def summary(self) -> dict:
        """生成证据统计摘要。"""
        return {
            "total": len(self._records),
            "successful": len(self.successful_evidence()),
            "failed": len(self.failed_evidence()),
            "evidence_ids": [
                item["evidence_id"]
                for item in self._records
            ],
        }
