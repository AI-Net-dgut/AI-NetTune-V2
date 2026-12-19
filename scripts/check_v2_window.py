"""本地真实工具联测。使用固定决策，关闭 V1 研判中的模型调用。"""
import os
import sys
from pathlib import Path


def main():
    os.environ["NETTUNE_ENABLE_LLM"] = "0"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agent_v2.registry import create_default_registry
    from agent_v2.orchestrator import DynamicOrchestrator
    registry = create_default_registry()
    cases = [
        ("同窗", "2026-01-03 09:00:00", "2026-01-03 10:00:00", "success"),
        ("部分越界", "2026-01-07 23:00:00", "2026-01-08 01:00:00", "validation_failed"),
        ("全部越界", "2026-01-20 09:00:00", "2026-01-20 10:00:00", "validation_failed"),
    ]
    failures = 0
    for label, start, end, target in cases:
        ctx = {"win_start": start, "win_end": end}
        actions = [{"type": "tool_call", "tool": name, "arguments": {"scenario": "校园", **ctx}}
                   for name in ("query_kpi", "fault_diagnosis")]
        actions.append({"type": "final", "answer": "两个工具覆盖完整请求时段，依据 E001 和 E002 。"})
        decisions = iter(actions)
        agent = DynamicOrchestrator(registry, lambda payload: next(decisions))
        result = agent.run("核对校园网络同一时段的数据", context=ctx)
        check = result.get("answer_validation") or {}
        w = check.get("window") or {}
        rows = w.get("checks") or []
        good = (result["status"] == target and len(rows) == 2
                and rows[0]["status"] == "matched"
                and rows[1]["status"] == ("matched" if target == "success" else "failed")
                and all(x["result"]["status"] == "success" for x in result["steps"]))
        if label == "部分越界":
            good = good and bool(rows[1].get("intersection"))
        if label == "全部越界":
            good = good and "超出" in str(w.get("violations", []))
        print("[通过]" if good else "[失败]", label, result["status"], w.get("violations"))
        if not good:
            failures += 1
            print(result.get("error"), check, [s.get("result", {}).get("error") for s in result["steps"]])
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
