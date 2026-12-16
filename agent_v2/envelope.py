"""V2 工具统一返回封装（P1 · 唐苗补）。

V1 各工具业务结构不统一：有的返回 detail，有的返回 chart，有的返回 assessment/plans。
本模块把任何工具结果统一封装为 schema_version=v2.1 的 envelope：
  * 外层统一：schema_version / tool / data_status / access / reply / error / meta；
  * data 保留原始完整结果（不裁剪、不改写）；
  * 原始业务字段平铺到顶层（旧调用方无需解包仍可按原字段名读取）。
"""
from __future__ import annotations

from typing import Any

ENVELOPE_SCHEMA_VERSION = "v2.1"

# 工具自身声明的"非错误但无数据"状态，映射到统一 data_status=no_data
_NO_DATA_STATUSES = {"no_data", "insufficient_data"}


def _normalize_data_status(status: str, data: Any) -> str:
    if status == "error":
        return "failed"
    if isinstance(data, dict):
        raw_status = data.get("data_status") or data.get("status")
        if raw_status in _NO_DATA_STATUSES:
            return "no_data"
    return "ok"


def build_envelope(
    tool_name: str,
    access: str,
    data: Any,
    status: str = "success",
    error: str | None = None,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造统一返回封装；业务字段原样保留在 data，并平铺到顶层。"""
    reply = ""
    if isinstance(data, dict):
        reply = str(data.get("reply") or "")
    if not reply and error:
        reply = str(error)
    envelope: dict[str, Any] = {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "tool": tool_name,
        "data_status": _normalize_data_status(status, data),
        "access": access,
        "reply": reply,
        "error": error,
        "meta": {"args": arguments or {}},
        "data": data,
    }
    if isinstance(data, dict):
        for key, value in data.items():
            envelope.setdefault(key, value)
    return envelope