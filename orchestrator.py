# orchestrator.py —— V2 受控编排器（唐苗 · 核心模块）
# 这是回应"AI 结合深度不够"的关键：把 V1 的"一次性分类、固定路径"升级为
# "决策—执行—反馈"循环——模型每一步都看得到真实工具结果，再决定下一步调哪个工具、
# 继续追问（clarify）还是收尾（finish）。
#
# 受控原则（不盲目上 Agent 框架）：
#   * 模型只做"决策与表达"：选工具、填参、推理、写结论；算数全部由确定性工具完成；
#   * 程序掌握控制权：工具白名单、最多 4 次调用、每步登记证据、异常可降级；
#   * LLM 不可用且尚未取得任何证据时返回 degraded，由 main.py 回退 V1 单工具，演示不掉链。
from __future__ import annotations

from typing import Any

import llm_agent
from evidence_store import EvidenceStore, build_evidence_meta
from tool_registry import ToolContext, ToolRegistry

# 首版工具调用次数上限（方案约定：最多 4 次，防止失控循环与成本膨胀）
DEFAULT_MAX_TOOL_CALLS = 4

ORCH_SYSTEM_PROMPT = """你是无线网络智能分析平台的受控编排器。你要根据用户问题和已收集的真实证据，逐步决定下一步动作。只输出一个 JSON，不要输出任何其他文字：
{"thought": "你对当前情况的简短推理", "action": "call_tool | finish | clarify", "tool": "工具名", "args": {}, "answer": "最终回答", "clarify_question": "需要向用户确认的问题"}
规则：
1. action=call_tool 时，tool 必须从给定工具清单中选择，args 按该工具的参数填写；不要调用清单外的工具。
2. 你只负责决策、推理和表达，所有数值计算由工具完成；禁止编造未在证据中出现的数据。
3. 工具返回 no_data 或证据不足时，可换工具/换对象继续核查，不要把"无数据"当成"正常"。
4. 出现关键信息缺失（如未说明是哪个 AP/用户）且无法从上下文判断时，用 clarify 并在 clarify_question 写明要确认什么。
5. 证据已足以回答问题时用 finish，并在 answer 中给出完整、有依据的结论（含关键证据与建议）。
6. 输出必须是合法 JSON，不要带 Markdown 代码块标记。
7. 排查异常原因时：可先用 fault_diagnosis 取得候选原因，再用 run_registered_test 逐条核查候选原因是否成立；假设的检验状态以工具返回的 status（supported/refuted/inconclusive）为准，禁止自己编造阈值或替工具下结论。"""


class Orchestrator:
    """受控编排器：无状态逻辑 + 每次运行独立的 EvidenceStore。"""

    def __init__(self, registry: ToolRegistry, max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS) -> None:
        self.registry = registry
        self.max_tool_calls = max_tool_calls

    # ---------- 内部：组装每一步发给模型的用户消息 ----------
    def _build_user_message(self, message: str, evidence: EvidenceStore) -> str:
        parts = [
            f"【用户问题】{message}",
            f"【可用工具】\n{self.registry.catalog_text()}",
            f"【已用工具调用次数】{evidence.count()} / {self.max_tool_calls}",
        ]
        brief = evidence.to_brief_text()
        parts.append(f"【已收集证据】\n{brief}" if brief else "【已收集证据】暂无，这是第一步。")
        parts.append("请根据以上信息输出下一步的 JSON。")
        return "\n".join(parts)

    # ---------- 内部：调一次模型并容错解析 ----------
    def _decide(self, message: str, evidence: EvidenceStore) -> dict[str, Any] | None:
        try:
            raw = llm_agent.call_llm_chat(
                ORCH_SYSTEM_PROMPT, self._build_user_message(message, evidence), temperature=0)
            return llm_agent.parse_unified_response(raw)
        except Exception:  # noqa: BLE001 - 决策失败由上层统一走降级/收尾
            return None

    # ---------- 内部：达到调用上限或模型不可用时，基于证据强制收尾 ----------
    def _force_finish(self, message: str, evidence: EvidenceStore, reason: str) -> dict[str, Any]:
        # 先尝试让模型基于现有证据写结论；失败则用证据摘要兜底，保证一定有回答。
        if evidence.count() > 0:
            try:
                raw = llm_agent.call_llm_chat(
                    ORCH_SYSTEM_PROMPT,
                    f"【用户问题】{message}\n【已收集证据】\n{evidence.to_brief_text()}\n"
                    f"工具调用已达上限，请直接输出 action=finish 的 JSON，并在 answer 给出基于证据的最终结论。",
                    temperature=0.2)
                obj = llm_agent.parse_unified_response(raw)
                if obj and obj.get("answer"):
                    return self._result(evidence, "finished", obj["answer"], reason)
            except Exception:  # noqa: BLE001
                pass
            fallback = "；".join(r.summary for r in evidence.all())
            answer = f"基于已执行的 {evidence.count()} 步核查：{fallback}"
        else:
            answer = "暂时无法完成分析，请稍后重试或补充具体对象。"
        return self._result(evidence, "finished", answer, reason)

    # ---------- 内部：统一结果结构 ----------
    @staticmethod
    def _result(evidence: EvidenceStore, status: str, answer: str,
                degrade_reason: str | None = None, clarify_question: str | None = None) -> dict[str, Any]:
        return {
            "run_id": evidence.run_id,
            "status": status,                 # finished / clarify / degraded
            "answer": answer,
            "clarify_question": clarify_question,
            "evidence": evidence.snapshots(),
            "tool_calls": evidence.count(),
            "degrade_reason": degrade_reason,
        }

    # ---------- 主入口 ----------
    def run(self, message: str, context: ToolContext) -> dict[str, Any]:
        # 前置判断：没有可用 LLM 且无法做任何模型决策时，直接交给 main 回退 V1。
        if not llm_agent.LLM_API_KEY:
            return {"run_id": None, "status": "degraded", "answer": "",
                    "clarify_question": None, "evidence": [], "tool_calls": 0,
                    "degrade_reason": "未配置 LLM_API_KEY，编排器无法进行模型决策"}

        evidence = EvidenceStore()
        used_calls = 0

        while used_calls < self.max_tool_calls:
            decision = self._decide(message, evidence)
            if not isinstance(decision, dict):
                # 模型决策失败：已有证据则强制收尾，否则判定降级回 V1。
                if evidence.count() > 0:
                    return self._force_finish(message, evidence, "模型决策失败，已基于现有证据收尾")
                return {**self._result(evidence, "degraded", "", "模型决策失败，回退单工具路径")}

            action = decision.get("action")
            thought = str(decision.get("thought") or "").strip()

            if action == "clarify":
                q = str(decision.get("clarify_question") or "请补充具体的 AP 或用户信息。")
                return self._result(evidence, "clarify", "", clarify_question=q)

            if action == "finish":
                answer = str(decision.get("answer") or "").strip()
                if answer:
                    return self._result(evidence, "finished", answer)
                # 空 answer 的 finish 视为无效，继续尝试；若已到上限则强制收尾
                if used_calls >= self.max_tool_calls - 1:
                    return self._force_finish(message, evidence, "模型未给出有效结论，已按证据收尾")

            if action == "call_tool":
                tool_name = decision.get("tool")
                args = decision.get("args") if isinstance(decision.get("args"), dict) else {}
                # 工具名非法：不消耗有效次数信任，登记一次失败证据并继续；持续非法则靠上限收尾
                if not isinstance(tool_name, str) or not self.registry.contains(tool_name):
                    evidence.add(str(tool_name or "unknown"), args, "failed",
                                 f"模型请求了不存在的工具：{tool_name!r}")
                    used_calls += 1
                    continue
                invocation = self.registry.invoke(tool_name, args, context)
                # 登记统一标识五字段（对象/窗口/指标/单位/口径），口径标注来源工具
                ev_meta = build_evidence_meta(context, args, caliber=tool_name)
                evidence.add(tool_name, args, invocation["status"],
                             invocation["summary"], invocation["data_ref"],
                             object=ev_meta["object"], window=ev_meta["window"],
                             metric=ev_meta["metric"], unit=ev_meta["unit"],
                             caliber=ev_meta["caliber"])
                used_calls += 1
                continue

            # 未知 action：登记并继续，最终由上限兜底，避免死循环
            evidence.add("unknown", {}, "failed", f"模型返回了未知 action：{action!r}")
            used_calls += 1

        # 达到工具调用上限仍未显式 finish
        return self._force_finish(message, evidence, "已达工具调用次数上限，按现有证据收尾")
