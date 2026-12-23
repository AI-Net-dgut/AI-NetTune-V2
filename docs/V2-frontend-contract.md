# 校园 V2 深度分析联调约定

保留默认 V1 的 /api/agent/chat、现有图表、方案、历史会话和预测。仅在用户主动选择“深度分析”、校园场景且选定一个时间窗口时调用新接口；历史回顾的时间窗同样可以使用深度分析。预测研判在用户选择“深度分析”时使用独立的 V2 预测接口，标准分析仍走原预测研判；预测快照来自 /api/forecast/preview。深度分析模式下直接输入未来问题也会先打开预测预览，再按当前分析模式完成研判。由工具推断对比基准，不增加第二组输入。已发送的深度分析请求失败时，展示本次失败原因，允许用户主动切回“标准分析”。

当前边界：V2 结果会写入浏览器“分析记录”页，可回放结论、可读证据、候选方案与建议；普通深度分析的当前窗口图表不随记录回放（与现有 V1 分析记录一致）。预测研判 V2 的图表序列随响应返回并保存在记录中，可在记录页回放。预测 V2 的接口契约见 [V2-forecast-bridge.md](V2-forecast-bridge.md)，数据契约见 [V2-forecast-data-contract.md](V2-forecast-data-contract.md)，剩余缺口见 [V2-backend-data-requirements.md](V2-backend-data-requirements.md) 第 9 节。

## 请求

用 v2_main:app 启动。POST /api/v2/agent/chat，Content-Type 为 application/json。已有 /api 前缀的客户端只拼接 /v2/agent/chat。不要沿用 V1 的 session_id 和 current_time。

```json
{"message":"先研判网络故障，再核查 AP-01 是否弱覆盖","scenario":"校园","window_start":"2026-01-03 09:00:00","window_end":"2026-01-03 10:00:00"}
```

## 响应与交互

请求结束后一次性返回。等待时显示“深度分析中”，不模拟实时工具进度。

用户主界面只保留“研判结论、关键数据、原因判断与限制”。工具步骤、证据索引、假设原始记录、校验明细、版本信息不再进入主界面；它们仍保留在响应中用于验收和复现。关键数据优先取后端补充的 `presentation.facts`，缺失时回退到 `answer_validation.metrics.checks` 中已核对的数值；结论、原因与限制同理优先取 `presentation`。回答正文中的 `E001` 引用编号在展示时去掉，失败时只展示用户能理解的失败原因。详细字段需求见 [V2-backend-data-requirements.md](V2-backend-data-requirements.md)。

为避免长篇回答与卡片重复，后端未提供 `presentation` 时，前端暂按 `【研判结论】/【判断依据】/【已核查假设】/【处理方案与仿真比较】/【限制说明】` 章节拆分 `answer`：结论留在研判页，判断依据由关键数据卡承担，假设由结构化假设记录承担，方案与限制说明移到“方案效果”页。没有章节标记时退化为“首段结论 + 折叠补充说明”。首屏关键数据优先展示当前假设指向的对象，其余数据折叠在“其余已核对数据”中。该处理是后端 `presentation` 到位前的过渡方案；提供 `presentation.verdict` 后前端不再以正文章节作为结论展示依据。

后端未返回 `presentation`（或部分字段缺失）时，按以下现有字段处理（兼容旧服务的回退路径）：

- HTTP 200 且 code 为 0、data.status 为 success 时，主界面把 data.answer 作为“研判结论”，把 `answer_validation.metrics.checks` 中已核对的数值转成“关键数据”卡，并只展示 `hypotheses` 中未被替代的记录作为“原因判断与限制”。`evidence`、`steps`、`versions` 和 `answer_validation.window` 保留给验收/复现，不进入主界面。
- HTTP 200 且 code 为 40901/40902 时 answer 为 null。前端不展示回答，只给出用户可理解的失败说明和“切换到标准分析”按钮；不展示违规原文，也不会自动切换分析方式。保留非零业务码的 data，避免通用请求封装提前抛错丢失校验信息。
- HTTP 400 检查参数，502 检查执行服务，503 检查模型配置。允许 data 为空；界面只显示用户可理解的错误，不显示 `v2_main`、HTTP 状态码等开发排查信息。
- 修订只改答案，不计入工具次数。成功且 retry_count 大于零时，结论卡显示“自动修订后核对”；`steps` 和 `initial_violations` 不进入主界面。
- 假设按 superseded_by 区分已被替代的旧记录，supersedes_id 指向上一条。主界面排除 superseded_by 非空的旧记录。pending 为待核查，supported 为支持，refuted 为反驳，inconclusive 为证据不足。verifiable 为 false 时显示“需补充外部数据”。工具执行成功与假设成立仍是两个独立状态。

## presentation 前端适配（2026-12-21）

后端返回 `data.presentation` 时前端优先使用，按字段缺失回退；旧服务不返回 `presentation` 时行为与上一版完全一致。

| presentation 字段 | 展示位置 |
| --- | --- |
| `verdict.status/label/severity/current_state/summary/confidence_note` | 结论卡：标题与状态徽标、严重程度、当前状态、结论摘要与可信度说明 |
| `facts[]` | 关键数据卡：`object_id`、`label/metric`、`value+unit`、`threshold`、`assessment`、`stat/period/sample_count`；首屏最多 6 项，其余折叠在“其余已核对数据”中 |
| `causes[]` | 原因判断与限制：`statement`、`status`、`rationale`、每条原因的 `limitations` |
| `limitations[]` | 原因与限制下方的分析限制列表；仅在问题研判页展示，方案效果页不重复同一列表 |
| `data_quality` | 结论卡下方提示（`data_status` 非 ok 或 `range_notice` 非空时） |
| `coverage` | 折叠的“本次核查范围”（已核查/未核查） |
| `recommendations[]` | “方案效果”页：结构化文字建议 |
| `answer` | 有结构化结论时作为折叠的“查看模型详细说明”，不再按【章节】解析；无结构化 verdict 时才用于结论回退 |

组长确认的第一版顶层字段（与 `presentation` 并列）：

| 顶层字段 | 展示位置 |
| --- | --- |
| `plans[]` | “方案效果”页只读展示候选方案：名称、目标 AP、参数前后值、效果前后值与变化、理由、前提、风险；多方案可切换查看；参数编辑与仿真交互仍使用标准分析 |
| `plan_absent_reason` | 无候选方案时展示原因；优先于旧的 `presentation.plan_absent_reason` |
| `charts[]` | 用于初始化当前窗口 V1 图表的视图、对象和指标，并校验图表引用的窗口；图表数据仍复用当前已加载采样；超出加载窗口的引用暂不渲染 |
| `evidence[].title/summary/window/data_status/targets` | 仅已引用且 `title`/`summary` 有值的证据以折叠“查看证据来源”展示；不显示证据编号 |

回退规则：

- 有 `verdict` 用结构化结论；否则沿用 `answer` 章节解析（无章节时首段结论）。
- `facts` 非空用 `presentation.facts`；否则用 `answer_validation.metrics.checks`。
- `causes`/`limitations` 任一非空用结构化原因；否则用有效 `hypotheses`。
- 方案页优先展示 `data.plans`；其次 `presentation.recommendations`；两者都无内容时展示 `data.plan_absent_reason`（兼容旧的 `presentation.plan_absent_reason`）；仍无则解析 `answer` 的方案章节。
- 证据可读字段有值时展示；缺失时保持隐藏。所有情况下都不展示 E 编号、工具步骤、版本与校验明细。

## 数据不足（code=0）

- 无数据或样本不足时，接口返回 HTTP 200、`code=0`、`data.status=success`、`data.message="数据不足"`、`presentation.verdict.status=insufficient_data`；`answer` 是程序生成的说明，不采用模型原文。
- 前端状态徽标显示“证据不足”，结论卡标题为“数据不足”，摘要、可信度说明、数据质量提示和核查范围来自 `presentation`；`answer_validation.metrics.status=not_checked` 时来源标注“未核对”，不得显示“已核对”。不渲染当前窗口图表；方案页显示 `data.plan_absent_reason`。
- 真正的回答校验失败仍是 40901：隐藏回答，给出用户能理解的提示，并允许手动切回标准分析。

## 当前窗口图表复用

- 本节仅适用于普通深度分析。预测研判 V2 使用响应内的预测序列，见下文“预测研判 V2”；预测图表缺失时不得回退到当前窗口历史实测图。
- 深度分析成功且工作台已加载的窗口数据与 V2 请求窗口一致时，复用 V1 的 `DiagnosisCharts` 渲染指标趋势、覆盖热力图、连接关系、对象对比。
- 优先取 `data.charts` 中窗口与当前已加载数据匹配的首项：按 `kind` 初始化视图，按 `object_id`/`metric` 初始化对象与指标；同一响应还有对象对比引用时，默认对比对象类型跟随引用。没有匹配引用（包括 `charts` 为空数组或缺失）时回退到 `presentation.verdict.target`、`presentation.facts[].object_id/metric`，再回退为全网和默认指标；只要 V2 成功且当前窗口数据可用，当前窗口图表仍会展示。
- `charts` 中窗口超出当前已加载范围的引用暂不用于初始化；这类图表的序列等待后端提供后再展示，但当前窗口仍按已加载数据回退显示。
- 不发起新的 V1 查询：隐藏“查询范围热力图/连接”按钮；图表交互（对象、指标、视图切换）只基于已加载数据。

检查：`node frontend/scripts/check-v2-assistant.cjs` 覆盖 `presentation` 解析、部分缺字段回退、可读证据、顶层 `plans/charts/plan_absent_reason`、数据不足状态、SSR 渲染与旧响应兼容。

## 预测研判 V2（2026-12-23）

- 入口与模式：预测弹窗和“交给AI详细研判”沿用原流程，先由 `POST /api/forecast/preview` 取得 `data.id`。进入预测研判后仍显示“标准分析 / 深度分析”切换：标准分析继续调用原 `/api/forecast/analyze`，深度分析才调用 `POST /api/v2/agent/forecast/chat`。示例预测、缺少预测快照编号或预测状态为 `unavailable` 时禁用深度分析并显示原因；用户不主动切换时不会自动换用另一条预测研判链路。
- 直接输入：在深度分析模式下输入“预测未来120分钟……”等未来问题时，工作台固定当前时刻并打开预测预览，预览完成后按当前模式进入预测研判；历史回顾期间仍禁用未来预测。V2 模式下这类预览不额外写“预测预览”问题记录，handoff 后由预测研判记录作为问题级记录保存；当前窗口暂无采样时，未来问题仍可进入预测预览。
- 请求：`message`、`scenario`（校园，取当前场景）、`forecast_id`（预览返回的 `data.id`）、可选 `alert_id`、可选 `target_window`（`start`/`end`），并显式传 `include_debug: false`。不传 `base_time`、`horizon_minutes`、`session_id`、`current_time` 或 `window_start/window_end`；追问沿用同一个 `forecast_id` 与所选风险、关注时段。
- 展示：沿用 `data.presentation`、`data.plans`、`data.plan_absent_reason`，复用 V2 结论卡、证据来源和候选方案组件；预测口径下结论卡标注“预测研判结论”“AI 预测研判”，来源核对显示“预测依据已核对”（数据不足时显示“未核对”）。方案只读展示，参数编辑与仿真交互使用标准分析；方案效果注明按历史基线仿真估算，不是未来实测。预测口径/分析限制只在问题研判页展示，方案效果页不重复同一列表，仅保留方案说明与仿真口径提示。
- 预测与历史证据：预测研判可能同时返回 `E001` 预测快照，以及 `query_spectrum` / `query_kpi` 的历史核查证据（口径见 [V2-forecast-review.md](V2-forecast-review.md)）。前端继续按 `evidence[].title/summary` 在“查看证据来源”展示，历史证据不进入预测关键数据卡，也不改变风险等级或方案排序；历史指标只作为辅助说明和限制。选择某个告警时，整窗统计卡按后端规则隐藏，避免把全窗均值当作子窗口预测。
- 预测图表：只读取本响应 `data.charts[]` 中 `forecast_coverage` / `forecast_trend` 的 `series`。`series.history` 画实线“历史实测”，`series.predicted` 画虚线“未来预测”；`breach_ratio` 在提示中显示越阈频段比例，`lower/upper` 存在时画经验区间，`threshold` 画阈值线。预测图表不复用 `DiagnosisCharts`，也不读取工作台当前窗口数据。`charts` 缺失、为空数组、只有历史点或缺少可用预测点时，宁可不画并提示未返回预测序列，绝不回退历史实测图表。
- 失败：`409`/`40903` 表示预测快照失效，保留后端提示并提供“重新预览预测”；`40001`（对象/告警不匹配）和 `40002`（关注时段越界）保留后端提示，用户通过“调整预测范围”回到预测预览重新选择告警/时段；`502`/`503`、`50302` 等沿用后端可读消息。失败时展示本次失败原因，不自动切换分析方式；用户可重试或手动切到标准分析。
- 数据不足：`code=0` 且 `presentation.verdict.status=insufficient_data` 时展示“预测数据不足”，来源标注“未核对”，不渲染预测图表，方案页显示 `plan_absent_reason`。
- 记录：预测研判 V2 以 `kind=forecast-analysis`、`mode=v2` 写入“分析记录”，`payload` 保留 `v2`、完整响应、错误信息及预测上下文（`forecast_id`、基准、历史/预测窗口、关注时段、所选风险）。历史页使用预测口径回放结论、可读证据、候选方案与预测图表；预测图表序列来自保存的响应，因此可回放。旧 V1 预测研判记录仍按原样显示。
- 快照保护：预测研判交接后，后台预测摘要停止再预览同一预测快照，预测研判进行中“预测预警/调整预测范围”入口禁用，完成后恢复。否则历史核查耗时期间同 ID 预览会覆盖缓存，导致 `40903`“预测快照已变化”。

检查：`node frontend/scripts/check-v2-assistant.cjs` 覆盖预测接口请求字段、预测图表序列解析与不回退、预测口径渲染、方案页不重复展示分析限制、快照失效响应、记录保存/搜索，以及 V2 示例中的未来问题识别；浏览器验收另覆盖历史核查证据展示、对象不匹配、快照保护和直接未来问题入口。

## data 新字段示例（节选）

```json
{
  "steps": [
    {"step":1,"tool":"fault_diagnosis","status":"success","evidence_id":"E001"},
    {"step":2,"tool":"run_registered_test","status":"success","evidence_id":"E002"}
  ],
  "initial_violations": [],
  "hypotheses": [
    {"hypothesis_id":"h-12345678","statement":"AP-01 存在弱覆盖","test_id":"weak_coverage","test_name":"弱覆盖检验","status":"refuted","verifiable":true,"evidence_id":"E002","supersedes_id":null,"superseded_by":null}
  ],
  "hypothesis_summary": {
    "total":1,"by_status":{"pending":0,"supported":0,"refuted":1,"inconclusive":0},"external_suggestions":0
  }
}
```

initial_violations 为字符串数组，未启动修订时为空。没有假设时 hypotheses 为空数组，统计各项为 0。步骤仅含工具调用摘要，不含完整参数、原始结果和模型内部推理。
