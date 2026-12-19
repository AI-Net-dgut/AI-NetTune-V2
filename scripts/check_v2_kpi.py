"""真实模型专项测试。只打印最终回答和必要的校验信息。"""
import json
import sys
from pathlib import Path


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agent_v2.registry import create_default_registry
    from agent_v2.orchestrator import DynamicOrchestrator
    from agent_v2.llm_planner import create_llm_planner

    agent = DynamicOrchestrator(create_default_registry(), create_llm_planner(),
                                allowed_tools=["query_kpi"], max_steps=3)
    result = agent.run(
        "请调用一次 query_kpi，scenario 为校园，使用默认时间窗。"
        "只用一句话按原始精度写出 RSRP、SINR、吞吐量、PRB 利用率的实际数值和单位，"
        "各指标用逗号分隔，句末句号前标明实际证据编号，编号前后留空格。"
    )
    validation = result.get("answer_validation") or {}
    metrics = validation.get("metrics") or {}
    names = {item["metric"] for item in metrics.get("checks", []) if item["ok"]}
    passed = (result.get("status") == "success" and validation.get("ok") is True
              and metrics.get("status") == "passed"
              and names == {"RSRP", "SINR", "吞吐量", "PRB"})
    print(json.dumps({"status": result.get("status"), "answer": result.get("answer"),
                      "error": result.get("error"), "answer_validation": validation},
                     ensure_ascii=False, indent=2))
    print("[通过] 四项指标均已核对" if passed else "[未通过] 请查看校验详情或确认四项指标齐全")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
