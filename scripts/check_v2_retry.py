"""固定首稿故意写错 RSRP。默认离线修正，--llm 才调用真实模型修正一次。"""
import sys
from pathlib import Path
import os
import re


def main():
    os.environ["NETTUNE_ENABLE_LLM"] = "0"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agent_v2.orchestrator import DynamicOrchestrator
    from agent_v2.registry import create_default_registry
    live = "--llm" in sys.argv
    registry = create_default_registry()
    if live:
        from agent_v2.llm_planner import create_llm_planner
        revise = create_llm_planner()
    ctx = {"win_start": "2026-01-03 09:00:00", "win_end": "2026-01-03 10:00:00"}

    def planner(payload):
        if payload["step"] == 1:
            return {"type": "tool_call", "tool": "query_kpi", "arguments": {"scenario": "校园", **ctx}}
        if payload["step"] == 2:
            return {"type": "final", "answer": "RSRP均值999dBm，依据 E001 。"}
        if live:
            return revise(payload)
        reply = payload["evidence"][0]["data"]["reply"]
        value = re.search(r"RSRP均值([+-]?[0-9.]+)dBm", reply).group(1)
        return {"type": "final", "answer": f"RSRP均值{value}dBm，依据 E001 。"}

    result = DynamicOrchestrator(registry, planner, allowed_tools=["query_kpi"], retry_once=True,
                                 max_steps=3).run("仅回答校园 RSRP 均值，使用原始精度和单位，句末标注证据。", ctx)
    check = result.get("answer_validation") or {}
    ok = (result["status"] == "success" and result["retry_count"] == result["tool_calls"] == 1
          and result["initial_violations"] and check.get("ok")
          and check["metrics"]["status"] == check["window"]["status"] == "passed")
    print("修订方式", "真实模型" if live else "固定规则")
    for key in ("status", "tool_calls", "retry_count", "initial_violations", "answer", "error"):
        print(key, result.get(key))
    print("[通过] 已纠正错误数值" if ok else f"[失败] {check}")
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
