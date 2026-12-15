
"""V2 真实大模型 Planner 独立测试。"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_v2.registry import create_default_registry
from agent_v2.llm_planner import create_llm_planner
from llm_agent import LLM_API_KEY


def main():
    if not LLM_API_KEY:
        print("[失败] 未配置 LLM_API_KEY")
        return

    registry = create_default_registry()
    planner = create_llm_planner()

    available_tools = []

    for spec in registry.list_tools():
        if spec.name == "chat":
            continue

        available_tools.append({
            "name": spec.name,
            "description": spec.description,
            "parameters": [
                {
                    "name": p.name,
                    "annotation": p.annotation,
                    "required": p.required,
                    "default": p.default
                }
                for p in spec.parameters
            ]
        })

    payload = {
        "user_request": "查询校园场景的网络KPI指标",
        "context": {},
        "history": [],
        "available_tools": available_tools,
        "step": 1,
        "max_steps": 6
    }

    print("正在调用真实大模型...")
    print("可用工具数量:", len(available_tools))

    try:
        result = planner(payload)

        print("\n[成功] 大模型返回有效决策")
        print(json.dumps(result, ensure_ascii=False, indent=2))

        if result["type"] == "tool_call":
            print("\n工具名称:", result["tool"])
            print("工具参数:", result["arguments"])
        else:
            print("\n大模型选择直接输出最终答复")

    except Exception as exc:
        print("\n[失败]", type(exc).__name__, str(exc))


if __name__ == "__main__":
    main()
