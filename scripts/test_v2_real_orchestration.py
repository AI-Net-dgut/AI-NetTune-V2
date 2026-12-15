
"""V2 真实大模型 + 真实业务工具闭环测试"""

import os
import sys
import json

# 将项目根目录加入 Python 模块搜索路径
PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)
sys.path.insert(0, PROJECT_ROOT)

# 路径配置完成后，再导入项目模块
from agent_v2.registry import create_default_registry
from agent_v2.orchestrator import DynamicOrchestrator
from agent_v2.llm_planner import create_llm_planner


def main():
    print("=" * 55)
    print("AI-NetTune V2 真实动态编排测试")
    print("=" * 55)

    registry = create_default_registry()
    print("已注册工具数量:", len(registry.list_tools()))

    planner = create_llm_planner()

    orchestrator = DynamicOrchestrator(
        registry=registry,
        planner=planner,
        max_steps=4,
    )

    result = orchestrator.run(
        user_request=(
            "请对校园场景开展一次完整的网络分析。"
            "首先查询网络KPI指标，然后结合KPI查询结果"
            "进一步调用故障研判工具进行交叉验证。"
            "最后综合两项工具返回的真实数据，"
            "说明网络运行情况、异常原因以及证据是否充分。"
        ),
        context={"scenario": "校园"},
    )

    print("\n===== 最终执行结果 =====")
    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
        default=str,
    ))

    print("\n===== 工具调用明细 =====")

    for index, step in enumerate(result.get("steps", []), 1):
        tool_name = step.get("tool", "未知")
        tool_result = step.get("result", {})

        print(f"\n第 {index} 次调用")
        print("工具名称:", tool_name)
        print("工具状态:", tool_result.get("status"))
        print("错误信息:", tool_result.get("error"))

        print("\n===== 执行统计 =====")
        print("状态:", result.get("status"))
        print("工具调用次数:", result.get("tool_calls", 0))
        print("执行步骤:", len(result.get("steps", [])))

    if result.get("status") == "success":
        print("\n[通过] 真实动态编排闭环完成")
    else:
        print("\n[待排查] 闭环尚未完整完成")


if __name__ == "__main__":
    main()
