# 校园 V2 深度分析联调约定

保留默认 V1 的 /api/agent/chat、现有图表、方案、历史会话和预测。仅在用户主动选择“深度分析”、校园场景且选定一个时间窗口时调用新接口；历史回顾的时间窗同样可以使用深度分析，预测研判继续使用标准分析。由工具推断对比基准，不增加第二组输入。已发送的深度分析请求失败时，展示本次失败原因，允许用户主动切回“标准分析”。

当前边界：V2 结果暂不写入“分析记录”页，分析记录和回放仍只覆盖 V1；如需保存/回放 V2 结果，需要前端补充记录持久化与展示。预测 V2 的前提条件见 [V2-backend-data-requirements.md](V2-backend-data-requirements.md) 第 9 节。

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
| `limitations[]` | 原因与限制下方的分析限制列表 |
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

- 深度分析成功且工作台已加载的窗口数据与 V2 请求窗口一致时，复用 V1 的 `DiagnosisCharts` 渲染指标趋势、覆盖热力图、连接关系、对象对比。
- 优先取 `data.charts` 中窗口与当前已加载数据匹配的首项：按 `kind` 初始化视图，按 `object_id`/`metric` 初始化对象与指标；同一响应还有对象对比引用时，默认对比对象类型跟随引用。没有匹配引用（包括 `charts` 为空数组或缺失）时回退到 `presentation.verdict.target`、`presentation.facts[].object_id/metric`，再回退为全网和默认指标；只要 V2 成功且当前窗口数据可用，当前窗口图表仍会展示。
- `charts` 中窗口超出当前已加载范围的引用暂不用于初始化；这类图表的序列等待后端提供后再展示，但当前窗口仍按已加载数据回退显示。
- 不发起新的 V1 查询：隐藏“查询范围热力图/连接”按钮；图表交互（对象、指标、视图切换）只基于已加载数据。

检查：`node frontend/scripts/check-v2-assistant.cjs` 覆盖 `presentation` 解析、部分缺字段回退、可读证据、顶层 `plans/charts/plan_absent_reason`、数据不足状态、SSR 渲染与旧响应兼容。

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
