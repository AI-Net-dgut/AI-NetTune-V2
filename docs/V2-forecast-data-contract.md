# V2 预测研判数据契约

本文档约定 `forecast_model.build_forecast_summary()` 的输出结构，以及 `agent_v2/presentation.py` 对预测证据的展示层适配规则。三方统一以本契约作为算法层输出与接入依据。

## 1. 算法入口

```python
from forecast_model import build_forecast_summary

summary = build_forecast_summary(
    preview,                    # /api/forecast/preview 返回的 data（dict）
    plans_payload=plans_data,   # 可选：/api/forecast/plans 返回的 data（dict 或 list）
    target_window=None,         # 可选：{"start": "...", "end": "..."}
    max_points=60,              # 每条序列最多保留的点数，均匀降采样且保留首尾
)
```

输入兼容 `/api/forecast/preview` 的 camelCase 字段：`id`/`forecast_id`、`scenario`、`baseTime`/`base_time`、`history`/`history_window`、`forecast`/`forecast_window`、`horizonMinutes`/`horizon_minutes`、`spectra`、`impacts`、`alerts`、`status`/`data_status`、`sample_count`、`message`/`reply`。

当 `status in {"insufficient_data","unavailable"}`、`data_status in {"insufficient_data","no_data"}`，或既没有 `spectra`、也没有 `impacts`、也没有 `data.series` 时，判定为数据不足：不编造风险、指标、序列与方案。

## 2. 顶层字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `forecast_id` | string | 预测批次 ID |
| `scenario` | string | 场景（V2 仅 `campus`） |
| `status` / `data_status` | string | `ready`/`ok` 或 `insufficient_data` |
| `message` | string | 数据不足或接口提示信息 |
| `base_time` | string | 基准时刻 |
| `horizon_minutes` | int \| null | 预测时长（分钟） |
| `history_window` | `{start,end}` \| null | 历史拟合窗口 |
| `forecast_window` | `{start,end}` \| null | 未来预测窗口 |
| `target_window` | `{start,end}` \| null | 可选的目标子窗口 |
| `effective_window` | `{start,end}` \| null | 实际生效的历史窗口（同 `history_window`） |
| `method` / `method_note` | string | 预测方法说明（阻尼趋势外推等） |
| `risk` | object | 风险等级、告警、判据、摘要（见 §3） |
| `uncertainty` | object | 不确定性口径（见 §4） |
| `metrics` | list | 指标摘要（见 §5） |
| `series` | list | 图表序列（见 §5） |
| `plans` | list | 处置方案原始列表（可为空） |
| `plan_absent_reason` | string | 无方案时的规则化原因 |
| `plan_basis` / `plan_disclaimer` | dict/string \| null | 方案依据窗口与免责声明 |
| `data_quality` | object | 数据质量（见 §6） |
| `limitations` | list[string] | 限制与口径说明（见 §6） |

## 3. `risk` 结构

```json
{
  "level": "high | medium | low | none | unknown",
  "alert_count": 1,
  "alerts": [{
    "id": "ALT-AP-03-weak", "target": "AP-03",
    "type": "weak_coverage | congestion | unknown",
    "type_label": "弱覆盖风险 | 拥塞风险 | 越阈风险",
    "title": "", "summary": "", "severity": "high | medium | low | unknown",
    "start": "2026-01-02 12:06:00", "end": "2026-01-02 12:08:00",
    "risk_state": "predicted | ongoing",
    "spectrum_id": "AP-03-power", "band_ids": ["B1"],
    "threshold": {"metric": "power", "value": -95.0, "unit": "dBm", "operator": "lt", "label": "弱覆盖阈值"},
    "observed_at": null, "observed_consecutive_minutes": 3, "required_consecutive_minutes": 3,
    "segment": null, "segment_count": null
  }],
  "summary": "预测窗口内检出 1 条越阈风险，最高为高风险：AP-03 弱覆盖风险。",
  "criteria": {
    "weak_power_dbm": -95.0,
    "congestion_occupancy_pct": 80.0,
    "min_crossing_ratio": 0.8,
    "min_crossing_minutes": 3
  }
}
```

- `level`：告警最高 `severity`；无告警为 `none`；数据不足为 `unknown`。
- 无告警时 `summary` 固定为“预测窗口内未命中越阈风险；按当前趋势外推，不代表未来一定正常。”。
- `risk_state` 为 `ongoing` 才表示当前已发生；默认 `predicted` 是未来预测。

## 4. `uncertainty` 结构

| 字段 | 值 | 说明 |
| --- | --- | --- |
| `probability_available` | `false` | 不提供风险发生概率 |
| `risk_is_probability` | `false` | 风险等级不是概率 |
| `spectrum_interval_available` | `false` | 频谱未来帧没有统计置信区间 |
| `impact_interval_available` | bool | 是否存在 SINR/吞吐量预测区间 |
| `impact_interval_level` | `"approx_1.96_sigma_empirical"` \| null | 历史拟合残差经验区间，非校准置信度 |
| `confidence_note` | string | 口径说明 |

## 5. `metrics` 与 `series`

### 5.1 `metrics[]`

- 频谱来源（`source="spectrum"`）：`key` 为 `spectrum_power`/`spectrum_occupancy`，含 `object_type/object_id/label/unit/threshold`、`history_mean`、`predicted_mean`、`predicted_min`、`predicted_max`、`predicted_peak_breach_ratio`、`history_frames`、`predicted_frames`、`band_count`。
- 影响指标来源（`source="impact"`）：`key` 为影响指标 ID，含 `target_label/label/unit`、`history_mean`、`predicted_mean`、`predicted_min`、`predicted_max`、`has_interval`、`history_points`、`predicted_points`。

### 5.2 `series[]`

按 `(priority, id)` 排序：有告警关联的预测覆盖序列 `priority=0`，影响指标趋势 `priority=1`，无告警关联的覆盖序列 `priority=2`。

| 字段 | 说明 |
| --- | --- |
| `id` | `forecast-series-<spectrum_id>` / `forecast-series-<impact_key>` |
| `kind` | `forecast_coverage`（频谱）/ `forecast_trend`（SINR、吞吐量等影响指标） |
| `object_type` / `object_id` | `ap` + AP ID，或 `network` + 场景 |
| `metric` / `unit` | 指标展示名与单位 |
| `source` | `spectrum:power` / `spectrum:occupancy` / `impact` |
| `threshold` | 频谱阈值对象；影响指标为 `null` |
| `criterion` | 频谱连续越阈判据（`min_ratio`、`min_minutes`） |
| `has_interval` | 影响指标是否带上下界 |
| `related_alert_ids` | 关联告警 ID 列表 |
| `priority` / `band_count` | 展示优先级、频段数 |
| `history[]` | `{time, value, breach_ratio}`（频谱）或 `{time, value}`（影响） |
| `predicted[]` | 同上；影响指标额外含 `lower`/`upper` |
| `forecast_window` | 预测窗口 |

序列均按 `max_points` 降采样，保留首尾点。

## 6. `data_quality` 与 `limitations`

`data_quality`：`data_status`（`ok`/`insufficient_data`）、`reason`、`effective_window`（历史窗口）、`history_window`、`forecast_window`、`sample_count`、`history_frame_count`、`predicted_frame_count`、`spectrum_series_count`、`impact_series_count`、`band_count`。

`limitations`：正常时包含“不是未来实测”“预警等级不代表发生概率”；有频谱时说明未来帧无置信区间；有影响区间时说明其为经验区间；无告警时说明“未命中不代表未来一定正常”；有方案时附方案效应窗口说明与免责声明。数据不足时说明不能据此判断未来一定没有风险。

## 7. 展示层适配（`agent_v2/presentation.py`）

- `forecast` 加入 `_TOOL_PRIORITY` 首位，`_TOOL_LABELS["forecast"]="预测研判"`。
- `verdict`：
  - 数据不足：`status="insufficient_data"`、`label="预测数据不足"`。
  - 有告警：`status="performance_warning"`，`severity=risk.level`，单条时 `label="<AP> 预计<弱覆盖|拥塞>风险"`，多条为“预测窗口内 N 项越阈风险”；`summary` 前缀预测窗口。
  - 无告警：`status="normal"`、`severity="none"`、`label="<对象> 预测窗口未命中越阈风险"`。
  - `confidence_note` 取 `uncertainty.confidence_note`。
- `facts`：
  - 频谱：功率取 `predicted_min`（`stat=min`，标签“预测最低频谱功率”），占用率取 `predicted_max`（`stat=max`，标签“预测最高频谱占用率”）；带阈值与 `period="forecast_window"`；关联 high/critical 告警或本身越阈判 `critical`，否则越阈/告警判 `warning`，其余 `normal`。
  - 影响指标：`predicted_mean`，`stat=mean`，`assessment="not_judged"`，标签“<目标> <指标> 预测均值”。
  - 无 metrics 时用告警时段兜底；最多 6 条。
- `plans`：透传方案保持展示层格式则直接复制，否则经 `_plan_from_v1` 映射；无 `target_ap` 时用唯一告警对象补全；统一 `source="forecast"`、`evidence_ids=[eid]`。
- `plan_absent_reason`：优先取 `data.plan_absent_reason`。
- `data_quality`：`effective_window` 取历史窗口，不把未来 `forecast_window` 误判为 `clipped`；`sample_count` 透传。
- `evidence_meta`：标题“<AP> 预测研判”；`window` 为预测窗口；摘要以“预测窗口 <start>~<end>：”开头；目标从 `metrics` 推断。

## 8. 图表扩展（前端接入注意）

`build_charts` 在所有图表保留 `kind/object_type/object_id/metric/window/evidence_ids` 的基础上，按类型挂载 `series`：

| `kind` | 来源工具 | `series` 内容 |
| --- | --- | --- |
| `forecast_coverage` | `forecast` | `{history, predicted, forecast_window}`；图表额外字段 `series_id/source/unit/threshold/criterion/related_alert_ids/band_count/forecast_window` |
| `forecast_trend` | `forecast` | 同上；额外字段 `has_interval` |
| `trend` | `fault_diagnosis` | 有 `hourly_trend` 时内嵌该序列 |
| `comparison` | `compare_windows` | `{current_window, baseline_window, metrics[]}` |
| `spectrum` | `query_spectrum` | `{bands, thresholds, threshold_counts, scope}` |
| `user_impact` | `analyze_user_impact` | `{counts, per_ue[:200], per_ue_total, effects}` |
| `hypothesis` | `run_registered_test` | `{hypothesis_id, title, status, metrics, support_evidence[:20], refute_evidence[:20], missing_info[:10], window}` |

前端注意：

1. `parseChart` 需保留 `series` 及上述扩展字段，不要只挑固定键。
2. `PERIOD_LABELS` 增加 `forecast_window: "预测窗口"`。
3. 数据不足时 `charts` 为空数组，不渲染空图。
4. `forecast_coverage` 的 `predicted[]` 使用 `breach_ratio` 表示越阈频段比例；`threshold.value` 为功率 dBm 或占用率百分比。

## 9. 接入要点（程思源 / 后端编排）

1. `TOOLS` 白名单增加 `forecast`，预测工具返回的 `data` 统一走 `build_forecast_summary(...)`。
2. 如调用 `/api/forecast/plans`，将其返回的 `data` 传入 `plans_payload`；返回列表或 `{data: ...}` 均可。
3. 预测窗口是未来时间，校验器不要按历史 `data_range` 判 `40901`/越界；预测值不参与“实测数值”校验，只校验结构、窗口、阈值口径与引用。
4. 证据需严格区分：历史实测（`history`、`observed_*`）、未来预测（`forecast_window`、`risk_state=predicted`）、方案仿真（`plans/simulation`，说明经验外推）。
5. 数据不足按 `insufficient_data` 透传，不重试编造。

## 10. 验证

```bash
python3 -m unittest tests.test_forecast_v2 -v
python3 -m unittest discover -s tests -t .
```

- 云主机（对齐远端 `main` `bc2725f`）：`tests.test_forecast_v2` 10 项全部通过；全量 309 项中 304 项通过，失败 5 项均集中在 `tests/test_tool_window_fields.py`，原因是云主机克隆未包含被 gitignore 的 `data/` 网络表/频谱表（测试依赖 2026-01 演示数据），与本次改动无关。
- 真实校园数据结果（Windows 端、2026-01-02 14:12、历史 60 分钟、horizon 180）记录：preview `ready`，1 条告警、6 组频谱、2 个影响指标；接 `/api/forecast/plans` 后 summary 为 `risk.level=high`、8 条 series、2 个 plans；展示层 `performance_warning / AP-03 预计弱覆盖风险 / high`、6 facts、2 plans、8 charts（6 `forecast_coverage` + 2 `forecast_trend`，预测点 60/36）。云主机无 `data/`，未复跑该真实数据联调。
