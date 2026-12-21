# AI-NetTune V2 后端部署与异常/降级验收

> 适用范围：V2 单窗口分析接口 `POST /api/v2/agent/chat` 及其后端工具链（`v2_main:app`）。
> 基础数据与依赖准备沿用根目录 `DEPLOY.md` 第 1～3 节；本文只补充 V2 的启动、环境变量、降级矩阵和验收步骤。

## 1. 启动方式

在项目根目录执行（Windows PowerShell）：

```powershell
cd <项目根目录>
python -m pip install -r requirements.txt
$env:LLM_API_KEY = "sk-你的key"      # 不配置则 V2 聊天接口返回 503
python -m uvicorn v2_main:app --host 0.0.0.0 --port 8000
```

- `v2_main:app` 在 V1 `main:app` 上追加 V2 路由；V1 的 `/api/agent/chat` 和其余接口保持不变。
- 只启动 `main:app` 不会挂载 `/api/v2/agent/chat`。
- 需要固定数据范围时按 `DEPLOY.md` 设置 `NETTUNE_DATA_DIR` / `NETWORK_DATA_PATH` / `SPECTRUM_DATA_PATH`。
- 仿真配置默认写 `data/sim_config.json`；多实例并发验收时用 `NETTUNE_SIM_CONFIG` 指向独立文件。
- 历史案例默认写 `data/v2_cases.json`；可用 `NETTUNE_V2_CASES_PATH` 指向独立文件（写工具当前不对聊天接口开放，但可直接调用工具/测试）。

## 2. V2 相关环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `LLM_API_KEY` | 空 | 为空时 `/api/v2/agent/chat` 返回 503；V1 降级规则模板 |
| `LLM_URL` | DeepSeek 兼容地址 | OpenAI 兼容接口地址 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `NETTUNE_ENABLE_LLM` | `1` | 设为 `0` 时 V2 返回 503，用于纯确定性测试/降级验收 |
| `NETTUNE_DATA_DIR` | `<项目根>/data` | 数据目录整体位置 |
| `NETWORK_DATA_PATH` / `SPECTRUM_DATA_PATH` | 自动探测 | 单独指定网络表 / 频谱表 |
| `NETTUNE_SIM_CONFIG` | `<项目根>/data/sim_config.json` | 仿真配置持久化文件 |
| `NETTUNE_V2_CASES_PATH` | `<项目根>/data/v2_cases.json` | 历史案例库文件 |
| `NETTUNE_V2_ORCHESTRATOR` | `0` | V1 聊天内 V2 编排开关（不影响独立 V2 接口） |
| `NETTUNE_V2_MAX_STEPS` | `5` | V1 内嵌编排的最大步数（独立 V2 接口固定 `max_steps=5`） |

## 3. 启动后检查

```powershell
# 1) 基础健康检查（数据与能力）
curl.exe -s http://127.0.0.1:8000/api/health

# 2) 接口文档应包含 /api/v2/agent/chat
#    浏览器打开 http://127.0.0.1:8000/docs

# 3) 确定性测试（不调用大模型）
$env:NETTUNE_ENABLE_LLM = "0"
python -m unittest tests.test_v2_api tests.test_agent_v2 tests.test_orchestrator tests.test_evidence tests.test_llm_planner_evidence tests.test_answer_validator tests.test_metric_validator tests.test_window_validator tests.test_retry tests.test_tool_window_fields tests.test_v2_backend_extensions tests.test_v2_p1_modules tests.test_v2_p2_tools

# 4) 真实模型端到端联调（需要已启动 v2_main:app 且配置 LLM_API_KEY）
python scripts/check_v2_api.py

# 5) Prophet 运行环境自检（不依赖正在运行的服务）
python scripts/check_prophet.py --json
```

`/api/health` 重点看：

- `data.ok = true`，网络表与频谱表 `rows > 0`；
- `capabilities.llm_key_configured = true`（否则 V2 接口会 503）；
- `capabilities.kriging = true`（否则 `/api/data/heatmap` 降级为 `grid_mean`，`fallback_reason=kriging_unavailable`）；
- `capabilities.prophet = true` 且 `capabilities.prophet_runtime.done = true`、`ok = true`（否则接口 10 会降级为移动平均，按 `scripts/check_prophet.py --json` 排查）。

## 4. 异常与降级验收矩阵

| 场景 | 触发方式 | 期望结果 |
|---|---|---|
| 参数错误 | `scenario` 非校园、时间格式错误、窗口倒置、多余字段 | HTTP 400/422 参数校验失败，不进入编排 |
| 模型未启用/未配置密钥 | `NETTUNE_ENABLE_LLM=0` 或 `LLM_API_KEY` 为空 | HTTP 503，`code=50301`，`data=null` |
| 模型/规划器异常 | 模型服务不可用或规划器抛异常 | HTTP 502，`code=50201`，不返回未经验证答案 |
| 调用了未授权工具 | 规划器请求 `chat` 或写工具 `save_case` | HTTP 502，`code=50201`（工具未登录白名单/未注册） |
| 达到步数上限 | 连续 5 步仍不输出 final | HTTP 200，`code=40902`，`data.answer=null` |
| 回答校验失败 | 无证据引用、引用失败证据、数值/单位不符、窗口不符 | HTTP 200，`code=40901`，`data.answer=null`，`answer_validation.violations` 列出原因 |
| 网络表缺失 | 移走 `network_data_30d.csv` / 设置不存在的路径 | `/api/health` `data.ok=false`；V2 KPI/研判返回 `data_status=no_data`，最终校验失败 40901，不伪装成“网络正常” |
| 频谱表缺失 | 移走 `spectrum_7d.csv` | 启动告警；`query_spectrum` 返回 `data_status=no_data`、`range_notice` 写明未加载；KPI/研判仍可走网络表 |
| 窗口越界/裁剪 | 请求窗口超出数据支持范围 | 工具返回 `effective_window=null`（完全越界）或裁剪后窗口并带 `range_notice`；引用该证据的回答不能通过窗口校验 |
| 缺少 Prophet | 不安装 prophet 或临时目录不可写 | V1 时序预测 `method=moving_average`；V2 不依赖 Prophet |
| 缺少 PyKrige | 不安装 PyKrige | `get_heatmap` 返回 `method_name=grid_mean`、`fallback_reason=kriging_unavailable`；接口字段结构不变 |
| 窗口过长（热力图） | `get_heatmap` 窗口 > 24 小时 | 工具报错/执行失败，不占用 Kriging 长时间计算 |
| 案例文件只读 | 将 `NETTUNE_V2_CASES_PATH` 指向只读路径 | `save_case`/`review_case` 返回工具错误；检索仍可读已有案例 |

## 5. 当前验收基线

- 单元测试：`tests.test_v2_api`、`tests.test_agent_v2`、`tests.test_orchestrator`、`tests.test_evidence`、`tests.test_llm_planner_evidence`、`tests.test_answer_validator`、`tests.test_metric_validator`、`tests.test_window_validator`、`tests.test_retry`、`tests.test_tool_window_fields`、`tests.test_v2_backend_extensions`、`tests.test_v2_p1_modules`、`tests.test_v2_p2_tools` 共 135 项通过（另 `tests/test_heatmap_spatial.py` 7 项独立通过）。
- 工具注册：默认 registry 15 个工具，其中只读白名单 10 个：`query_kpi`、`fault_diagnosis`、`run_registered_test`、`compare_windows`、`simulate_plan_candidates`、`analyze_user_impact`、`retrieve_cases`、`query_spectrum`、`get_topology`、`get_heatmap`；写工具 `save_case`、`review_case` 不对聊天接口开放。
- 窗口校验：单窗口工具覆盖 `query_kpi`、`fault_diagnosis`、`query_spectrum`、`get_topology`、`get_heatmap`、`run_registered_test`、`simulate_plan_candidates`、`analyze_user_impact`；`compare_windows` 走双窗口规则（当前窗口 + 显式/推断基准窗口），真实数据独立冒烟均通过。`retrieve_cases` 仅作历史参考线索，需搭配当前窗口证据。
- 数据覆盖/异常返回：场景无采样返回 `data_status=no_data` 并在 `range_notice` 写明实际覆盖场景；采样行存在但指标全缺失（`compare_windows` / `simulate_plan_candidates`）或所有 UE 样本不足/无 `user_id`（`analyze_user_impact`）返回 `data_status=insufficient_data`，不得进入有效排名或用户影响结论。
- 真实数据冒烟（2026-01-03 09:00:00～10:00:00，AP-01）：频谱 3050 条采样/50 频段；拓扑 1 AP/3 UE/3 连接；热力图（RSRP）183 个采样点、504 个网格，`method=kriging`，`values` 与同序 `variance` 各 504 条，`fallback_reason=null`。
- 部署能力实测（本机 Python 3.14.3）：`/api/health` 返回 `capabilities.kriging=true`、`capabilities.prophet=true`、`capabilities.prophet_runtime={"done":true,"ok":true}`；`scripts/check_prophet.py --json` 返回 `sample_method=prophet`。

## 6. 仍无法在本地独立验收的部分

- 真实大模型多轮对话质量、提示词遵循与超时预算，需要配置有效 `LLM_API_KEY` 后跑 `scripts/check_v2_api.py` 验证。
- 前端对 V2 响应字段（`versions`、`answer_validation`、`evidence`）的展示联调，需要与前端同学确认。
- 组长侧是否把 P1/P2 新工具纳入其提示词/编排策略，需要双方联调确认；当前跨工具边界已通过统一 `query_ref / effective_window / data_range / data_status / range_notice / versions` 约定。