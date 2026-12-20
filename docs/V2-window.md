# V2 单时段证据核对

依赖上一版 KPI 校验。覆盖 agent_v2/orchestrator.py，新增其余文件。保留现有 answer_validator.py 与 metric_validator.py。无需修改 main.py。

## 调用约定

入口解析好相对时间后，将项目本地时钟下的完整时间传入 run。为避免不同工具使用各自默认值，规划器发给两个工具的 arguments 也应显式携带相同的 win_start 和 win_end。本版检测偏差，不替调用方修改参数。

```python
ctx = {"win_start": "2026-01-03 09:00:00", "win_end": "2026-01-03 10:00:00"}
result = agent.run("分析校园网络", context=ctx)
```

- 单窗口工具：校验已引用且成功的 `query_kpi`、`fault_diagnosis`、`query_spectrum`、`get_topology`、`get_heatmap`、`run_registered_test`、`simulate_plan_candidates`、`analyze_user_impact`。缺少结构化时间时，只识别两端均有完整日期和时分的区间，例如 2026-01-03 09:00 至 2026-01-03 10:00。单日期、昨天、最近一小时等表达需上游解析。
- 双窗口工具：`compare_windows` 单独校验当前窗口与历史基准窗口。当前窗口必须与页面上下文一致；基准窗口可以是显式传入的 `baseline_start/baseline_end`，也可以是后端推断的“当前窗口之前紧邻的等长时段”；两个窗口都须完整落在支持范围内，回答中的完整时间区间只能是这两个窗口之一。`answer_validation.window.mode` 为 `single_window` / `dual_window` / `mixed`。
- `retrieve_cases` 不带时间窗口，仅作为历史参考线索，不能单独作为当前网络事实证据。
- 单时段模式会把回答中的完整区间当成查询窗口。回答若要描述子时段异常，当前版本可能误拦。无采样或越界证据暂不用于最终结论，包括引用它解释无数据的回答。
- 读取 answer_validation.window。passed 表示已提供的时间信息一致。checks 中 query_ref_only 只确认请求口径，bounds 表示窗口处于支持范围，effective_window 表示后端确认了分析区间。均不保证区间内每一分钟都有采样。not_checked 表示未核对。failed 对应 validation_failed，answer 为空。界面展示 violations，不应显示为空白或正常网络。
- 后端请保留 data.query_ref.start_time/end_time。故障研判继续提供 data.detail.data_range.start/end、range_notice 和 reason。建议两工具补充 data.effective_window.start/end（实际采用的分析区间，不是首末采样点）与 data.data_status（no_data 或 insufficient_data），KPI 另提供 data.data_range.start/end。网络表与频谱表单独定范围。当前 KPI 只有 query_ref 时无法证明部分越界或完整覆盖。
- 真实工具脚本针对仓库的 2026 年 1 月演示数据，使用固定决策并在本进程关闭 LLM。数据更换后同步调整案例日期。

## Windows CMD 验证

```bat
"D:\python\Python\Python313\python.exe" -m unittest tests.test_agent_v2 tests.test_orchestrator tests.test_evidence tests.test_llm_planner_evidence tests.test_answer_validator tests.test_metric_validator tests.test_window_validator -v
"D:\python\Python\Python313\python.exe" scripts\check_v2_window.py
```
