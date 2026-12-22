# V2 接口补充清单（后端 / 算法）

> 目标：深度分析的结果沿用 V1 已经形成的“研判结论 → 关键数据 → 原因与限制 → 处理建议 → 证据/方案”体验。用户默认只看结论和依据，不显示工具调用、假设原始记录、校验明细、版本信息等开发/验收字段。
>
> 现状：前端已经隐藏上述过程信息，并用现有字段渲染了“研判结论 + 关键数据 + 原因判断与限制”。当前 V2 返回仍不足以支撑 V1 同等的信息密度，因此需要补充的是**面向用户的结构化结果**，不是更多过程字段。

## 1. 当前接口实际可用与不使用的内容

当前 `POST /api/v2/agent/chat` 的 `data`：

| 字段 | 现在能提供什么 | 当前主界面 |
| --- | --- | --- |
| `answer` | 模型最终回答（纯文本） | 用，作为“研判结论”正文 |
| `answer_validation.metrics.checks` | 回答中每个数值的核对结果：指标、值、单位、对象、统计量、窗口、引用 | 用，生成“关键数据”卡；但仅有“数值是否正确”，没有阈值和健康判断 |
| `hypotheses` | 已执行的假设：命题、检验、支持/反驳/证据不足 | 用，仅展示当前有效记录，作为“原因判断与限制” |
| `status` / `code` | 成功、校验失败、步数耗尽等 | 用，决定成功/失败展示 |
| `evidence[].id/tool/status/cited/versions` | 证据编号、工具名、引用关系 | 不使用；只有索引，没有用户能读懂的证据内容 |
| `steps` / `tool_calls` | 工具调用摘要 | 不使用，只在验收/排错时需要 |
| `retry_count` / `initial_violations` | 自动修订次数与首次违规 | 不使用；正文只显示“自动修订后核对” |
| `answer_validation.window` / `violations` | 窗口和校验细节 | 不使用，仅失败场景保留用户能理解的失败原因 |
| `versions` / `evidence[].versions` | 数据、配置、算法版本 | 不使用；只在验收/复现时需要 |
| `hypothesis_summary` | 假设数量统计 | 不使用，主界面只显示当前有效假设 |

为了支撑当前页面，临时还读取 `answer_validation.metrics.checks`。这项属于“数值核对”，不是完整的关键数据卡。新的 `presentation.facts` 到位后即可切换。

## 2. P0：补齐后“问题研判”才能达到 V1 的实用性

建议新增一个**可选的** `data.presentation`，不删除现有字段。前端只读这个对象和 `answer`，不再解析正文、不再根据工具名猜含义。

### 2.1 `presentation.verdict`：结构化结论

```json
{
  "status": "fault | performance_warning | normal | insufficient_data | info",
  "label": "AP-01 弱覆盖异常",
  "target": "AP-01",
  "severity": "high | medium | low | none | unknown",
  "current_state": "fault_active | recovered_in_window | normal | unknown",
  "summary": "当前窗口 AP-01 存在弱覆盖，根因尚未确认",
  "confidence_note": "基于当前窗口 KPI 与弱覆盖检验，尚未核对现场配置"
}
```

要求：

- 必须区分“故障、性能提示、正常、证据不足”，不能把“没有查出来”当成“正常”。
- `current_state` 至少保留 V1 的“当前仍在故障 / 窗口内已恢复 / 当前正常”语义；如果 V2 暂不能判断，填 `unknown`。
- `label`、`severity` 用于用户一眼判断严重程度；`summary` 可用于辅助模型回答，但前端不依赖它生成结论。
- 对于纯查询问题（频谱、拓扑、热力、窗口对比），允许 `status="info"` 且 `target` 为空。

### 2.2 `presentation.facts`：带判断的关键数据

```json
{
  "id": "F001",
  "object_type": "ap | ue | network | area",
  "object_id": "AP-01",
  "metric": "RSRP",
  "label": "RSRP 均值",
  "value": -102.1,
  "unit": "dBm",
  "stat": "mean | median | min | max | p90 | p95",
  "period": "current_window | baseline_window",
  "window": {
    "start": "2026-01-03 09:00:00",
    "end": "2026-01-03 10:00:00"
  },
  "threshold": {
    "value": -100,
    "operator": "lt",
    "label": "弱覆盖阈值"
  },
  "assessment": "normal | warning | critical | not_judged",
  "sample_count": 240,
  "evidence_ids": ["E001"],
  "source_tool": "fault_diagnosis"
}
```

要求：

- 数值由程序生成，必须和证据、校验器、回答正文中的数字一致；不能由模型从正文中抽取。
- 保留 `threshold` 与 `assessment`。当前 `metrics.checks` 只能说明“回答没有编数”，不能告诉用户“这个数好不好”；后者才是 V1 关键数据卡的价值。
- 事实由算法选取，优先 3～6 项影响判断的指标，不要把所有采样字段铺满；重复的“指标 + 值 + 统计量 + 窗口”去重。
- 没有判据时 `assessment="not_judged"`，不要硬标正常/异常。
- `sample_count`、窗口和统计量必须真实保留，避免把“样本不足”包装成确定结论。
- 已知来源：`fault_diagnosis` 的 `detail.kpi_evidence`、`detail.ap_comparison`；`compare_windows` 的两窗口 metrics；`run_registered_test` 的假设 metrics；`query_spectrum` / `get_heatmap` 的统计摘要；`query_kpi` 目前只有 `reply`，需要补充结构化数值或使用已有结构化字段。

### 2.3 `presentation.causes` 与 `limitations`：原因与限制

```json
{
  "causes": [
    {
      "statement": "AP-01 存在弱覆盖",
      "status": "supported | refuted | inconclusive | candidate",
      "rationale": "RSRP 均值低于阈值，且弱覆盖采样占比达到……",
      "supporting_evidence_ids": ["E001"],
      "against_evidence_ids": [],
      "limitations": ["尚未核对天线倾角与现场遮挡"]
    }
  ],
  "limitations": [
    "本次未核查现场配置与外部干扰",
    "支持/反驳是当前窗口证据下的判断，不等同于确认根因"
  ]
}
```

要求：

- `causes` 可以是假设检验结果，也可以是 V1 的候选原因，但要给出**人话解释**。当前 `hypotheses.statement + status` 只够显示一个标签，不够解释“为什么”。
- 必须保留 `candidate` / `inconclusive`，不要把待验证原因写成已确认根因。
- `limitations` 要说明证据边界；有“未查什么”时写出来。

### 2.4 `presentation.recommendations`：处理建议

```json
[
  {
    "title": "核查 AP-01 天线倾角与发射功率",
    "detail": "先确认……再决定是否调整",
    "targets": ["AP-01"],
    "expected_effect": "改善弱覆盖，预计……",
    "risk": "可能影响相邻区域覆盖",
    "evidence_ids": ["E001"],
    "plan_id": "plan-001"
  }
]
```

要求：

- 建议必须从事实/方案来，不能只由模型自由生成。
- 如果本次没有生成方案或不宜给出方案，返回空数组，并给出 `plan_absent_reason`；不要编一个“建议”。

### 2.5 `presentation.data_quality` 与 `coverage`

```json
{
  "data_quality": {
    "requested_window": {"start": "...", "end": "..."},
    "effective_window": {"start": "...", "end": "..."},
    "data_status": "ok | clipped | no_data",
    "range_notice": "",
    "sample_count": 240
  },
  "coverage": {
    "checked": [{"key": "fault_diagnosis", "label": "故障研判"}],
    "not_checked": [{"key": "site_config", "label": "现场配置"}]
  }
}
```

要求：

- **无数据 / 样本不足应是正常返回的结果**：`code=0`、`status="success"`、`presentation.verdict.status="insufficient_data"`，而不是 40901 校验失败。当前“没有数据 → 最终回答校验失败 → answer 为 null”的体验会让用户误以为系统坏了。
- 时间裁剪、数据不足、步数耗尽要给出用户可理解的说明；不要把 `violation` 原文直接给用户。
- 只有“回答中的数值/引用与证据不一致且修订后仍不一致”才使用 40901。

### 2.6 现有 `evidence` 增加可读内容

不新增平行数组也可以，直接在现有 `evidence[]` 中增加：

```json
{
  "id": "E001",
  "tool": "fault_diagnosis",
  "status": "success",
  "cited": true,
  "title": "AP-01 当前窗口故障研判",
  "summary": "RSRP 均值 -102.1 dBm，弱覆盖采样占比 63%，判定覆盖故障（中等）",
  "window": {"start": "...", "end": "..."},
  "data_status": "ok",
  "targets": [
    {"object_type": "ap", "object_id": "AP-01", "metric": "RSRP"}
  ]
}
```

要求：

- `summary` 由程序根据结构化事实生成，1～3 句，至少包含“对象 + 指标/数值 + 结论/判断”；不要直接透传完整工具返回。
- `summary` 用于用户核对“证据到底说了什么”，当前仅有 E 编号和工具名无法满足。
- `title`/`summary` 与 `presentation` 中的数值必须来自同一份数据；版本、原始序列、模型内部推理继续留在调试字段。
- `cited` 保留；未引用证据可以不在 UI 展示，但保留在响应中供复核。

## 3. P1：支撑“方案效果”和证据图融合

### 3.1 方案

如果 V2 调用了 `simulate_plan_candidates` / `analyze_user_impact`，需要返回结构化结果，供 V1 的方案卡和仿真对比组件复用：

```json
{
  "plans": [
    {
      "id": "plan-001",
      "name": "调整 AP-01 倾角",
      "target_ap": "AP-01",
      "parameters": [{"name": "倾角", "current": 8, "suggested": 14, "unit": "度"}],
      "effects": [
        {"metric": "RSRP", "before": -102.1, "after": -96.4, "unit": "dBm", "delta": 5.7}
      ],
      "rationale": "……",
      "prerequisites": ["……"],
      "risks": ["……"],
      "evidence_ids": ["E002"],
      "source": "simulate_plan_candidates"
    }
  ],
  "plan_absent_reason": "本次未达到可执行方案条件"
}
```

- 方案名称、参数、前后值、排序理由、风险必须来自确定性仿真输出；模型只负责解释。
- 未调用方案工具就返回空数组和 `plan_absent_reason`；不要用 V2 回答文本拼方案。
- 这是当前“方案效果”页仍显示“深度分析未返回处理方案”的根本原因；若期望 V2 完全替代 V1 的方案页，需要这项。

### 3.2 图表引用

优先不传完整序列，而是给前端可复用的引用：

```json
{
  "charts": [
    {
      "kind": "trend | coverage | connections | comparison",
      "object_type": "ap",
      "object_id": "AP-01",
      "metric": "RSRP",
      "window": {"start": "...", "end": "..."},
      "evidence_ids": ["E001"]
    }
  ]
}
```

- 当前工作台已经加载了选定窗口的数据，前端可以复用 V1 的 `DiagnosisCharts` 渲染趋势、覆盖、连接图；只有超出当前加载范围（如对比基准窗口）时才需要后端返回降采样序列。
- 如果暂时不做图表，至少保留 `evidence.targets`，后续前端可直接升级而不改推断逻辑。

### 3.3 历史案例

如果保留 `retrieve_cases`，请在其结果中明确 `reference_only=true` / `source` / `review_status` / `version`，并让最终回答或 `presentation` 将它放在“历史线索”而不是“本次证据”中。历史案例不能进入本次证据数字池。

## 4. P2：把开发排查字段从默认响应里拿出去

前端不再使用以下字段，建议在契约稳定后默认不返回，或统一放进 `data.debug`：

- `steps`、`tool_calls`
- `hypotheses` / `hypothesis_summary`（当前 UI 只使用经过筛选并已转成用户语义的部分；完整记录属于调试）
- `retry_count`、`initial_violations`
- `answer_validation.window`、`answer_validation.metrics.violations`（保留 `ok` 和必要的用户级失败原因即可）
- `versions`、`evidence[].versions`

建议做法：

1. 过渡期保留现有字段，避免验收脚本失效；前端已不渲染。
2. 新增 `include_debug=true` 或独立调试入口；默认响应只保留 `status`、`answer`、`presentation`、`evidence`（可读增强版）和校验成功标志。
3. 验收脚本、复现脚本改用 `include_debug=true`，不要依赖产品默认响应。
4. 暂不删除 `answer_validation.ok`——前端需要它显示“已核对”，但具体违规文本不必默认给用户。

**不建议**继续让前端通过 `answer` 正文中的 `E001` 或工具名来推断页面结构；这会随着模型表述变化而失效。前端当前已去掉正文里的 E 编号和过程面板，后续结构必须由 `presentation` 提供。

## 5. 算法侧需要负责的内容

1. **结论判定**：基于 V2 已收集的证据给出确定性的 `verdict`（故障/性能提示/正常/证据不足），并明确当前是否仍在故障。不要让模型只写一段话。
2. **关键数据选择与判据**：从已核对事实中选 3～6 项；给阈值和 `assessment`；标注统计量、窗口、样本量。数值核对 ≠ 健康判断。
3. **原因与反证**：将候选原因/假设整理为“支持、反驳、证据不足、待核查”，保留 `rationale` 和限制；不把候选原因表述成根因。
4. **建议与方案**：建议必须能被证据或仿真支撑；没有方案时给出原因。
5. **多工具合并**：复合问题要给出一个主结论，再按“关键数据 / 原因与限制 / 建议”组织；不要把每个工具的结果平铺成工具日志。主结论优先级建议：故障研判 > 窗口对比/假设检验 > KPI/频谱/拓扑/热力。
6. **无数据、样本不足、越界、步数耗尽**：分别处理，不能都变成“校验失败”。无数据要成为可理解的 `insufficient_data` 结论。
7. **叙事一致性**：`answer` 中的数字、单位、对象、窗口必须与 `facts` 一致；前端会分别展示两者。四舍五入精度和单位口径统一。
8. **评估覆盖范围**：输出实际检查了什么、没有检查什么，避免用户把“未发现异常”理解成“全面验证正常”。

## 6. 前端接入顺序建议

1. 后端先补 `presentation.verdict`、`presentation.facts`、`presentation.causes/limitations`、`presentation.data_quality` 和可读 `evidence`，并保持旧字段。
2. 前端切换关键数据卡和结论卡到 `presentation`；`metrics.checks` 只留作旧服务兼容。
3. 再补 `plans` 与 `charts`，切换到 V1 的方案组件和证据图。
4. 最后加 `include_debug`，把步骤、假设原始记录、校验明细和版本移出默认响应，同时迁移验收脚本。

前端进展（2026-12-21 更新）：可选适配层已完成并合并（PR #7）。`data.presentation` 的 `verdict`、`facts`、`causes`、`limitations`、`recommendations`、`data_quality`、`coverage`，以及顶层 `plans`、`charts`、`plan_absent_reason`、`evidence.title/summary/window/data_status/targets` 已可解析，并按字段回退到现有 `metrics.checks` / `hypotheses` / `answer` 章节；旧服务不返回新字段时行为不变。前端已接入数据不足状态（`insufficient_data`：状态显示“证据不足”、来源标注“未核对”）、可读证据折叠展示（仅有 `title`/`summary` 且被引用时）、`plans` 只读展示与多方案切换，以及当前窗口 V1 图表复用（按 `data.charts` 的 `kind/object_id/metric/window` 初始化，不发起新查询；`charts` 缺失、为空数组或无匹配窗口引用时回退到 `verdict`/`facts` 展示当前窗口图表）。历史回顾时间窗已放开 V2；V2 结果已写入“分析记录”并可回放结论、可读证据和方案（当前窗口图表不随记录回放）。预测研判已在 2026-12-23 接入 V2 预测接口（见 9.2），深度分析模式下展示预测结论、候选方案与预测图表，标准分析仍可回退；预测图表序列随响应保存并可在记录页回放，缺失时不回退历史实测。深度分析模式下直接输入未来问题也会先打开预测预览（V2 预览不额外写预测预览问题记录，handoff 后由预测研判记录保存）。参数编辑与仿真交互仍使用标准分析。字段映射与回退规则见 [V2-frontend-contract.md](V2-frontend-contract.md)。前端检查：`node frontend/scripts/check-v2-assistant.cjs`。

`include_debug` 兼容确认（2026-12-21）：前端主界面不依赖 `steps`、`initial_violations`、`hypotheses`、`hypothesis_summary`、`versions`/`evidence[].versions` 或 `answer_validation` 的详细校验明细；默认响应保留 `presentation`、`answer`、可读 `evidence`、`plans`、`charts`、`answer_validation.ok`、`retry_count` 即可。请保留 `evidence[].id/tool/status/cited`（用于选择已引用证据并展示来源）以及基本响应结构 `code/message/data.status`。`metrics.checks`/`hypotheses` 仅作为旧服务缺少 `presentation` 时的回退；数据不足时前端已依据 `presentation.verdict.status`/`data_quality.data_status` 显示“未核对”，不再依赖 `answer_validation.metrics.status`。

长期可以统一到一个响应契约：在 `/api/agent/chat` 增加 `analysis_mode="deep"`，返回同一份“V1 结构化结果 + `presentation`”，前端无需区分两套数据模型。短期不建议前端同时请求 V1 和 V2 再拼结果：会有双倍时延、模型结论不一致和证据编号/窗口口径不一致的风险。

## 7. 验收标准

- [ ] 成功响应不解析 `answer` 正文，也能渲染出与 V1 同层级的“结论、关键数据、原因与限制、建议”。
- [ ] 每个关键数据都有对象、指标、数值、单位、统计量、窗口、阈值（如有）、健康判断或“未判断”说明。
- [ ] 失败响应不展示未通过校验的答案；错误信息是用户语言，不出现 `E001`、工具名、版本号、`v2_main`、HTTP 细节。
- [ ] 无数据/样本不足返回可理解的结论，不伪装为 40901 失败。
- [ ] 页面默认不出现步骤、假设原始记录、校验明细、版本信息；这些信息仍可通过调试开关获得。
- [ ] 方案页能展示仿真方案及前后对比，或在没有方案时给出原因。
- [ ] `presentation` 中的每个数字都能在增强后的 `evidence` 中找到来源；同一数字在 `answer` 中保持一致。
- [ ] 响应中的调试字段默认关闭后，原有验收脚本仍能在调试模式下通过。

## 8. 本次真实联调的阻塞项（2026-12-21）

同一问题、同一窗口下实际调用两条链路：

- 问题：`分析 AP-03 当前性能问题的原因，给出处理方案并比较仿真预计效果`
- 窗口：`2026-01-02 13:16:12` ～ `2026-01-02 14:16:12`
- V1 `/api/agent/chat`：`code=0`，返回 AP-03 的“未确诊故障 / 性能提示”结论和四段说明，但没有方案。
- V2 `/api/v2/agent/chat`：连续两次 `code=40901`，`data.answer=null`，用户端看不到任何分析结论。

两次 V2 的校验失败原因：

1. 第一次：回答把 AP-01、AP-02、AP-03 的数值写在同一句中，指标校验器无法按对象绑定数值，出现 `RSRP -92.1dBm：证据值为 -94.7dBm` 等误判；同时触发数据范围校验失败。
2. 第二次：回答写出了 `数据范围 2026-01-01 至 2026-01-30`，违反“用户未询问时不输出数据覆盖范围”的约束，触发 `window.status=failed`。

需要后端/算法优先处理：

- 最终回答约束为一句话只写一个对象、一个指标、一个来源；或让指标校验器支持同句多对象数值绑定。否则多 AP 的正常回答会被误判为编造数据。
- 最终回答不要主动输出 `data_range` / 数据覆盖起止日期；如果模型仍输出，重试逻辑应能修订这类纯格式/范围提示，而不是直接返回 40901。
- 前端在 40901 时只能隐藏回答并让用户手动切换标准分析，无法通过展示层修复。此问题未解决前，“V2 回答较 V1 有提升”不能成立为稳定结论；只能判断“V2 成功返回时的信息组织更清晰”。

### 2026-12-21 20:30 复测（main `269c07a` + `b9cd1bc`）

用同一请求参数在已包含多 AP 绑定修复的最新 `main` 上复测：

- 请求：同上述问题与窗口。
- 返回：HTTP 200、`code=40901`、`data.status=validation_failed`、`data.answer=null`、`retry_count=0`、`tool_calls=4`（`fault_diagnosis`、`run_registered_test`×2、`simulate_plan_candidates`）。
- AP-03 的 RSRP/SINR/PRB 已按对象核对通过，说明同句多 AP 已拆分为分对象校验；但 AP-01、AP-02 的数值在证据中找不到同口径值，仍校验失败。
- 当前失败点还包括：E004（`simulate_plan_candidates`）的吞吐量/RSRP/SINR 等指标被判“缺少同句、同对象的有效结构化证据”；回答写出数据范围 `2026-01-01 00:00:00` 至 `2026-01-30 23:59:00`，与同句 E001 的 `data_range`（`2026-01-01 00:00:00` 至 `2026-01-07 23:59:00`）不一致；`retry_count=0`，本轮未触发修订。

### 2026-12-21 21:40 更新（main `6266746`）

- 唐苗的展示层模块和程思源的展示层接口接入已合并：成功分支现在返回 `presentation`、`plans`、`plan_absent_reason`、`charts`，`evidence[]` 合并 `title/summary/window/data_status/targets`。
- 程思源反馈：最新 `main` 上使用同一 AP-03 请求真实大模型复测已返回 `code=0`，完成 15 项指标核对，返回 4 个候选方案和 2 个图表引用。
- 本地确定性 AP-03 回放（`python scripts/check_v2_ap03.py`）：`code=0`、15 项核对、2 个候选方案、2 个图表引用，全部检查通过。
- 真实大模型前端复测需在本机后端启动并配置 `LLM_API_KEY` 后补跑。

## 9. 全流程 V2 的剩余缺口（2026-12-21；9.2/9.3 于 2026-12-23 更新）

### 9.1 历史回顾

- V2 接口只接收窗口，不区分当前/历史；前端已放开历史回顾时间窗的 V2 使用，不需要后端新增字段。
- V2 结果已写入浏览器“分析记录”页，可回放结论、可读证据、候选方案与建议；当前窗口图表不随记录回放（与现有 V1 分析记录一致），不需要后端新增字段。

### 9.2 预测研判（2026-12-23 后端/算法基础接口已完成，前端已接入）

1. **预测上下文（已完成）**：`POST /api/forecast/preview` 取得 `data.id`，再以 `forecast_id` 调用 `POST /api/v2/agent/forecast/chat`；请求另可带 `alert_id`、`target_window`、`include_debug`。不接受客户端指定 `base_time` 或 `horizon_minutes`。同一进程内有效，快照失效返回 `409/40903`，要求重新预览。契约见 [V2-forecast-bridge.md](V2-forecast-bridge.md)。
2. **预测工具接入与校验（已完成）**：预测工具仅在预测请求内注册；后端校验预测上下文、风险标识、时间窗口和证据来源，区分历史实测、未来预测和方案仿真。前端不发送 `window_start/window_end`，也不按当前窗口实测证据重算预测数值。
3. **展示层与方案（已完成）**：预测 verdict、事实、限制、数据质量、可读证据、候选方案和预测图表由展示层返回；前端复用 V2 组件并以预测口径展示。方案只读，效果按历史基线仿真估算，不是未来实测；参数编辑和仿真交互仍使用标准分析。
4. **预测图表数据（已完成）**：`charts[]` 的 `forecast_coverage` / `forecast_trend` 携带 `series.history/predicted` 及阈值、区间等字段。前端直接绘制这些序列；预测图表缺失、为空、只有历史点或缺少可用预测点时不会回退到当前窗口历史实测图。
5. **数据不足（已完成）**：预测数据不足返回 `code=0`、`presentation.verdict.status=insufficient_data`，方案和图表为空；前端显示“预测数据不足”和“未核对”，不编造预测或方案。
6. **前端记录与回放（已完成）**：预测研判 V2 以 `forecast-analysis`、`mode=v2` 保存响应及预测上下文，历史页可回放结论、证据、方案和预测图表；标准分析预测研判保持原样。后续仍需在配好 `LLM_API_KEY` 的本机后端做真实模型复测，并持续验证数据变化后的样例预期。

### 9.3 图表覆盖（需要后端/算法补数据）

- 2026-12-23 起 `build_charts` 已覆盖 `forecast`（`forecast_coverage` / `forecast_trend`，内嵌 `series.history/predicted`）、`fault_diagnosis`（`hourly_trend`）、`compare_windows`、`query_spectrum`、`analyze_user_impact`、`run_registered_test`、`get_heatmap`、`get_topology`、`simulate_plan_candidates`、`query_kpi`；前端 `parseChart` 已保留 `series` 及 `threshold`、`criterion`、`has_interval`、`related_alert_ids`、`band_count`、`source` 等扩展字段。
- 预测图表已由前端专用组件消费 `series`；其余工具图表仍复用 V1 当前窗口渲染或等待专用渲染。新增 `kind` 或扩展字段需前后端共同约定。
- 当前窗口图表前端已可回退显示；基准窗口等超出当前加载范围的图仍需专用渲染；预测窗口图表使用响应内序列，不回退当前窗口实测。
