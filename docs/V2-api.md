# 校园单窗口分析接口联调

在项目根目录启动 `python -m uvicorn v2_main:app --host 127.0.0.1 --port 8000`。本机联调使用同一后端进程。原 POST /api/agent/chat 保留。单独运行 main:app 只启动原路由。调用 V2 会使用模型额度，暂不对外开放。

## POST /api/v2/agent/chat

请求为 application/json。页面提供明确的模拟时间，不使用电脑系统日期。仅支持校园、单次独立问题、KPI 查询与故障研判。暂不传 session_id、current_time、密钥或模型配置。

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

## 分工

程思源负责路由、编排、校验与异常处理。后端同学保留 query_ref、detail.data_range、range_notice，确认 effective_window 和 data_status 的补充进度。前端同学先联调输入、加载状态、回答、引用和错误显示。三方先核对示例窗口的 RSRP，再验证越界故障研判。模型自行选择工具，确定性越界测试请使用 scripts/check_v2_window.py。
