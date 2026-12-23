"""AP-01 同一快照分别查询风险和方案。--llm 请求本机 8000 端口。"""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import check_v2_forecast_stability as suite


def run(live):
    if not live:
        os.environ.update(NETTUNE_ENABLE_LLM="0", NETTUNE_V2_DEBUG_ENABLED="1")
    cache = {}
    previous = None
    for i, message in enumerate((suite.CASES["ap01"][1], "分析预测窗口内的主要风险、影响和可选方案")):
        if not i:
            row = suite.one("ap01", cache, live)
            issues = suite.judge(row)
            if issues:
                raise SystemExit(str(issues))
            response = row["response"]
        else:
            req = dict(row["request"], message=message)
            http, response = suite.post(suite.CHAT, req, live)
            if http != 200 or response.get("code") != 0:
                raise SystemExit(str((http, response.get("code"), response.get("message"))))
        d = response["data"]
        check = d["answer_validation"]
        comparison = check.get("plan_comparison") or {}
        plans = d.get("plans") or []
        ids = {p["name"]: p["id"] for p in plans}
        answer = d.get("answer") or ""
        print(message, "方案", list(ids), "比较", comparison.get("status"), "依据", check.get("mode"))
        if not (d.get("status") == "success" and check.get("ok") and len(plans) == 2
                and set(ids) == {"新增载波扩容", "邻区负载均衡"} and len(set(ids.values())) == 2
                and all(p.get("target_ap") == "AP-01" for p in plans)
                and comparison.get("status") == ("compared" if i else "not_requested")):
            raise SystemExit("AP-01 方案校验失败，请检查调试模式、服务版本和数据")
        if i and (not all(name in answer for name in ids) or "one_carrier" in answer):
            raise SystemExit("方案说明不完整或包含内部枚举值")
        if live and check.get("mode") != "llm":
            raise SystemExit("本次未验证真实模型依据选择")
        if previous is not None and previous != ids:
            print("[P2 待复核] 同一快照的方案 ID 不一致")
        previous = ids
    print("[通过] AP-01 两种问法均返回两套有效方案")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true")
    run(parser.parse_args().llm)
