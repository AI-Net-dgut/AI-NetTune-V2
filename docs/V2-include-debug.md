# V2 深度分析响应与验收

仅影响 POST /api/v2/agent/chat 的 HTTP 返回。V1、工具执行、证据校验规则和内部 analyze() 的完整结果保持不变。

## 默认请求

```json
{
  "scenario": "校园",
  "message": "仅查询 AP-01 的 RSRP 均值",
  "window_start": "2026-01-03 09:00:00",
  "window_end": "2026-01-03 10:00:00"
}
```

请求体省略 include_debug 或传布尔值 false 时返回精简结果。传字符串、数字或 null 会触发参数校验。

- 保留 code、message、data。先检查 code 和 data.status。成功时按 presentation.verdict、facts、causes、limitations、recommendations、data_quality、coverage 渲染。不要再依赖 answer_validation.metrics.checks。
- 保留 answer、plans、plan_absent_reason、charts。answer 为原有校验后文本，可能含引用编号。evidence 保留 id、tool、status、cited 和可读元数据，页面只使用可读信息，不显示技术编号。
- answer_validation.ok 表示核对通过。过渡期保留 retry_count，普通响应另有 answer_validation.revised。两种模式兼容写法为 data.answer_validation?.revised ?? (data.retry_count > 0)。仅成功时显示“自动修订后核对”。
- code=0 且 verdict.status=insufficient_data 时显示数据不足，不显示方案。40901、40902 时 answer 为空，普通响应可用 answer_validation.reason 提示用户，禁止回退到标准分析。其他异常沿用现有 HTTP 错误结构，data 可能为 null。

## 开发验收

在同一 JSON 请求体中加布尔字段 "include_debug": true。保留原字段路径，包括 steps、tool_calls、hypotheses、hypothesis_summary、initial_violations、versions、evidence[].versions 和完整 answer_validation。无需读取 data.debug。没有新增模型原始输出或密钥。

开关控制返回内容，不具备身份验证功能。默认允许显式请求调试详情。在对外部署时将服务环境变量 NETTUNE_V2_DEBUG_ENABLED 设为 0 并重启，此时显式 true 也只返回普通结构。详细验收应在允许调试的本地环境运行。不能把普通响应视作脱敏结果。

## 验收步骤

- scripts/check_v2_debug.py 使用同一份固定决策结果比较两种视图，核对正文、展示、方案、图表及修订提示。
- scripts/check_v2_debug.py --llm 发两次独立请求，可能产生费用，只核对各自的响应契约。两个模型答案和字节数可以不同。
- check_v2_api、check_v2_ap03、check_v2_joint、check_v2_p1、check_v2_stability 的真实分析请求显式索取明细。反向窗口仍按普通请求测试。历史 --recheck 可复核升级前后的完整报告。
- 联调时确认关键数据卡、自动修订提示、无数据提示、失败提示均正常。报告只保存在本机。
