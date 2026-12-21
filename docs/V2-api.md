# 校园单窗口分析接口联调

在项目根目录启动 `python -m uvicorn v2_main:app --host 127.0.0.1 --port 8000`。本机联调使用同一后端进程。原 POST /api/agent/chat 保留。单独运行 main:app 只启动原路由。调用 V2 会使用模型额度，暂不对外开放。

## POST /api/v2/agent/chat

请求为 application/json。页面提供明确的模拟时间，不使用电脑系统日期。仅支持校园、单次独立问题、KPI 查询与故障研判。暂不传 session_id、current_time、密钥或模型配置。模型可调用的只读工具白名单为：`query_kpi`、`fault_diagnosis`、`run_registered_test`、`compare_windows`、`simulate_plan_candidates`、`analyze_user_impact`、`retrieve_cases`、`query_spectrum`、`get_topology`、`get_heatmap`。`save_case`、`review_case` 属于写工具，已注册但不对聊天接口开放。

```json
{
  "message": "查询 RSRP 均值，引用证据编号。",
  "scenario": "校园",
  "window_start": "2026-01-03 09:00:00",
  "window_end": "2026-01-03 10:00:00"
}
```

页面选定窗口固定。前端先解析相对日期，避免问题文本与选择器冲突。后端将其映射到 win_start 和 win_end。联调使用 1 月 1 至 7 日的交集。建议保留原入口，新增独立的 V2 测试按钮。

## 响应处理

- HTTP 200 且 code 为 0 时，显示 data.answer。用 data.evidence 的 id、tool、status、cited 关联证据。data.tool_calls 是业务工具调用次数，data.retry_count 是答案修订次数。
- data.answer_validation.metrics.status 与 window.status 分别报告数值、时间校验。not_checked 表示未核对，不能标为已验证。query_ref_only 仅核对查询参数，不能证明采样完整。
- HTTP 200 且 code 为 40901 时，展示 message 和 data.answer_validation.violations，禁止展示被拒绝的答案。40902 表示达到步数上限。
- HTTP 400 参数错误、502 执行失败、503 模型未启用时，data 可为空，展示 message。前端按纯文本渲染模型回答，避免重复点击。
- 暂无图表、方案执行和多轮会话数据。V1 原有图表继续用原接口。
- V2 展示层（`data.presentation`、`plans`、`plan_absent_reason`、`charts` 与可读 `evidence[]`）由 `agent_v2.presentation` 确定性组装，接入方式见下节。

前端主界面现在只展示“研判结论、关键数据、原因判断与限制”，工具过程、假设原始记录、校验明细和版本信息不展示。要支撑 V1 同层级的结论、阈值判断、建议、方案和证据图，后端/算法还需补充的结构化字段见 [V2-backend-data-requirements.md](V2-backend-data-requirements.md)。

## 展示层组装模块 `agent_v2.presentation`

该模块不调用大模型、不做网络/文件 IO，只读取编排结果的 `evidence[]` 与工具结构化输出，因此同一份工具结果重复调用输出一致。

```python
from agent_v2.presentation import (
    build_presentation,
    build_presentation_payload,
    build_readable_evidence,
    build_plans,
    build_charts,
)
```

- `build_presentation(result, *, question="", requested_window=None) -> dict`
  返回 `data.presentation`：`{verdict, facts, causes, limitations, recommendations, data_quality, coverage}`。`result` 可直接传编排器结果 `{"evidence": rows, ...}`；`requested_window` 传页面请求窗口 `{"start": "...", "end": "..."}`，不传时从主工具 `query_ref` 推断。
- `build_readable_evidence(result) -> list[dict]`
  返回与 `data.evidence` 同 `id` 的元数据：`{id, evidence_id, title, summary, window, data_status, targets}`，其中 `summary` 为 1~3 句用户可读摘要，`targets` 为 `[{object_type, object_id, metric}]`。接入时按 `id` 合并进现有 `data.evidence`（保留原有 `tool/status/cited/versions`）。
- `build_plans(result) -> {"plans": [...], "plan_absent_reason": str}`
  `plans` 每项含 `id, name, target_ap, parameters[{name,current,suggested,unit}], effects[{metric,before,after,unit,delta}], rationale, prerequisites, risks, evidence_ids, source`。无方案时 `plans=[]` 且 `plan_absent_reason` 给出原因。
- `build_charts(result) -> list[dict]`
  每项含 `kind`（`trend` / `coverage` / `connections` / `comparison`）、`object_type`、`object_id`、`metric`、`window`、`evidence_ids`。
- `build_presentation_payload(result, *, question="", requested_window=None) -> dict`
  一次性返回 `{presentation, evidence_meta, plans, plan_absent_reason, charts}`，推荐 `api.py` 直接使用。

接入示例（`api.py` 普通成功分支与 `insufficient_response` 分支共用；`insufficient_response` 的 `presentation.verdict.status` 会是 `insufficient_data`、`plans=[]`，仍保持 HTTP 200 / `code=0` / `status=success`，不伪装成 40901）。当前 `agent_v2/api.py` 已在 `analyze()` 的成功分支与数据不足分支调用 `build_presentation_payload`，按证据 `id` 合并 `title`、`summary`、`window`、`data_status`、`targets`，原 `tool`、`status`、`cited`、`versions` 字段保持不变。

```python
bundle = build_presentation_payload(orch_result, question=message, requested_window=requested_window)
data["presentation"] = bundle["presentation"]
data["plans"] = bundle["plans"]
data["plan_absent_reason"] = bundle["plan_absent_reason"]
data["charts"] = bundle["charts"]
meta_by_id = {m["id"]: m for m in bundle["evidence_meta"]}
for ev in data.get("evidence", []):
    ev.update({k: meta_by_id.get(ev.get("id"), {}).get(k) for k in
               ("title", "summary", "window", "data_status", "targets") if ev.get("id") in meta_by_id})
```

字段口径说明：
- `facts[].value` 与 `facts[].threshold.value` 输出字符串（兼容前端 `V2PresentationFact.value: string`）；比例类指标按与回答一致的舍入展示。
- 同一对象、同一指标、同一窗口只保留一条事实；无判定判据的事实 `assessment="not_judged"`、`threshold=null`；候选原因一律 `status="candidate"`，不写成根因；`recommendations` 仅从 `plans` 生成，未生成方案时返回 `[]` 并给 `plan_absent_reason`。
- 主工具优先顺序：`fault_diagnosis` > `run_registered_test` > `simulate_plan_candidates` > `analyze_user_impact` > `compare_windows` > `query_kpi` > `get_heatmap` > `query_spectrum` > `get_topology` > `retrieve_cases`；历史案例不进入事实数字池。

工具侧同步补充（保持原字段不变）：
- `tool_query_kpi` 新增 `sample_count`、`weak_ratio`、`congestion_ratio`、`thresholds{rsrp,sinr,weak_ratio,congestion_ratio}` 与 `metrics{rsrp,sinr,throughput,prb_usage,weak_coverage_ratio,congestion_ratio}`；每个指标含 `mean,unit,label,valid_count,sample_count`，比例项额外含 `display_value`。
- `tool_fault_diagnosis` 顶层新增 `sample_count`（与研判同一 effective_window/AP/UE 过滤口径的行数；无数据时为 `null`）。

## 后端 P1 / P2 工具

| 工具 | 权限 | 说明 |
| --- | --- | --- |
| `run_registered_test` | read | 执行已注册检验并生成/修订假设记录；`external_test_required` 登记为需外部数据核查。 |
| `compare_windows` | read | 统计均值/中位数/分位数，并与历史基准窗口对比；不传基准窗口时取当前窗口之前紧邻的等长时段。 |
| `simulate_plan_candidates` | read | 校验候选参数，同基线逐样本仿真，按「ΔRSRP(dB) - ΔPRB(pp)/5 + Δ吞吐(%)/5 - Δ弱覆盖占比(pp)/5」确定性排序，最多 20 个候选。 |
| `analyze_user_impact` | read | 基于同基线仿真将 UE 分为 benefited/degraded/unknown/unchanged 四类，单 UE 样本少于 5 记 unknown。 |
| `retrieve_cases` | read | 按关键词/场景/AP/复核状态/标签检索历史案例，结果带来源与版本，仅作参考线索。 |
| `save_case` | write | 保存 v1 历史案例，默认 `pending`，文件默认 `data/v2_cases.json`（`NETTUNE_V2_CASES_PATH` 可覆盖）。 |
| `review_case` | write | 更新复核状态并生成新版本，可用 `expected_version` 防止覆盖。 |
| `query_spectrum` | read | 查询原始频谱：功率/占用率均值、中位数、P90/P95、逐频段汇总、弱覆盖/拥塞阈值计数与每 AP 频谱判定；支持 `ap_id`、`band_id`。 |
| `get_topology` | read | V2 拓扑摘要：返回窗口内 AP/UE 节点、去重连接与每 AP 的 UE 数量；使用 V2 窗口字段与版本。 |
| `get_heatmap` | read | V2 热力摘要：按 `metric`（rsrp/sinr/throughput/latency/prb_usage）返回网格统计、最高/最低网格与采样数，并透传 `fallback_reason`、`variance_unit`、`grid` 与弱覆盖 `summary`；窗口最长 24 小时，不返回完整网格矩阵。 |

多假设核查与 P1/P2 工具均返回 `query_ref`，涉及窗口时带 `effective_window`、`data_range`、`data_status`、`range_notice`。`data_status` 取值为 `ok` / `no_data` / `insufficient_data`：场景本身无采样时返回 `no_data`，并在 `range_notice` 中写明数据集实际覆盖场景；采样行存在但 `compare_windows` 所选指标缺少有效值、`simulate_plan_candidates` 缺少 `rsrp/prb_usage`、`analyze_user_impact` 所有 UE 样本不足或无 `user_id` 时返回 `insufficient_data`，不能作为有效证据引用。仿真与用户影响分析使用 `main.filter_rows(..., apply_sim=False)` 取原始采样，再用 `plan_model.apply_deltas` 叠加效果。

## 版本信息

每条证据记录新增 `versions` 快照，`/api/v2/agent/chat` 的 `data.versions` 与 `data.evidence[].versions` 同步返回：

- `data_version`：网络表/频谱表 mtime 与仿真配置修订号生成的摘要（如 `data-f7292335e41c`）
- `config_version` / `config_revision` / `data_source`：当前仿真配置版本号、修订号与 raw/simulation 状态
- `algo_version`、`criteria_version`、`stats_version`、`rank_version`、`impact_version`、`spectrum_version`、`topology_version`、`heatmap_version`、`case_schema`、`envelope_schema`：各模块口径版本

`query_spectrum`、`get_topology`、`get_heatmap`、`run_registered_test`、`simulate_plan_candidates`、`analyze_user_impact` 与单窗口工具一样纳入窗口校验：引用证据需满足 `effective_window` 与请求窗口一致、在 `data_range` 内且无裁剪/越界提示。`compare_windows` 单独按双窗口校验：当前窗口必须与页面选定窗口一致，基准窗口须为显式参数或“当前窗口之前紧邻等长时段”推断，并与 `query_ref`、`current_window`、`baseline_window` 一致；回答中出现的完整时间区间只能属于这两个窗口。`answer_validation.window.mode` 区分为 `single_window` / `dual_window` / `mixed`。`retrieve_cases` 不带时间窗口，仅作为历史参考线索，不能单独作为当前网络事实证据。

## 分工

程思源负责路由、编排、校验与异常处理。后端同学保留 query_ref、detail.data_range、range_notice，确认 effective_window 和 data_status 的补充进度。前端同学先联调输入、加载状态、回答、引用和错误显示。三方先核对示例窗口的 RSRP，再验证越界故障研判。模型自行选择工具，确定性越界测试请使用 scripts/check_v2_window.py。
