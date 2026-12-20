# agent_v2/hypothesis.py —— V2 方向二：多假设核查工具（唐苗 · 后端核查工具）
# （原 hypothesis_verifier.py，已并入组长 agent_v2 骨架，作为第 8 个注册工具 run_registered_test）
#
# 背景：V1 的候选原因（main.build_candidates）是规则生成的一段文字 + confidence，
# 模型和用户都无法验证"某条候选原因到底成不成立"。V2 方案第 6 节要求：
#   * 每条假设包含：hypothesis_id、命题、支持证据、反证（或尚未找到反证的说明）、缺失信息、
#     test_id 与参数、检验适用范围、判据版本及修订关系；
#   * 支持 / 反驳条件由**已注册检验**定义（本文件写死的确定性口径），
#     模型只能建议检验方向，不能自行发明"下降 5% 就证明根因"这类决定性门槛；
#   * 检验状态由程序依据真实数据生成：pending / supported / refuted / inconclusive；
#   * supported 不等于因果确认；数据 / 检验能力不足时如实给 inconclusive。
#
# 设计边界：
#   * 检验/存储部分只依赖标准库，不在模块顶层 import main，避免循环导入；
#   * 取数由 main.py 负责（filter_rows 按场景/窗口/AP/UE 过滤），把 rows 交给 evaluate_test()；
#     run_registered_test() 作为工具函数时在函数体内延迟 import main 取数；
#   * 判据阈值全部沿用 docs/fault_definition.md 与 main.judge_ap 的既有口径，
#     不新增没有依据的阈值；新增阈值必须写进 criteria_version。
from __future__ import annotations

import statistics
import threading
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable

# 判据版本：任何阈值/判据改动都必须递增，并写进假设记录的 criteria_version
CRITERIA_VERSION = "hv-1.0"

# 与 main.MIN_HOUR_ROWS_PER_AP 同一口径：少于 5 条采样时均值不具统计意义 → inconclusive
MIN_SAMPLES = 5

# 外部核查建议的保留 test_id：没有已注册检验可验证的候选原因用它登记，
# 返回 inconclusive + verifiable=false，不参与已验证结论（方案 §6）。
EXTERNAL_TEST_ID = "external"

# 检验状态（顺序即状态机语义；pending 只出现在"已提出未检验"时）
STATUSES = ("pending", "supported", "refuted", "inconclusive")
_STATUS_CN = {"pending": "待检验", "supported": "支持", "refuted": "反驳", "inconclusive": "证据不足"}

# 回传给前端的指标白名单（精简，不带原始序列）
_METRIC_KEYS = ("sample_count", "rsrp_avg", "sinr_avg", "throughput_avg", "prb_avg",
                "packet_loss_avg", "latency_avg", "weak_ratio", "congestion_ratio",
                "sinr_low_share", "throughput_low_share")


# ====================== 一、数据聚合（确定性统计，缺失值保留 None） ======================
def _num(row: dict[str, Any], key: str) -> float | None:
    """安全取数值：空值 / 非数字返回 None（不补 0，避免把缺失当正常）。"""
    try:
        v = row.get(key)
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """把原始采样聚合成注册检验需要的确定量：均值 + 标签占比 + 越阈占比。"""
    n = len(rows)
    out: dict[str, Any] = {"sample_count": n}
    if n == 0:
        return out
    # 字段名 → 聚合键名（与 main.judge_ap 的既有简称保持一致：prb_avg / pkt→packet_loss_avg）
    field_keys = {"rsrp": "rsrp_avg", "sinr": "sinr_avg", "throughput": "throughput_avg",
                  "prb_usage": "prb_avg", "packet_loss": "packet_loss_avg", "latency": "latency_avg"}
    for f, key in field_keys.items():
        vals = [v for v in (_num(r, f) for r in rows) if v is not None]
        out[key] = round(statistics.fmean(vals), 3) if vals else None
    out["weak_ratio"] = round(sum(1 for r in rows if str(r.get("network_status")) == "weak_coverage") / n, 4)
    out["congestion_ratio"] = round(sum(1 for r in rows if str(r.get("network_status")) == "congestion") / n, 4)
    out["sinr_low_share"] = round(
        sum(1 for r in rows if (_num(r, "sinr") is not None and _num(r, "sinr") < 5)) / n, 4)
    out["throughput_low_share"] = round(
        sum(1 for r in rows if (_num(r, "throughput") is not None and _num(r, "throughput") < 50)) / n, 4)
    return out


# ====================== 二、证据与结论的小工具 ======================
def _ev(metric: str, value: Any, threshold: Any, relation: str, note: str) -> dict[str, Any]:
    """一条可核验的证据：指标 + 实测值 + 阈值 + 比较关系 + 说明。"""
    return {"metric": metric, "value": value, "threshold": threshold,
            "relation": relation, "note": note}


def _verdict(status: str, support: list[dict[str, Any]] | None = None,
             refute: list[dict[str, Any]] | None = None,
             missing: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "support_evidence": support or [],
            "refute_evidence": refute or [], "missing_info": missing or []}


# ====================== 三、注册检验（判据全部来自己有口径） ======================
# 每个 evaluator 接收 (summary, params)，返回 dict：status + support_evidence + refute_evidence + missing_info

def _eval_weak_coverage(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """弱覆盖检验。
    判据 hv-1.0（对齐 docs/fault_definition.md 网络维主判据 & judge_ap）：
      supported：弱覆盖标签占比 > 30%，或（RSRP均值 < -105 dBm 且 SINR均值 < 5 dB）
      refuted ：RSRP均值 >= -100 dBm 且 弱覆盖标签占比 <= 10%
      inconclusive：其余临界区
    """
    rsrp, sinr, weak = s.get("rsrp_avg"), s.get("sinr_avg"), s.get("weak_ratio") or 0.0
    if rsrp is None:
        return _verdict("inconclusive", missing=["缺少 RSRP 采样，无法判定弱覆盖"])
    support: list[dict[str, Any]] = []
    if weak > 0.30:
        support.append(_ev("weak_ratio", weak, 0.30, ">", "弱覆盖标签占比超过 30% 阈值"))
    if rsrp < -105 and sinr is not None and sinr < 5:
        support.append(_ev("rsrp_avg", rsrp, -105, "<", "RSRP 均值低于 -105 dBm 且 SINR 均值低于 5 dB"))
    if support:
        return _verdict("supported", support=support)
    if rsrp >= -100 and weak <= 0.10:
        refute = [
            _ev("rsrp_avg", rsrp, -100, ">=", "RSRP 均值不低于 -100 dBm，信号强度未达弱覆盖判据"),
            _ev("weak_ratio", weak, 0.10, "<=", "弱覆盖标签占比不高于 10%"),
        ]
        return _verdict("refuted", refute=refute)
    return _verdict("inconclusive", missing=["指标处于临界区（-105 ≤ RSRP < -100 或标签占比介于 10%~30%），无法判定弱覆盖是否成立"])


def _eval_congestion(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """容量拥塞检验。
    判据 hv-1.0（对齐 docs/fault_definition.md 网络维主判据 & judge_ap）：
      supported：拥塞标签占比 > 25%，或 PRB均值 > 90%
      refuted ：PRB均值 < 80% 且 拥塞标签占比 <= 5%
      inconclusive：其余临界区
    """
    prb, cong = s.get("prb_avg"), s.get("congestion_ratio") or 0.0
    if prb is None:
        return _verdict("inconclusive", missing=["缺少 PRB 采样，无法判定拥塞"])
    support: list[dict[str, Any]] = []
    if cong > 0.25:
        support.append(_ev("congestion_ratio", cong, 0.25, ">", "拥塞标签占比超过 25% 阈值"))
    if prb > 90:
        support.append(_ev("prb_avg", prb, 90, ">", "PRB 平均利用率超过 90% 阈值"))
    if support:
        return _verdict("supported", support=support)
    if prb < 80 and cong <= 0.05:
        refute = [
            _ev("prb_avg", prb, 80, "<", "PRB 均值明显低于 90% 阈值"),
            _ev("congestion_ratio", cong, 0.05, "<=", "拥塞标签占比不高于 5%"),
        ]
        return _verdict("refuted", refute=refute)
    return _verdict("inconclusive", missing=["PRB 或拥塞占比处于临界区（80% ≤ PRB ≤ 90% 或标签占比 5%~25%），无法判定拥塞是否成立"])


def _eval_interference(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """干扰主导检验：信号强度尚可但 SINR 明显偏低，且基本排除容量拥塞。
    判据 hv-1.0：
      supported：SINR均值 < 5 dB 且 RSRP均值 >= -100 dBm 且 PRB均值 <= 85%
      refuted ：SINR均值 >= 8 dB，或 RSRP均值 < -105 dBm（弱覆盖可解释低 SINR），
                 或 PRB均值 > 90%（拥塞可解释低 SINR）
      inconclusive：其余临界区
    """
    rsrp, sinr, prb = s.get("rsrp_avg"), s.get("sinr_avg"), s.get("prb_avg")
    if sinr is None or rsrp is None or prb is None:
        return _verdict("inconclusive", missing=["缺少 RSRP / SINR / PRB 采样，无法判定干扰主导"])
    if sinr < 5 and rsrp >= -100 and prb <= 85:
        support = [
            _ev("sinr_avg", sinr, 5, "<", "SINR 均值低于 5 dB"),
            _ev("rsrp_avg", rsrp, -100, ">=", "RSRP 均值不低于 -100 dBm，信号强度尚可"),
            _ev("prb_avg", prb, 85, "<=", "PRB 均值不高于 85%，基本排除容量拥塞"),
        ]
        return _verdict("supported", support=support)
    refute: list[dict[str, Any]] = []
    if sinr >= 8:
        refute.append(_ev("sinr_avg", sinr, 8, ">=", "SINR 均值不低于 8 dB，干扰证据不足"))
    if rsrp < -105:
        refute.append(_ev("rsrp_avg", rsrp, -105, "<", "RSRP 均值低于 -105 dBm，低 SINR 更可能由弱覆盖解释"))
    if prb > 90:
        refute.append(_ev("prb_avg", prb, 90, ">", "PRB 均值超过 90%，低 SINR 更可能由容量拥塞解释"))
    if refute:
        return _verdict("refuted", refute=refute)
    return _verdict("inconclusive", missing=["指标处于临界区（如 SINR 5~8 dB），无法判定是否为干扰主导"])


def _eval_throughput(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """吞吐不足检验（对齐 judge_ap 的吞吐阈值 50 Mbps）。
    判据 hv-1.0：
      supported：吞吐均值 < 50 Mbps
      refuted ：吞吐均值 >= 60 Mbps
      inconclusive：50 ~ 60 Mbps 临界区
    """
    thr = s.get("throughput_avg")
    if thr is None:
        return _verdict("inconclusive", missing=["缺少吞吐采样，无法判定吞吐是否不足"])
    if thr < 50:
        return _verdict("supported", support=[_ev("throughput_avg", thr, 50, "<", "吞吐均值低于 50 Mbps 阈值")])
    if thr >= 60:
        return _verdict("refuted", refute=[_ev("throughput_avg", thr, 60, ">=", "吞吐均值不低于 60 Mbps，吞吐表现正常")])
    return _verdict("inconclusive", missing=["吞吐均值处于 50~60 Mbps 临界区，无法判定吞吐是否不足"])


def _eval_packet_loss(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """丢包异常检验（对齐 judge_ap 的 packet_loss 阈值 5%）。
    判据 hv-1.0：
      supported：丢包均值 > 5%
      refuted ：丢包均值 <= 3%
      inconclusive：3% ~ 5% 临界区
    """
    pkt = s.get("packet_loss_avg")
    if pkt is None:
        return _verdict("inconclusive", missing=["缺少丢包采样，无法判定丢包是否异常"])
    if pkt > 5:
        return _verdict("supported", support=[_ev("packet_loss_avg", pkt, 5, ">", "丢包均值超过 5% 阈值")])
    if pkt <= 3:
        return _verdict("refuted", refute=[_ev("packet_loss_avg", pkt, 3, "<=", "丢包均值不高于 3%，丢包表现正常")])
    return _verdict("inconclusive", missing=["丢包均值处于 3%~5% 临界区，无法判定丢包是否异常"])


def _eval_edge_user(s: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """边缘弱用户检验（只适用于指定 UE；对齐 judge_ap 的"边缘弱用户"口径）。
    判据 hv-1.0：
      supported：吞吐均值 < 50 Mbps 且 RSRP均值 < -100 dBm
      refuted ：吞吐均值 >= 60 Mbps 或 RSRP均值 >= -95 dBm
      inconclusive：其余临界区；未指定 user_id 时 inconclusive
    """
    if not params.get("user_id"):
        return _verdict("inconclusive", missing=["未指定 user_id：本检验只适用于具体用户（UE）"])
    rsrp, thr = s.get("rsrp_avg"), s.get("throughput_avg")
    if rsrp is None or thr is None:
        return _verdict("inconclusive", missing=["缺少该用户的 RSRP / 吞吐采样，无法判定"])
    if thr < 50 and rsrp < -100:
        support = [
            _ev("throughput_avg", thr, 50, "<", "该用户吞吐均值低于 50 Mbps"),
            _ev("rsrp_avg", rsrp, -100, "<", "该用户 RSRP 均值低于 -100 dBm（覆盖边缘特征）"),
        ]
        return _verdict("supported", support=support)
    refute: list[dict[str, Any]] = []
    if thr >= 60:
        refute.append(_ev("throughput_avg", thr, 60, ">=", "该用户吞吐均值不低于 60 Mbps，体验正常"))
    if rsrp >= -95:
        refute.append(_ev("rsrp_avg", rsrp, -95, ">=", "该用户 RSRP 均值不低于 -95 dBm，不处于覆盖边缘"))
    if refute:
        return _verdict("refuted", refute=refute)
    return _verdict("inconclusive", missing=["该用户吞吐 / RSRP 处于临界区，无法判定是否为边缘弱用户"])


@dataclass(frozen=True)
class RegisteredTest:
    """一份注册检验的元数据 + 判据函数。模型只能引用 test_id，不能改判据。"""
    test_id: str
    name: str
    claim: str                 # 该检验针对的命题（给模型/前端展示）
    object_type: str           # any=任意对象 / ap=AP / user=必须指定 UE
    scope: str                 # 适用范围
    criteria_version: str
    criteria_text: str         # 判据文字说明（给工具说明/前端）
    evaluator: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]


# 注册表：字典顺序即清单展示顺序
TEST_REGISTRY: dict[str, RegisteredTest] = {
    "weak_coverage": RegisteredTest(
        test_id="weak_coverage", name="弱覆盖检验",
        claim="该对象存在弱覆盖（RSRP 过低为主要原因）",
        object_type="any", scope="AP 级或整网窗口；需窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: 弱覆盖标签占比>30% 或 (RSRP均值<-105dBm 且 SINR均值<5dB)；refute: RSRP均值≥-100dBm 且 弱覆盖占比≤10%",
        evaluator=_eval_weak_coverage),
    "congestion": RegisteredTest(
        test_id="congestion", name="容量拥塞检验",
        claim="该对象存在容量拥塞（PRB 过高 / 拥塞标签占比高）",
        object_type="any", scope="AP 级或整网窗口；需窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: 拥塞标签占比>25% 或 PRB均值>90%；refute: PRB均值<80% 且 拥塞占比≤5%",
        evaluator=_eval_congestion),
    "interference": RegisteredTest(
        test_id="interference", name="干扰主导检验",
        claim="该对象异常主要由强干扰主导（信号尚可但 SINR 低，且非拥塞）",
        object_type="any", scope="AP 级或整网窗口；需窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: SINR均值<5dB 且 RSRP均值≥-100dBm 且 PRB均值≤85%；refute: SINR均值≥8dB 或 RSRP均值<-105dBm 或 PRB均值>90%",
        evaluator=_eval_interference),
    "low_throughput": RegisteredTest(
        test_id="low_throughput", name="吞吐不足检验",
        claim="该对象吞吐偏低（均值低于 50 Mbps）",
        object_type="any", scope="AP 级、UE 级或整网窗口；需窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: 吞吐均值<50Mbps；refute: 吞吐均值≥60Mbps",
        evaluator=_eval_throughput),
    "high_packet_loss": RegisteredTest(
        test_id="high_packet_loss", name="丢包异常检验",
        claim="该对象丢包偏高（均值超过 5%）",
        object_type="any", scope="AP 级、UE 级或整网窗口；需窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: 丢包均值>5%；refute: 丢包均值≤3%",
        evaluator=_eval_packet_loss),
    "edge_user": RegisteredTest(
        test_id="edge_user", name="边缘弱用户检验",
        claim="该用户处于覆盖边缘（吞吐低且 RSRP 低）",
        object_type="user", scope="仅适用于指定用户（UE）；需该用户窗口内 ≥5 条有效采样",
        criteria_version=CRITERIA_VERSION,
        criteria_text="support: 吞吐均值<50Mbps 且 RSRP均值<-100dBm；refute: 吞吐均值≥60Mbps 或 RSRP均值≥-95dBm",
        evaluator=_eval_edge_user),
}


def test_ids() -> list[str]:
    """已注册检验编号列表（tool_registry 的 enum 用）。"""
    return list(TEST_REGISTRY.keys())


def selectable_test_ids() -> list[str]:
    """工具 schema 可选的 test_id：6 条注册检验 + external（外部核查建议）。"""
    return test_ids() + [EXTERNAL_TEST_ID]


def tests_brief() -> str:
    """给工具说明用的一行清单：test_id=名称。"""
    return "；".join(f"{t.test_id}={t.name}" for t in TEST_REGISTRY.values())


def available_tests() -> list[dict[str, Any]]:
    """可供前端 / 接口展示的检验清单（不含函数对象）。"""
    return [{"test_id": t.test_id, "name": t.name, "claim": t.claim,
             "object_type": t.object_type, "scope": t.scope,
             "criteria_version": t.criteria_version, "criteria": t.criteria_text}
            for t in TEST_REGISTRY.values()]


# ====================== 四、单条假设检验入口（纯函数，供 runner 调用） ======================
def evaluate_test(test_id: str, rows: list[dict[str, Any]],
                  params: dict[str, Any] | None = None) -> dict[str, Any]:
    """对一条假设执行注册检验，返回四态之一 + 支持/反驳证据 + 缺失信息。

    状态只由程序按注册判据和真实 rows 计算，不接受模型传入的 status/阈值。
    """
    params = dict(params or {})
    # 方案 §6：没有可执行工具的解释保留为"外部核查建议"，标为当前不可检验，
    # 不进入已验证结论；它不是 supported/refuted，只记录命题与缺失能力说明。
    if test_id == EXTERNAL_TEST_ID:
        return {"test_id": EXTERNAL_TEST_ID, "test_name": "外部核查建议", "status": "inconclusive",
                "support_evidence": [], "refute_evidence": [],
                "missing_info": ["当前没有已注册检验可验证该解释：作为外部核查建议保留，不参与已验证结论"],
                "metrics": {}, "scope": "外部核查建议（当前不可检验）",
                "criteria_version": CRITERIA_VERSION, "claim": None, "verifiable": False}
    test = TEST_REGISTRY.get(test_id)
    if test is None:
        return {"test_id": test_id, "test_name": None, "status": "inconclusive",
                "support_evidence": [], "refute_evidence": [],
                "missing_info": [f"未注册的检验：{test_id!r}；可选：{', '.join(test_ids())}"],
                "metrics": {}, "scope": None, "criteria_version": CRITERIA_VERSION,
                "claim": None, "verifiable": False}
    base = {"test_id": test.test_id, "test_name": test.name, "claim": test.claim,
            "criteria_version": test.criteria_version, "scope": test.scope}
    # 对象适用性检查：edge_user 必须有 user_id
    if test.object_type == "user" and not params.get("user_id"):
        return {**base, "status": "inconclusive", "support_evidence": [], "refute_evidence": [],
                "missing_info": ["未指定 user_id：该检验只适用于具体用户（UE）"], "metrics": {}}
    summary = summarize_rows(rows)
    if summary["sample_count"] < MIN_SAMPLES:
        return {**base, "status": "inconclusive", "support_evidence": [], "refute_evidence": [],
                "missing_info": [f"有效采样仅 {summary['sample_count']} 条（少于 {MIN_SAMPLES} 条），均值不具统计意义"],
                "metrics": summary}
    verdict = test.evaluator(summary, params)
    return {**base, "status": verdict["status"],
            "support_evidence": verdict["support_evidence"],
            "refute_evidence": verdict["refute_evidence"],
            "missing_info": verdict["missing_info"],
            "metrics": {k: summary.get(k) for k in _METRIC_KEYS if k in summary}}


def format_reply(verdict: dict[str, Any]) -> str:
    """把检验结论拼成给模型 / 前端看的一句话（所有数字来自 verdict，不另算）。"""
    status = str(verdict.get("status") or "inconclusive")
    name = verdict.get("test_name") or verdict.get("test_id")
    parts = [f"假设检验「{name}」：{status}（{_STATUS_CN.get(status, status)}）"]

    def _fmt(items: list[dict[str, Any]]) -> str:
        out = []
        for e in items:
            rel = e.get("relation")
            thr = e.get("threshold")
            val = e.get("value")
            cmp_txt = f"（判据 {rel} {thr}）" if rel is not None and thr is not None else ""
            out.append(f"{e.get('metric')}={val}{cmp_txt}：{e.get('note')}")
        return "；".join(out)

    sup, ref, miss = verdict.get("support_evidence") or [], verdict.get("refute_evidence") or [], verdict.get("missing_info") or []
    if sup:
        parts.append("支持证据：" + _fmt(sup))
    if ref:
        parts.append("反驳证据：" + _fmt(ref))
    if miss:
        parts.append("说明：" + "；".join(miss))
    return "。".join(parts) + "。"


# ====================== 五、多假设记录（状态由程序算，历史不可改） ======================
@dataclass
class HypothesisRecord:
    """一条假设的完整档案（字段对应 V2 方案第 6 节）。"""
    hypothesis_id: str
    statement: str                  # 命题（候选原因）
    test_id: str                    # 用哪条注册检验
    params: dict[str, Any]          # 检验参数（ap_id / user_id 等）
    object: str | None              # 分析对象：AP-01 / UE-03 / 整网
    window: dict[str, Any] | None   # 时间范围
    status: str = "pending"         # pending / supported / refuted / inconclusive
    test_name: str | None = None    # 检验中文名（展示用）
    support_evidence: list[dict[str, Any]] = field(default_factory=list)
    refute_evidence: list[dict[str, Any]] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    scope: str | None = None        # 检验适用范围
    criteria_version: str = CRITERIA_VERSION
    verifiable: bool = True         # False=没有已注册检验可验证（外部核查建议）
    evidence_id: str | None = None  # 本次核查结果在证据链中的编号（由编排器回填）
    created_at: float = field(default_factory=time.time)
    supersedes_id: str | None = None   # 本记录修订了哪条旧假设
    superseded_by: str | None = None   # 旧假设被哪条新记录取代
    events: list[dict[str, Any]] = field(default_factory=list)  # 检验事件（只追加）

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "statement": self.statement,
            "test_id": self.test_id,
            "test_name": self.test_name,
            "params": self.params,
            "object": self.object,
            "window": self.window,
            "status": self.status,
            "support_evidence": self.support_evidence,
            "refute_evidence": self.refute_evidence,
            "missing_info": self.missing_info,
            "metrics": self.metrics,
            "scope": self.scope,
            "criteria_version": self.criteria_version,
            "verifiable": self.verifiable,
            "evidence_id": self.evidence_id,
            "created_at": self.created_at,
            "supersedes_id": self.supersedes_id,
            "superseded_by": self.superseded_by,
            "events": self.events,
        }


class HypothesisStore:
    """一次分析运行内的多假设记录容器：线程安全；检验事件与证据历史只追加不改写。"""

    def __init__(self, run_id: str | None = None) -> None:
        self.run_id: str = run_id or f"hyp-{uuid.uuid4().hex[:12]}"
        self._records: dict[str, HypothesisRecord] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def propose(self, statement: str, test_id: str, params: dict[str, Any] | None = None,
                obj: str | None = None, window: dict[str, Any] | None = None) -> HypothesisRecord:
        """登记一条待检验假设（status=pending）；test_id 未注册时保持 pending，verify 会判 inconclusive。"""
        test = TEST_REGISTRY.get(test_id)
        rec = HypothesisRecord(
            hypothesis_id=f"h-{uuid.uuid4().hex[:8]}",
            statement=str(statement or "").strip(),
            test_id=test_id,
            params=dict(params or {}),
            object=obj,
            window=window,
            test_name=test.name if test else None,
            scope=test.scope if test else None,
            criteria_version=test.criteria_version if test else CRITERIA_VERSION,
        )
        with self._lock:
            self._records[rec.hypothesis_id] = rec
            self._order.append(rec.hypothesis_id)
        return rec

    def get(self, hypothesis_id: str) -> HypothesisRecord:
        return self._records[hypothesis_id]

    def verify(self, hypothesis_id: str, rows: list[dict[str, Any]]) -> HypothesisRecord:
        """执行检验并把结论写回记录；每次检验追加一条不可变事件。"""
        with self._lock:
            rec = self._records[hypothesis_id]
        verdict = evaluate_test(rec.test_id, rows, rec.params)
        with self._lock:
            rec.status = verdict["status"]
            rec.test_name = verdict.get("test_name") or rec.test_name
            rec.support_evidence = verdict["support_evidence"]
            rec.refute_evidence = verdict["refute_evidence"]
            rec.missing_info = verdict["missing_info"]
            rec.metrics = verdict.get("metrics") or {}
            rec.scope = verdict.get("scope") or rec.scope
            rec.criteria_version = verdict.get("criteria_version") or rec.criteria_version
            rec.verifiable = bool(verdict.get("verifiable", True))
            rec.events.append({
                "event": "verification",
                "at": time.time(),
                "status": rec.status,
                "support_count": len(rec.support_evidence),
                "refute_count": len(rec.refute_evidence),
                "summary": format_reply(verdict),
            })
            return rec

    def revise(self, hypothesis_id: str, statement: str | None = None,
               test_id: str | None = None, params: dict[str, Any] | None = None,
               obj: str | None = None, window: dict[str, Any] | None = None) -> HypothesisRecord:
        """修订假设：新建一条记录并让旧记录 superseded_by 指向新记录（旧记录本身不改）。"""
        with self._lock:
            old = self._records[hypothesis_id]
            if old.superseded_by:
                raise ValueError(
                    f"假设 {hypothesis_id} 已被 {old.superseded_by} 取代，请基于最新版本修订")
            new_id = f"h-{uuid.uuid4().hex[:8]}"
            new_test = TEST_REGISTRY.get(test_id or old.test_id)
            new = HypothesisRecord(
                hypothesis_id=new_id,
                statement=(statement if statement is not None else old.statement),
                test_id=(test_id or old.test_id),
                params=(dict(params) if params is not None else dict(old.params)),
                object=(obj if obj is not None else old.object),
                window=(dict(window) if window is not None else old.window),
                test_name=new_test.name if new_test else old.test_name,
                scope=new_test.scope if new_test else old.scope,
                criteria_version=new_test.criteria_version if new_test else old.criteria_version,
                supersedes_id=hypothesis_id,
            )
            old.superseded_by = new_id
            self._records[new_id] = new
            self._order.append(new_id)
            return new

    def attach_evidence(self, hypothesis_id: str, evidence_id: str) -> None:
        """把工具执行生成的证据编号绑定到该假设及其最近一次检验事件。"""
        with self._lock:
            rec = self._records.get(hypothesis_id)
            if rec is None:
                return
            rec.evidence_id = evidence_id
            for ev in reversed(rec.events):
                if ev.get("event") == "verification":
                    ev["evidence_id"] = evidence_id
                    break

    def all(self) -> list[HypothesisRecord]:
        with self._lock:
            return [self._records[i] for i in self._order]

    def snapshots(self) -> list[dict[str, Any]]:
        """给前端的可序列化快照（当前展示状态由程序按事件计算好的 status）。"""
        return [r.to_dict() for r in self.all()]

    def summary(self) -> dict[str, Any]:
        """按状态统计假设集合（含不可检验的外部核查建议数）。"""
        records = self.snapshots()
        by_status = {s: 0 for s in STATUSES}
        for r in records:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        return {
            "run_id": self.run_id,
            "total": len(records),
            "by_status": by_status,
            "external_suggestions": sum(1 for r in records if not r.get("verifiable", True)),
        }

    def to_dict(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "records": self.snapshots()}


# 编排运行级假设容器：DynamicOrchestrator.run() 设置，工具调用结束后重置。
# 直接调用 run_registered_test（未经过编排器）时为 None，工具会退回到一次性容器。
_CURRENT_STORE: ContextVar["HypothesisStore | None"] = ContextVar("nettune_hypothesis_store", default=None)


def set_current_store(store: HypothesisStore):
    return _CURRENT_STORE.set(store)


def reset_current_store(token) -> None:
    _CURRENT_STORE.reset(token)


def get_current_store() -> HypothesisStore | None:
    return _CURRENT_STORE.get()


# ====================== 六、注册工具入口（agent_v2 第 8 个工具） ======================
def run_registered_test(
    scenario: str,
    win_start: str | None = None,
    win_end: str | None = None,
    test_id: str = "",
    ap_id: str | None = None,
    user_id: str | None = None,
    statement: str | None = None,
    hypothesis_id: str | None = None,
) -> dict[str, Any]:
    """多假设核查工具：复用 main.filter_rows 取该窗口/对象的真实采样，
    按注册判据算出四态（supported/refuted/inconclusive），不采信模型自填结论。

    三种用法（同一轮编排内共用编排器持有的 HypothesisStore，历史只追加不改写）：
      1) 新核查：不传 hypothesis_id → 新建一条假设并检验；
      2) 修订：传已有 hypothesis_id → 新建修订版（supersedes_id 指向旧记录），
         用修正后的 test_id / statement / 对象重新检验，旧记录与检验事件保留；
      3) 外部核查建议：test_id="external" → 无注册检验可验证的候选原因，
         记录为 inconclusive + verifiable=false，不参与已验证结论。

    延迟 import main：agent_v2 由 main 导入，顶层互相 import 会循环。
    """
    import main as _main  # 延迟导入，调用时 main 已加载完成

    ws = win_start or _main.TOOL_WINDOW_START
    we = win_end or _main.TOOL_WINDOW_END
    ap_filter = (_main._normalize_ap(ap_id) or None) if ap_id else None
    user_filter = (_main._normalize_ue(user_id) or None) if user_id else None

    # 编排运行级容器（由 DynamicOrchestrator.run 设置）；直接调用工具时退回一次性容器。
    store = get_current_store()
    if store is None:
        store = HypothesisStore()

    effective_test = str(test_id or "")
    # 与 P1/P2 工具保持同一窗口口径；轻量单测里的 fake main 没有范围方法时降级为默认范围。
    range_fn = getattr(_main, "_network_data_range", None)
    clip_fn = getattr(_main, "_window_against_range", None)
    if callable(range_fn):
        data_range = range_fn()
    else:
        data_range = {"start": getattr(_main, "TOOL_WINDOW_START", ws),
                      "end": getattr(_main, "TOOL_WINDOW_END", we)}
    if callable(clip_fn):
        eff_start, eff_end, clipped, outside = clip_fn(ws, we, data_range)
    else:
        eff_start, eff_end, clipped, outside = ws, we, False, False
    notices: list[str] = []
    if outside:
        notices.append(f"窗口超出网络数据支持范围 {data_range['start']} ~ {data_range['end']}")
    elif clipped:
        notices.append(f"窗口已裁剪为 {eff_start} ~ {eff_end}")
    if effective_test == EXTERNAL_TEST_ID:
        rows: list[dict[str, Any]] = []
        data_status = "not_applicable"
    else:
        rows = [] if outside else _main.filter_rows(
            scenario, eff_start, eff_end, ap_filter, user_filter)
        data_status = "ok" if rows else "no_data"

    obj = user_filter or ap_filter or "整网"
    window = {"start": ws, "end": we}
    action = "check"
    if hypothesis_id:
        # 修订：旧记录必须存在于本轮假设集合中；已被取代的旧版本不允许再改，提示用最新版本。
        try:
            old = store.get(hypothesis_id)
        except KeyError as exc:
            raise ValueError(
                f"未找到假设：{hypothesis_id}；请使用此前 run_registered_test 返回的 hypothesis_id"
            ) from exc
        rec = store.revise(
            hypothesis_id,
            statement=statement,
            test_id=effective_test or old.test_id,
            params={"ap_id": ap_filter, "user_id": user_filter},
            obj=obj if (user_filter or ap_filter) else old.object,
            window=window,
        )
        action = "revise"
    else:
        if effective_test == EXTERNAL_TEST_ID:
            action = "external"
        rec = store.propose(
            statement or (
                "外部核查建议：该候选原因暂无已注册检验"
                if effective_test == EXTERNAL_TEST_ID
                else f"按「{effective_test}」检验该对象是否成立"
            ),
            effective_test,
            params={"ap_id": ap_filter, "user_id": user_filter},
            obj=obj,
            window=window,
        )

    store.verify(rec.hypothesis_id, rows)
    hypothesis = store.get(rec.hypothesis_id).to_dict()
    reply = format_reply(hypothesis)
    if action == "revise":
        reply = (f"已修订假设：{hypothesis_id} → {rec.hypothesis_id}"
                 f"（旧记录与检验历史保留）。\n") + reply
    return {
        "reply": reply,
        "intent": "run_registered_test",
        "action": action,
        "hypothesis": hypothesis,
        "query_ref": {"scenario": scenario, "ap_id": ap_filter, "user_id": user_filter,
                      "start_time": ws, "end_time": we},
        "effective_window": None if outside else {"start": eff_start, "end": eff_end},
        "data_range": data_range,
        "data_status": data_status,
        "range_notice": "；".join(notices),
    }