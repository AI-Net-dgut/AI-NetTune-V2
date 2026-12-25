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
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "metric": {
                 "type": "string",
                 "enum": ["rsrp", "sinr", "throughput", "latency", "prb_usage"],
                 "description": "热力指标，默认 rsrp；窗口最长 24 小时",
             }},
            ["scenario"],
        ),
    },
    "get_topology": {
        "access": "read",
        "param_schema": _schema(
            {"scenario": SCENARIO, "win_start": WIN_START, "win_end": WIN_END,
             "ap_id": AP_ID},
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

# ---------- P1 统计 / 方案仿真 / 用户影响 / 历史案例工具的显式 Schema ----------
SIM_PARAMETERS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "仿真参数（完整目标状态由服务端按基线补齐）；范围/步长由 simulation_engine 校验",
    "properties": {
        "tilt": {"type": "number", "minimum": 0, "maximum": 15,
                 "description": "天线下倾角，单位度；步长 0.5，8 -> 5 表示下调 3 度"},
        "tx_power": {"type": "number", "minimum": 10, "maximum": 46,
                     "description": "发射功率的绝对目标值，单位 dBm；步长 0.5；默认 33 提高 3 dB 应填 36"},
        "beam_gain": {"type": "number", "minimum": -10, "maximum": 20,
                      "description": "波束增益，单位 dB；步长 0.5"},
        "capacity": {"type": "string", "enum": ["none", "one_carrier", "two_carriers"],
                     "description": "新增载波配置"},
        "offload_pct": {"type": "number", "minimum": 0, "maximum": 100,
                        "description": "分流比例，单位 %；步长 1"},
    },
    "additionalProperties": False,
}

COMPARE_WINDOWS_SCHEMA: dict[str, Any] = _schema(
    {
        "scenario": SCENARIO,
        "win_start": WIN_START,
        "win_end": WIN_END,
        "baseline_start": {
            "type": "string",
            "description": "历史基准窗口开始时间；不传时按当前窗口之前紧邻的等长时段推断",
        },
        "baseline_end": {
            "type": "string",
            "description": "历史基准窗口结束时间；必须与 baseline_start 同时提供或同时省略",
        },
        "ap_id": AP_ID,
        "user_id": USER_ID,
        "metric": {
            "type": "string",
            "enum": ["rsrp", "sinr", "throughput", "latency", "packet_loss", "prb_usage"],
            "description": "只统计一个指标；不传时统计全部六个指标",
        },
    },
    ["scenario"],
)

SIMULATE_PLAN_CANDIDATES_SCHEMA: dict[str, Any] = _schema(
    {
        "scenario": SCENARIO,
        "ap_id": AP_ID,
        "candidates": {
            "type": "array",
            "minItems": 1,
            "maxItems": 20,
            "description": "候选方案数组；parameters 是绝对目标配置，可带 id/name；展示名称由实际工参变化核实",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "maxLength": 64},
                    "name": {"type": "string", "maxLength": 120},
                    "parameters": SIM_PARAMETERS_SCHEMA,
                },
                "required": ["parameters"],
                "additionalProperties": False,
            },
        },
        "win_start": WIN_START,
        "win_end": WIN_END,
        "baseline": {
            "type": "object",
            "description": "所有候选共用的基线配置；不传时使用 simulation_engine.DEFAULT_PARAMS",
            "properties": SIM_PARAMETERS_SCHEMA["properties"],
            "additionalProperties": False,
        },
    },
    ["scenario", "ap_id", "candidates"],
)

ANALYZE_USER_IMPACT_SCHEMA: dict[str, Any] = _schema(
    {
        "scenario": SCENARIO,
        "ap_id": AP_ID,
        "parameters": {
            "type": "object",
            "description": "待评估的优化参数（同基线仿真）",
            "properties": SIM_PARAMETERS_SCHEMA["properties"],
            "additionalProperties": False,
        },
        "win_start": WIN_START,
        "win_end": WIN_END,
        "baseline": {
            "type": "object",
            "description": "基线配置；不传时使用 simulation_engine.DEFAULT_PARAMS",
            "properties": SIM_PARAMETERS_SCHEMA["properties"],
            "additionalProperties": False,
        },
    },
    ["scenario", "ap_id", "parameters"],
)

RETRIEVE_CASES_SCHEMA: dict[str, Any] = _schema(
    {
        "query": {"type": "string", "description": "关键词（匹配标题/摘要/症状/根因/标签）"},
        "scenario": SCENARIO,
        "ap_id": AP_ID,
        "review_status": {
            "type": "string",
            "enum": ["pending", "approved", "rejected", "needs_revision"],
        },
        "tags": {"type": "array", "items": {"type": "string"}, "description": "标签筛选"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5},
    },
    [],
)

SAVE_CASE_SCHEMA: dict[str, Any] = _schema(
    {
        "title": {"type": "string", "maxLength": 200},
        "scenario": SCENARIO,
        "summary": {"type": "string", "maxLength": 2000},
        "ap_id": AP_ID,
        "user_id": USER_ID,
        "win_start": WIN_START,
        "win_end": WIN_END,
        "symptoms": {"type": "string", "maxLength": 2000},
        "root_cause": {"type": "string", "maxLength": 2000},
        "plan": {"type": "object"},
        "outcome": {"type": "object"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "source": {"type": "string", "description": "案例来源类型或来源说明"},
        "source_ref": {"type": "string", "description": "来源引用（链接/记录号/人工说明）"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "review_status": {
            "type": "string",
            "enum": ["pending", "approved", "rejected", "needs_revision"],
            "default": "pending",
        },
    },
    ["title", "scenario", "summary"],
)

REVIEW_CASE_SCHEMA: dict[str, Any] = _schema(
    {
        "case_id": {"type": "string", "pattern": r"^CASE-[0-9a-f]{8}$"},
        "review_status": {
            "type": "string",
            "enum": ["pending", "approved", "rejected", "needs_revision"],
        },
        "reviewer": {"type": "string", "maxLength": 80},
        "note": {"type": "string", "maxLength": 1000},
        "expected_version": {"type": "integer", "minimum": 1},
    },
    ["case_id", "review_status"],
)

QUERY_SPECTRUM_SCHEMA: dict[str, Any] = _schema(
    {
        "scenario": SCENARIO,
        "win_start": WIN_START,
        "win_end": WIN_END,
        "ap_id": AP_ID,
        "band_id": {
            "type": "string",
            "pattern": r"^band-\d+$",
            "description": "频段编号，如 band-0 ~ band-49；不传表示全部频段",
        },
    },
    ["scenario"],
)