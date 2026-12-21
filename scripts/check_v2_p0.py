"""使用本地数据和固定决策，核对 API 服务函数，不发 HTTP、不调用大模型。"""
import os
import sys
from pathlib import Path


def main():
    os.environ["NETTUNE_ENABLE_LLM"] = "0"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import main as backend
    backend.ENABLE_LLM = False
    from agent_v2.api import analyze, AnalysisRequest
    from agent_v2.registry import create_default_registry
    registry = create_default_registry()

    def replay(tool, start, end, message, draft):
        def plan(payload):
            if not payload["evidence"]:
                return {"type":"tool_call","tool":tool,"arguments":{}}
            return {"type":"final","answer":draft(payload["evidence"][0]["data"])}
        req = AnalysisRequest(message=message, window_start=start, window_end=end)
        r = analyze(req, registry, plan)
        if not isinstance(r,dict):
            raise RuntimeError("回放失败，请检查数据及工具签名")
        return r

    def render(data, swap):
        aps = data["detail"]["ap_comparison"]
        if len(aps) < 2 or len({a["rsrp_avg"] for a in aps}) < 2:
            raise ValueError("需要两个 RSRP 不同的 AP")
        values = [a["rsrp_avg"] for a in aps]
        if swap:
            values = values[1:] + values[:1]
        return "，".join(f'{ap["ap_id"]} RSRP 均值 {v} dBm' for ap,v in zip(aps,values)) + " E001 。"

    for swap in [False, True]:
        r = replay("fault_diagnosis","2026-01-02 01:00:00","2026-01-02 02:00:00",
                   "对比各 AP 的 RSRP", lambda d: render(d,swap))
        checks = r["data"]["answer_validation"]["metrics"]["checks"]
        if (r["code"] != (40901 if swap else 0) or len(checks)<2
                or any(len(m["ap_ids"])!=1 for m in checks)
                or (swap and r["data"]["answer"] is not None)):
            raise AssertionError(checks)
        print("[通过]", "错配被拦截" if swap else "多 AP 同句核对", r["code"], len(checks))
    for tool, start, end in [
        ("fault_diagnosis","2026-01-20 09:00:00","2026-01-20 10:00:00"),
        ("query_kpi","2026-02-10 09:00:00","2026-02-10 10:00:00"),
        ("compare_windows","2026-01-01 00:00:00","2026-01-01 01:00:00")]:
        r = replay(tool,start,end,"核查所选窗口",lambda d:"缺少采样。")
        if r["code"] != 0 or r["data"]["presentation"]["verdict"]["status"] != "insufficient_data":
            raise AssertionError(r["code"])
        print("[通过]",tool,r["code"],r["data"]["presentation"]["data_quality"]["data_status"])


if __name__ == "__main__":
    main()
