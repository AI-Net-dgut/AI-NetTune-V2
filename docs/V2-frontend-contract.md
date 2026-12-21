# 校园 V2 独立入口联调约定

保留默认 V1 的 /api/agent/chat、现有图表、方案、历史会话和预测。仅在用户主动选择 V2、校园场景且选定一个时间窗口时调用新接口。由工具推断对比基准，不增加第二组输入。已发送的 V2 请求失败时，展示本次失败原因，允许用户主动切回 V1。

## 请求

用 v2_main:app 启动。POST /api/v2/agent/chat，Content-Type 为 application/json。已有 /api 前缀的客户端只拼接 /v2/agent/chat。不要沿用 V1 的 session_id 和 current_time。

```json
{"message":"先研判网络故障，再核查 AP-01 是否弱覆盖","scenario":"校园","window_start":"2026-01-03 09:00:00","window_end":"2026-01-03 10:00:00"}
```

## 响应与交互

请求结束后一次性返回。等待时显示“分析中”，不模拟实时工具进度。按纯文本渲染回答、假设和违规原因。

- HTTP 200 且 code 为 0、data.status 为 success 时展示 data.answer。沿用 data.evidence、data.versions、data.answer_validation 和 data.tool_calls。以 evidence.id 关联步骤。cited 表示引用关系，不代表整个回答通过。
- HTTP 200 且 code 为 40901 时显示 data.answer_validation.violations，40902 表示步数耗尽。两者的 answer 均为 null。保留非零业务码的 data，避免通用请求封装提前抛错丢失校验信息。
- HTTP 400 检查参数，502 检查执行服务，503 检查模型配置。允许 data 为空。
- 下列四个新增字段均在 data 下。旧服务缺字段时隐藏对应面板。修订只改答案，不计入工具次数。retry_count 大于零表示尝试过修订，仅在成功返回时标记“已纠正”。
- 假设按 superseded_by 区分已被替代的旧记录，supersedes_id 指向上一条。统计包含旧记录。pending 为待核查，supported 为支持，refuted 为反驳，inconclusive 为证据不足。verifiable 为 false 表示外部核查建议。evidence_id 为 null 时禁用证据跳转。工具执行成功与假设成立是两个独立状态。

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
