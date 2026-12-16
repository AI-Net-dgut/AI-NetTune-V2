"""P0 参数 Schema 覆盖表 + 第 8 个工具声明（唐苗补）。

组长的 registry.register 用 inspect.signature 反射参数名/必填，但无法表达：
参数类型、取值范围（enum）、格式（pattern）、默认值、调用权限（access）。
这里为 8 个工具补齐显式 JSON Schema：
  * 反射得到的 parameters / 签名注解仍由执行器用于实际校验（保持原行为）；
  * 本表覆盖 ToolSpec.to_json_schema()，供大模型规划器与工具目录展示完整约束。
每个 schema 的 properties 必须与工具函数签名参数一一对应，否则执行器会判"未知参数"。
"""
from __future__ import annotations

from typing import Any

from .hypothesis import EXTERNAL_TEST_ID, selectable_test_ids, tests_brief

# ---------- 可复用的字段描述 ----------
SCENARIO: dict[str, Any] = {
    "type": "string",
    "enum": ["校园", "商场", "体育馆"],
    "description": "场景（协议允许值；数据集实际覆盖范围以接口返回为准）",
}
WIN_START: dict[str, Any] = {
    "type": "string",
    "description": "查询窗口开始时间，如 2026-01-01 10:00:00；不传由工具取默认窗口",
}
WIN_END: dict[str, Any] = {
    "type": "string",
    "description": "查询窗口结束时间，如 2026-01-01 12:00:00；不传由工具取默认窗口",
}
AP_ID: dict[str, Any] = {
    "type": "string",
    "pattern": r"^AP-\d{2}$",
    "description": "AP 编号，如 AP-01；不传表示整网/场景聚合",
}
USER_ID: dict[str, Any] = {
    "type": "string",
    "pattern": r"^UE-\d{2}$",
    "description": "用户编号，如 UE-01",
}
MESSAGE: dict[str, Any] = {
    "type": "string",
    "description": "用户原问题（用于生成解释，可不传）",
}
QUESTION: dict[str, Any] = {
    "type": "string",
    "description": "闲聊/能力询问的问题原文",
}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


# ---------- 7 个 V1 工具 + run_registered_test 的显式 Schema ----------
TOOL_SCHEMA_OVERRIDES: dict[str, dict[str, Any]] = {
    "query_kpi": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "ap_id": AP_ID, "user_id": USER_ID},
            ["scenario"],
        ),
    },
    "fault_diagnosis": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "ap_id": AP_ID, "message": MESSAGE, "user_id": USER_ID},
            ["scenario"],
        ),
    },
    "user_experience": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "user_id": USER_ID, "message": MESSAGE, "ap_id": AP_ID},
            ["scenario", "user_id"],
        ),
    },
    "get_heatmap": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END},
            ["scenario"],
        ),
    },
    "get_topology": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END},
            ["scenario"],
        ),
    },
    "forecast": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "message": MESSAGE},
            ["scenario"],
        ),
    },
    "chat": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "question": QUESTION},
            ["scenario"],
        ),
    },
}

RUN_REGISTERED_TEST_DESCRIPTION = (
    "多假设核查（V2 方向二）：按已注册的确定性检验对某条候选原因做四态判定"
    "（pending/supported/refuted/inconclusive），支持/反驳证据与缺失信息由程序按固定判据和真实采样算出，"
    f"模型不得自创阈值。已注册 test_id：{tests_brief()}。"
    "用法：① 新核查——不传 hypothesis_id，可对多条候选原因多次调用，同一轮内累积为多假设集合；"
    "② 修订——传此前返回的 hypothesis_id 和修正后的 test_id/statement/对象，新建修订版"
    "（supersedes_id 指向旧记录），旧记录与检验历史保留；"
    f"③ 外部核查建议——候选原因没有对应注册检验（如新增遮挡物/环境变化、业务突发、邻区切换参数）时"
    f"test_id 传 {EXTERNAL_TEST_ID!r}，登记为当前不可检验（inconclusive、verifiable=false），"
    "不参与已验证结论。典型映射：弱覆盖/RSRP低→weak_coverage；拥塞/PRB高→congestion；"
    "SINR低且RSRP尚可→interference；吞吐低→low_throughput；丢包高→high_packet_loss；"
    "指定用户弱体验→edge_user。"
)

RUN_REGISTERED_TEST_SCHEMA: dict[str, Any] = _schema(
    {
        "scenario": SCENARIO,
        "win_start": WIN_START,
        "win_end": WIN_END,
        "test_id": {
            "type": "string",
            "enum": selectable_test_ids(),
            "description": "已注册检验编号：" + tests_brief()
                           + f"；或用 {EXTERNAL_TEST_ID!r} 登记无注册检验可验证的外部核查建议",
        },
        "ap_id": AP_ID,
        "user_id": USER_ID,
        "statement": {
            "type": "string",
            "maxLength": 200,
            "description": "待检验的候选原因命题（可不传，默认按检验名生成）",
        },
        "hypothesis_id": {
            "type": "string",
            "pattern": r"^h-[0-9a-f]{8}$",
            "description": "可选：要修订的已有假设编号（此前 run_registered_test 返回的 hypothesis_id）。"
                           "给出时新建修订版（supersedes_id 指向旧记录），旧记录与检验事件保持不变；"
                           "不传则新建一条假设。",
        },
    },
    ["scenario", "test_id"],
)