"""在集成版 v2_main:app 上运行。默认仅发一条请求。--all 共六条，可能产生模型费用。"""
import argparse
import json
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

URL = "http://127.0.0.1:8000/api/v2/agent/chat"
WINDOW = ["2026-01-03 09:00:00", "2026-01-03 10:00:00"]
CASES = {
    "joint": ("请先查询校园整网 RSRP 均值，再单独做故障研判，即使指标正常也完成研判。"
              "第一句写 RSRP 原值和单位，第二句写研判结论，每句分别引用对应编号。",
              {"query_kpi", "fault_diagnosis"}),
    "spectrum": ("查询 AP-01 的频谱占用情况，汇总频段并引用频谱证据。", {"query_spectrum"}),
    "topology": ("查看 AP-01 网络拓扑，说明关联用户数量，引用拓扑证据。", {"get_topology"}),
    "heatmap": ("请查看校园 RSRP 信号热力图，写出网格 RSRP 均值及原始单位和精度，概括空间分布，引用热力摘要。", {"get_heatmap"}),
    "hypothesis": ("先研判校园网络故障，再专门调用已注册的弱覆盖检验进行核查，列出诊断 SINR 均值和弱覆盖检验 RSRP 均值，照录各自原始精度，分句分别引用两份证据。", {"fault_diagnosis", "run_registered_test"}),
    "compare": ("统计整网吞吐量均值，与前一等长时段比较，分句分别写当前窗口吞吐量均值、基准窗口吞吐量均值，照录精度，均引用窗口对比证据，不展开具体日期。", {"compare_windows"}),
}


def audit(name, body):
    data = body.get("data") or {}
    check = data.get("answer_validation") or {}
    window = check.get("window") or {}
    issues = []
    if body.get("code") != 0 or data.get("status") != "success" or not str(data.get("answer") or "").strip():
        issues.append(f"业务返回 {body.get('code')} {body.get('message')} {check.get('violations')}")
    if check.get("ok") is not True or check.get("violations"):
        issues.append("回答未通过校验")
    if window.get("status") != "passed" or window.get("requested") != WINDOW:
        issues.append("窗口未通过或请求时间不同")
    rows = data.get("evidence") or []
    if data.get("tool_calls") != len(rows):
        issues.append("调用数与证据数不同")
    ids = set(check.get("valid_evidence") or []) & set(check.get("cited_evidence") or [])
    cited = {e["id"]: e["tool"] for e in rows if e.get("cited") and e.get("status") == "success" and e.get("id") in ids}
    missing = CASES[name][1] - set(cited.values())
    if missing:
        issues.append("缺少成功且有效引用的工具 " + ", ".join(sorted(missing)))
    if any(e.get("tool") in ("save_case", "review_case") for e in rows):
        issues.append("出现写工具")
    versions = data.get("versions") or {}
    fields = ("data_version", "data_source", "algo_version", "criteria_version")
    # 原始数据没有生效的仿真配置，config_version 可为空。
    if versions.get("data_source") != "raw":
        fields += ("config_version",)
    if any(versions.get(k) in (None, "") for k in fields):
        issues.append("缺少响应版本信息，请核对服务是否为集成版")
    matched = {r.get("id") for r in window.get("checks", []) if r.get("status") == "matched" and r.get("query") == WINDOW}
    for row in rows:
        snapshot = row.get("versions") or {}
        if (any(snapshot.get(k) in (None, "") or snapshot.get(k) != versions.get(k) for k in fields)
                or snapshot.get("config_version") != versions.get("config_version")
                or snapshot.get("config_revision") != versions.get("config_revision")):
            issues.append(f"{row.get('id')} 版本缺失或变化，核对运行中配置")
        if row.get("id") in cited and row.get("tool") in ("query_kpi","fault_diagnosis","get_heatmap","get_topology","query_spectrum","compare_windows","run_registered_test") and row["id"] not in matched:
            issues.append(f"{row['id']} 未匹配目标窗口")
    if name == "joint":
        metrics = check.get("metrics") or {}
        if metrics.get("status") != "passed" or not any(
            m.get("metric") == "RSRP" and m.get("ok") and any(cited.get(i) == "query_kpi" for i in m.get("references", []))
            for m in metrics.get("checks", [])):
            issues.append("RSRP 未绑定 KPI 证据")
    required = {
        "heatmap": [("RSRP", "get_heatmap", "current_window")],
        "hypothesis": [("SINR", "fault_diagnosis", "current_window"),
                       ("RSRP", "run_registered_test", "current_window")],
        "compare": [("吞吐量", "compare_windows", k) for k in ("current_window", "baseline_window")],
    }
    for metric, tool, period in required.get(name, []):
        if not any(m.get("metric") == metric and m.get("ok") and m.get("period") == period
                   and m.get("stat") == "mean"
                   and any(cited.get(src.split(".")[0]) == tool for src in m.get("sources", []))
                   for m in (check.get("metrics") or {}).get("checks", [])):
            issues.append(f"{tool} 缺少已核实的 {period} {metric} 均值")
    expected = [{"step": i, "tool": e["tool"], "status": e["status"], "evidence_id": e["id"]}
                for i, e in enumerate(rows, 1)]
    if data.get("steps") != expected:
        issues.append("步骤摘要缺失或与证据不一致")
    initial = data.get("initial_violations")
    if not isinstance(initial, list) or bool(initial) != bool(data.get("retry_count")):
        issues.append("首轮校验明细缺失或与修订次数不一致")
    records = data.get("hypotheses")
    summary = data.get("hypothesis_summary") or {}
    if not isinstance(records, list) or summary.get("total") != len(records):
        issues.append("假设列表缺失或计数不一致")
    elif name == "hypothesis" and not any(
        h.get("test_id") == "weak_coverage" and cited.get(h.get("evidence_id")) == "run_registered_test"
        for h in records
    ):
        issues.append("缺少已引用的弱覆盖核查记录")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true")
    group.add_argument("--remaining", action="store_true", help="只复测热力图和多假设核查")
    group.add_argument("--recheck", action="store_true", help="仅复测热力、假设、对比三个场景")
    group.add_argument("--case", choices=CASES, default="joint")
    opts = parser.parse_args()
    failed = 0
    selected = ("heatmap", "hypothesis", "compare") if opts.recheck else (CASES if opts.all else [opts.case])
    if opts.remaining:
        selected = ("heatmap", "hypothesis")
    for name in selected:
        payload = dict(message=CASES[name][0]+" 证据编号两侧留空格。", scenario="校园",
                       window_start=WINDOW[0], window_end=WINDOW[1])
        req = Request(URL, data=json.dumps({**payload, "include_debug": True}).encode(), headers={"Content-Type":"application/json"})
        try:
            with urlopen(req, timeout=240) as response:
                body = json.load(response)
            data = body.get("data") or {}
            print(name, [(e.get("id"), e.get("tool"), e.get("status"), e.get("cited")) for e in data.get("evidence", [])])
            print(str(data.get("answer") or "")[:450])
            validation = data.get("answer_validation") or {}
            print("指标核对", (validation.get("metrics") or {}).get("checks", []))
            win = validation.get("window") or {}
            print("修订次数", data.get("retry_count"), "已核实数据范围", win.get("verified_data_ranges", []))
            print("窗口", win.get("mode"), win.get("requested"), win.get("violations"))
            print("步骤数", len(data.get("steps") or []), "首次违规", data.get("initial_violations"),
                  "假设统计", data.get("hypothesis_summary"))
            issues = audit(name, body)
        except HTTPError as e:
            print(name, e.code, e.read().decode("utf-8","replace")[:350])
            if e.code in (400, 404, 503):
                return 1
            issues = ["HTTP 请求失败"]
        except (URLError, TimeoutError, OSError) as e:
            print("请确认集成版服务在 8000 端口运行。", e)
            return 1
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            issues = ["响应格式异常 " + str(e)]
        failed += bool(issues)
        print("[待检查] " + " / ".join(issues) if issues else "[通过] 工具、引用、窗口与版本核对通过")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
