# 校园预测研判接入

同一进程先调 POST /api/forecast/preview，取 data.id。再调 POST /api/v2/agent/forecast/chat。勿把历史观测请求直接转发到此入口。仅本次预览有效，单进程运行。服务重启、缓存淘汰后重新预览。

```json
{
  "message": "预测窗口内有哪些风险和方案？",
  "scenario": "校园",
  "forecast_id": "替换为预览返回的 data.id",
  "include_debug": false
}
```

可选 alert_id 和 target_window（start、end 均为 YYYY-MM-DD HH:mm:ss）。不接受客户端指定 base_time 或 horizon_minutes。子窗口筛选相交风险和方案，保留全窗图表，隐藏整窗统计卡。历史、未来、方案仿真分开解释。未指定告警时沿用原方案服务选取首个相交告警。前端保留 charts[].series，空图表时不要回退到历史实测。

工具仅在预测请求内注册。模型选择有依据的句子，最多一次格式修订，未启用或失败时按固定顺序展示。模型不生成数值，不执行配置。answer_validation.ok 表示上下文、风险标识及来源选择检查完成，不表示预测准确率。普通响应使用现有精简字段，调试模式检查 answer_validation.mode 为 llm 或 rules。

数据不足返回 code=0 和 presentation.verdict.status=insufficient_data，方案和图表为空。400 表示场景、时段或告警不匹配，409/40903 要求重新预览，503/50302 表示摘要模块未安装，502 表示依赖或数据契约异常。请求结构错误沿用主应用校验。

从根目录运行 python scripts/check_v2_forecast_bridge.py 验证算法与展示层。启动 v2_main:app 后加 --llm 验证本机 8000 端口，需要模型密钥和允许调试。参考样例为校园 2026-01-02 14:12，历史 60 分钟，未来 180 分钟。数据变化时请核实样例预期。

前端接入（2026-12-23）：预测研判仍先走 /api/forecast/preview。预测弹窗进入工作台后，分析模式选择“深度分析”时调用本接口；深度分析模式下直接输入未来问题也会先打开预测预览，再按当前模式调用本接口。图表只消费响应内 charts[].series，缺失或没有预测点时不回退历史实测图。记录以 forecast-analysis + mode=v2 保存响应和预测上下文，历史页可回放预测图表。字段与交互细节见 docs/V2-frontend-contract.md “预测研判 V2”一节。
