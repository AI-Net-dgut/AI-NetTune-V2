import { endStateLabels, windowAssessmentLabels } from '../services/userExperience';
import type { ReactNode } from "react";
import { useContext, useEffect, useRef, useState } from "react";
import { createPortal } from 'react-dom';
import { WorkspacePresentationContext } from '../pages/workbench/WorkspacePresentationContext';
import type useNetworkQuery from "../hooks/useNetworkQuery";
import type { DashboardData, MetricKey, QueryScope, SpatialMapData } from "../types/backend";
import type { ForecastHandoff } from "../forecast/types";
import { scopeLabel } from "../services/backend";
import ManagementModule from "../components/management/ManagementModule";
import ForecastComparePanel from "../components/charts/ForecastComparePanel";
import type { ManagementHandle } from "../components/management/preparePlan";
import DiagnosisReply, { ReplyText } from "./DiagnosisAnswer";
import DiagnosisCharts from "./DiagnosisCharts";
import UserTrendChart from "./UserTrendChart";
import { userMetricForEvidence } from "./causeEvidence";
import type { EvidenceSelection, EvidenceView } from "./DiagnosisCharts";
import { sameQueryScope } from "./diagnosisModel";
import { hasHistoryTimeHint } from "../replay/historyQuestion";
import { needsFutureForecast } from "../replay/analysisSnapshot";
import TimeSelectionGuide from "../replay/TimeSelectionGuide";
import V2Diagnosis from "../v2/V2Diagnosis";
import V2Plan from "../v2/V2Plan";
import { V2_EXAMPLES } from "../v2/examples";
import { resultStatus } from "../v2/presentation";
import type { AnalysisMode, V2AnalysisView } from "../v2/useV2Analysis";
import "./QueryPanel.css";

const V2_CHART_METRICS: Record<string, MetricKey> = {
  RSRP: "rsrpDbm",
  SINR: "sinrDb",
  "吞吐量": "throughputMbps",
  throughput: "throughputMbps",
  "PRB": "resourceUtilizationPct",
  "PRB 利用率": "resourceUtilizationPct",
  "时延": "latencyMs",
  latency: "latencyMs",
  "丢包率": "packetLossPct",
  packet_loss: "packetLossPct",
};
const V2_CHART_VIEWS: Record<string, EvidenceView> = {
  trend: "trend",
  coverage: "coverage",
  connections: "connections",
  comparison: "comparison",
};
function metricKeyFromV2(metric: string | undefined): MetricKey | undefined {
  if (!metric) return undefined;
  return V2_CHART_METRICS[metric] ?? V2_CHART_METRICS[metric.toUpperCase()];
}

const EXAMPLES = [
  { label: "全网异常", hint: "分析异常原因并比较方案", question: "分析当前网络异常及原因，给出处理方案并比较仿真预计效果" },
  { label: "处理优先级", hint: "判断哪个 AP 最需要处理", question: "分析哪个 AP 的异常最需要处理，说明原因，给出方案并比较预计效果" },
  { label: "弱覆盖", hint: "分析弱覆盖原因并比较方案", question: "分析弱覆盖异常的区域及原因，提出方案并比较预计覆盖效果" },
  { label: "AP 拥塞", hint: "分析拥塞原因与负载变化", question: "分析 AP 拥塞异常及原因，提出方案并比较预计负载变化" },
  { label: "连接分配", hint: "分析连接分配与体验变化", question: "分析用户连接分配异常及原因，提出调整方案并比较预计用户体验" },
  { label: "未来风险", hint: "预测未来120分钟风险", question: "预测未来120分钟可能出现的网络风险，说明依据并给出预防方案" },
];
const FORECAST_EXAMPLES = [
  { label: "风险原因", hint: "解释可能原因与判断限制", question: "针对所选预测风险，解释可能原因与判断限制" },
  { label: "支持证据", hint: "列出支持证据与反面疑点", question: "所选预测风险有哪些支持证据和反面疑点" },
  { label: "影响范围", hint: "判断影响对象与预计时间", question: "所选预测风险可能影响哪些AP或用户，预计何时发生" },
  { label: "预防方案", hint: "给出预防方案与适用条件", question: "针对所选预测风险，给出可采取的预防方案和适用条件" },
  { label: "方案对比", hint: "比较预防方案效果与代价", question: "对比所选预测风险的预防方案，说明预期效果与代价" },
  { label: "不确定性", hint: "说明不确定性及补充证据", question: "所选预测风险有哪些不确定性，还需要补充哪些证据" },
];

export default function QueryPanel({ analysisMode, onAnalysisModeChange, v2, v2Available, v2UnavailableReason = "",
  query, scenario, window: scopeWindow, disabled, data,
  spatial = null, spatialPending = false, spatialError = "", onSpatialRetry = () => {}, focusedApId = null,
  dataLoading = false, dataError = "", replay, onSubmitAnalysis, referenceControls, analysisNotice = "",
  onOpenForecast, forecastDisabled = false, forecastLabel = "查看未来风险", forecastAlertCount = 0, forecastResultTime, forecastReview,
  forecastContext, forecastPending = false, forecastFailed = false, onForecastQuestion, onLeaveForecast,
  prefillQuestion = "",
}: {
  analysisMode: AnalysisMode;
  onAnalysisModeChange: (mode: AnalysisMode) => void;
  v2: V2AnalysisView;
  v2Available: boolean;
  v2UnavailableReason?: string;
  query: ReturnType<typeof useNetworkQuery>; scenario: string; window?: QueryScope; disabled: boolean;
  data: DashboardData | null; spatial?: SpatialMapData | null; spatialPending?: boolean; spatialError?: string;
  onSpatialRetry?: () => void; focusedApId?: string | null;
  dataLoading?: boolean; dataError?: string; referenceControls?: ReactNode; analysisNotice?: string;
  onOpenForecast?: () => void; forecastDisabled?: boolean; forecastLabel?: string; forecastAlertCount?: number; forecastResultTime?: string; forecastReview?: ReactNode;
  forecastContext?: ForecastHandoff; forecastPending?: boolean; forecastFailed?: boolean;
  onForecastQuestion?: (message: string) => string; onLeaveForecast?: () => void;
  /** 点案例时预填的问题：**只填进输入框，不自动发送**（用户仍可改写） */
  prefillQuestion?: string;
  replay?: { playing: boolean; currentTime: string; analysisTime: string | null; hasCurrentData?: boolean; viewTime?: string; mode?: "live" | "analysis" | "history"; canAnalyzeQuestionTime?: boolean; onFreeze?: () => void; onExit?: () => void };
  onSubmitAnalysis?: (message: string, preserveDiagnosis: boolean, retry: boolean) => Promise<void>;
}) {
  const workspace = useContext(WorkspacePresentationContext);
  const forecastMode = Boolean(forecastReview);
  // 切换任务/所选预警时不沿用另一任务的草稿，避免“当前网络”被带进预测提问框。
  const draftKey = forecastMode ? `forecast:${forecastContext?.result.id}:${forecastContext?.alertId}:${forecastContext?.targetWindow?.start}:${forecastContext?.targetWindow?.end}` : 'network';
  const [draftState, setDraftState] = useState({ key: draftKey, text: '' });
  const draft = draftState.key === draftKey ? draftState.text : '';
  const setDraft = (text: string) => setDraftState({ key: draftKey, text });
  const [sendNoticeState, setSendNoticeState] = useState({ key: draftKey, text: '' });
  const sendNotice = sendNoticeState.key === draftKey ? sendNoticeState.text : '';
  const setSendNotice = (text: string) => setSendNoticeState({ key: draftKey, text });
  const [evidenceSelection, setEvidenceSelection] = useState<(EvidenceSelection & { diagnosisId: number; requestId: number }) | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // 点案例后把问题填进输入框（只填不发送）；预填是"响应用户点击"的一次性同步动作，
  // 不会引起级联渲染，故对这条规则做定向豁免。
  useEffect(() => {
    if (!prefillQuestion || forecastMode) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setDraftState({ key: draftKey, text: prefillQuestion });
    setSendNoticeState({ key: draftKey, text: '' });
  }, [prefillQuestion, forecastMode, draftKey]);
  const managementRef = useRef<ManagementHandle>(null);
  const followingLive = replay?.mode ? replay.mode === "live" : Boolean(replay?.playing);
  const historical = replay?.mode === "history";
  const v2Selected = analysisMode === "v2";
  const v2Mode = analysisMode === "v2" && !forecastMode;
  const activePending = v2Mode ? v2.pending : query.pending;
  const activeError = v2Mode ? v2.error : query.error;
  const v2ResultStatus = v2.result ? resultStatus(v2.result) : null;
  const busy = disabled || query.pending || followingLive;
  const currentEmpty = replay?.hasCurrentData === false;
  const result = forecastMode ? null : query.result;
  const analysis = forecastMode ? null : query.diagnosisResult;
  const diagnosis = analysis?.diagnosis || null;
  const userResult = analysis?.subject ? analysis : result?.subject ? result : null;
  const scope = data?.scope || scopeWindow;
  const mismatch = Boolean(result && scope && !sameQueryScope(result.scope, scope));
  const analysisMismatch = Boolean(diagnosis && scope && !sameQueryScope(diagnosis.scope, scope));
  const userMismatch = Boolean(userResult && scope && !sameQueryScope(userResult.scope, scope));
  const currentEvidenceSelection = evidenceSelection?.diagnosisId === query.diagnosisId && evidenceSelection?.requestId === query.requestId ? evidenceSelection : null;
  const v2Data = v2.result?.data;
  const v2Presentation = v2Data?.presentation;
  const v2ChartRefs = v2Data?.charts ?? [];
  const v2LoadedChartRefs = data
    ? v2ChartRefs.filter(chart => !chart.window
      || (chart.window.start === data.scope.start && chart.window.end === data.scope.end))
    : [];
  const v2ChartReady = Boolean(
    v2Mode && data && data.metrics.length > 0
    && v2.result?.code === 0 && v2Data?.status === "success"
    && v2.window && sameQueryScope(v2.window, data.scope)
    && v2Presentation?.verdict?.status !== "insufficient_data",
  );
  const v2InitialChart = v2LoadedChartRefs[0];
  const v2FocusIds = [
    v2InitialChart?.object_id,
    v2Presentation?.verdict?.target,
    ...(v2Presentation?.facts ?? []).map(fact => fact.object_id),
    ...(v2Data?.hypotheses ?? []).flatMap(hypothesis => hypothesis.statement.match(/\b(?:AP|UE)-\d+\b/gi) ?? []),
  ].filter((id): id is string => Boolean(id));
  const v2FocusTarget = data
    ? v2FocusIds.find(id => data.nodes.some(node => node.id === id))
    : undefined;
  const v2FocusFact = (v2Presentation?.facts ?? []).find(fact => fact.object_id === v2FocusTarget)
    ?? v2Presentation?.facts?.[0];
  const v2FocusMetric = metricKeyFromV2(v2InitialChart?.metric) ?? metricKeyFromV2(v2FocusFact?.metric);
  const v2InitialView: EvidenceView = (v2InitialChart?.kind && V2_CHART_VIEWS[v2InitialChart.kind]) || "trend";
  const v2ComparisonRef = v2LoadedChartRefs.find(chart => chart.kind === "comparison");
  const v2CompareKind = v2ComparisonRef?.object_type === "ap" || v2ComparisonRef?.object_type === "ue"
    ? v2ComparisonRef.object_type
    : undefined;
  const v2ChartSelection: EvidenceSelection | undefined = v2ChartReady ? {
    id: v2.requestId,
    view: v2InitialView,
    ...(v2FocusTarget ? { objectId: v2FocusTarget } : {}),
    ...(v2FocusMetric ? { metric: v2FocusMetric } : {}),
    ...(v2CompareKind ? { compareKind: v2CompareKind } : {}),
  } : undefined;
  const dataStatus = dataLoading ? "数据加载中" : dataError ? "数据加载失败" : !data ? "当前范围暂无数据" : replay && !data.metrics.length ? "当前时刻暂无采样" : "";
  const v2Status = v2.pending ? "深度分析中…" : v2.error ? "深度分析未完成" : v2ResultStatus ? `深度分析 · ${v2ResultStatus.label}` : "深度分析";
  const status = forecastMode
    ? forecastPending ? "预测研判中…" : forecastFailed ? "预测研判未完成" : "预测风险研判"
    : dataStatus || (v2Mode ? v2Status : query.pending ? "正在分析" : currentEmpty ? "当前窗口暂无采样" : followingLive ? "实时跟随" : query.error ? "请求失败" : result ? "已返回" : historical ? "历史回顾，可提问" : replay ? "已固定，可提问" : "等待提问");
  const diagnosisQuestion = query.diagnosisQuestion || (result === analysis ? query.question : "");

  const questionTime = Boolean(replay?.canAnalyzeQuestionTime && (hasHistoryTimeHint(draft) || needsFutureForecast(draft)));
  // 未来问题在 V2 下会先打开预测预览，不依赖当前窗口采样；当前窗口暂无采样时也允许发送。
  const v2FutureRequest = v2Mode && needsFutureForecast(draft) && Boolean(replay?.canAnalyzeQuestionTime);
  // 跟随当前时不再禁用发送：点击发送会自动固定当前时刻（见 WorkbenchPage.submitAnalysis）
  const sendBlocked = forecastMode
    ? forecastPending || !onForecastQuestion
    : v2Mode
      ? (disabled && !v2FutureRequest) || dataLoading || Boolean(dataError) || v2.pending
      : (disabled && !questionTime) || dataLoading || Boolean(dataError) || query.pending;
  const statusTone = activeError || dataError || forecastFailed
    ? "error"
    : activePending || dataLoading
      ? "info"
      : v2Mode && v2ResultStatus && v2ResultStatus.tone !== "success"
        ? v2ResultStatus.tone
        : "neutral";
  const exampleList = forecastMode ? FORECAST_EXAMPLES : v2Mode ? V2_EXAMPLES : EXAMPLES;

  function send(message = draft, preserveDiagnosis = false, retry = false) {
    if (forecastMode) {
      if (!message.trim() || forecastPending) return;
      setSendNotice(onForecastQuestion ? onForecastQuestion(message.trim()) : '当前预测仅支持查看，请先切换到现存分析后再提问。');
      return;
    }
    if (v2Mode) {
      const future = needsFutureForecast(message);
      if (!message.trim() || dataLoading || dataError || v2.pending) return;
      if (!future) {
        if (currentEmpty) {
          setSendNotice("当前统计窗口暂无采样，暂不能发起深度分析；请调整范围后重试。");
          return;
        }
        if (disabled) return;
      }
      setSendNotice("");
      setEvidenceSelection(null);
      if (onSubmitAnalysis) void onSubmitAnalysis(message, false, false);
      return;
    }
    const explicitTime = Boolean(replay?.canAnalyzeQuestionTime && (hasHistoryTimeHint(message) || needsFutureForecast(message)) && !preserveDiagnosis && !retry);
    // 复查（用户要求）：有内容就能发；"跟随当前"时由工作台在发送时**自动固定时刻**，
    // 不再要求用户先手动点「固定当前时刻」。
    if ((disabled && !explicitTime) || dataLoading || dataError || query.pending || !message.trim()) return;
    if (currentEmpty && !explicitTime && !preserveDiagnosis && !retry) {
      setSendNotice("当前统计窗口暂无采样，暂不能发起新分析；旧分析的证据和重试仍对应原截止时间。"); return;
    }
    // 未来问题走预测预览接口，显式传入时间与时长；历史回顾保持既有禁用规则。
    if (historical && needsFutureForecast(message)) {
      setSendNotice("历史回顾期间不提供未来预测；请先「退出分析，返回当前」并固定时刻后再问未来趋势。");
      return;
    }
    setSendNotice(""); setEvidenceSelection(null);
    if (onSubmitAnalysis) void onSubmitAnalysis(message, preserveDiagnosis, retry);
    else void query.submit(message, scenario, (preserveDiagnosis || retry) ? data?.scope ?? scopeWindow : scopeWindow, { preserveDiagnosis, analysisMode: historical ? "history" : "analysis" });
  }
  function tool(type: "heatmap" | "topology") {
    send(`${scenario}的${type === "heatmap" ? "信号热力图" : "拓扑连接关系"}`, true);
  }

  const v1DiagnosisContent = (
      <section className="ain-ai-diagnosis-column" aria-labelledby="ain-ai-diagnosis-title">
        <div className={`ain-ai-column-heading${workspace && forecastMode ? " ain-visually-hidden" : ""}`}><h3 id="ain-ai-diagnosis-title" className={workspace ? "ain-visually-hidden" : undefined}>问题研判与证据</h3>
          {/* 状态徽标按后端 current_state 分档：窗口内出现过异常 ≠ 此刻仍在故障，
              必须区分「当前故障 / 窗口内已恢复 / 性能提示 / 正常」，
              否则用户会把"过去 60 分钟里发生过"误读成"现在还在故障"。 */}
          <span data-state={query.pending ? "pending" : diagnosis?.currentState || ""}>
            {forecastMode ? "预测研判" : query.pending ? "等待本次结果"
              : diagnosis?.answerFocus?.status === "insufficient" ? `${diagnosis.answerFocus.label} · 证据不足`
              : diagnosis?.answerFocus?.status === "not_confirmed" ? `${diagnosis.answerFocus.label} · 未确诊`
              : diagnosis?.currentState === "fault_active" ? "当前故障中"
              : diagnosis?.currentState === "recovered_in_window" ? "窗口内有故障·已恢复"
              : diagnosis?.currentState === "performance_warning" ? "性能提示（未确诊）"
              : diagnosis?.state === "anomaly" ? "发现异常"
              : diagnosis?.state === "normal" ? "未发现明显异常"
              : "助手回答"}
          </span>
          {/* 来源必须如实展示（核查清单第 4 条 / 复审 P2）。
              注意：这个徽标只说**意图**，不能说"未走大模型"——规则命中时根本没降级，
              回答仍可能由模型生成（正文里的 [AI] 标记才是回答来源）。
              有降级原因（模型不可用/调用失败）时才显示那串原因。 */}
          {!workspace && !query.pending && query.result?.intentSource && query.result.intentSource !== "llm" && (
            <span className="ain-ai-source-badge" title={
              query.result.intentDegradeReason
                ? `意图未使用大模型：${query.result.intentDegradeReason}`
                : "本次意图由关键词规则命中（规则优先，不调用大模型）；回答是否由模型生成，见正文的 AI 标记"
            }>
              {query.result.intentSource === "rule" ? "意图·规则" : "意图·兜底"}
            </span>
          )}
          </div>
        <div className="ain-ai-answer" aria-live="polite" aria-busy={query.pending}>
          {forecastReview}
          {!workspace && !forecastMode && query.question && <p className="ain-ai-user-question"><strong>本次提问</strong>{query.question}</p>}
          {/* 用户指标与 AP 配置落点分别说明，防止混淆分析范围。 */}
          {!forecastMode && query.question && /\bUE[-－\s]?0*\d+\b/i.test(query.question) && (
            <p className="ain-ai-note" role="note">
              本次提问涉及具体用户：平台的处理方案按 <strong>AP / 区域</strong> 生成；
              指标按指定用户评估，配置调整落在其服务 AP；预计效果采用经验系数，可能影响其他用户。
            </p>)}
          {!forecastMode && query.pending && <p className="ain-ai-pending" role="status">正在查询固定分析时刻的数据…{analysis ? "下方保留此辅助查询关联的研判。" : "本次结果尚未返回，上一轮研判和方案已清空。"}</p>}
          {!forecastMode && query.error && <div className="ain-query-error" role="alert"><p>{query.error}</p>
            <button type="button" className="ain-button" disabled={busy} onClick={() => send(query.question, query.contextRequest, true)}>重试本次问题</button></div>}
          {mismatch && <p className="ain-ai-warning">本次返回范围与已加载数据不同，请核对范围后使用结果。</p>}
          {analysisMismatch && <p className="ain-ai-warning">研判范围与已加载数据不同，原研判的证据图与方案暂不可采用；请切回对应范围或重新分析。</p>}
          {userMismatch && <p className="ain-ai-warning">用户分析范围与当前数据不同，已暂停显示证据图；请切回对应范围或重新分析。</p>}
          {!query.pending && !query.error && result && !result.diagnosis && <div className="ain-ai-tool-reply">
            {/* 用户级分析：先说清"分析对象是谁、方案落在哪"，否则方案里出现 AP-01 会像答非所问 */}
            {result.userAssessment && <div className="ain-ai-result-scope" role="note">
              <p>{windowAssessmentLabels[result.userAssessment.windowAssessment]}；{endStateLabels[result.userAssessment.endState]}。</p>
              <p>{result.userAssessment.policy.source}</p>
            </div>}
            {result.subject && (
              <p className="ain-ai-result-scope">
                分析对象：<strong>用户 {result.subject.id}</strong>（{result.subject.samples} 条采样；
                接入过 {result.subject.servingAps.join("、") || "未知 AP"}；
                主服务 AP：<strong>{result.subject.primaryAp ?? "未判定"}</strong>）
                {result.plans?.length ? "；下方方案以该 AP 为落点" : ""}
              </p>
            )}
            {result.subject && <div className="ain-answer-evidence-links" aria-label="判断依据的数据图入口">
              <button type="button" className="ain-ai-text-button" onClick={() => setEvidenceSelection(previous => ({ id: (previous?.id ?? 0) + 1, view: 'trend', objectId: result.subject!.id, metric: 'rsrpDbm', diagnosisId: query.diagnosisId, requestId: query.requestId }))}>查看信号证据图</button>
              <button type="button" className="ain-ai-text-button" onClick={() => setEvidenceSelection(previous => ({ id: (previous?.id ?? 0) + 1, view: 'trend', objectId: result.subject!.id, metric: 'throughputMbps', diagnosisId: query.diagnosisId, requestId: query.requestId }))}>查看体验证据图</button>
              <button type="button" className="ain-ai-text-button" onClick={() => setEvidenceSelection(previous => ({ id: (previous?.id ?? 0) + 1, view: 'connections', objectId: result.subject!.id, diagnosisId: query.diagnosisId, requestId: query.requestId }))}>查看连接证据图</button>
            </div>}
            {/* 工具回复的 AI 版本（KPI/拓扑/预测等）：通过校验才显示，否则显示模板文案。
                之前只有"故障研判"有 AI 标记，KPI 类回复全是模板，看起来像没用大模型。 */}
            {result.answerLlm && result.answerCheck?.ok
              ? <div className="ain-diagnosis-prose ain-ai-answer">
                <div>
                  <h4><span className="ain-ai-chip" aria-hidden="true">AI</span>回答由大模型生成 · 数字已核对</h4>
                  <p>{result.answerLlm}</p>
                </div>
              </div>
              : <ReplyText text={result.reply} />}
            {result.answerCheck && !result.answerCheck.ok && (result.answerCheck.violations?.length ?? 0) > 0 && (
              <details className="ain-ai-details">
                <summary>为什么这段不是大模型写的（已回退模板）</summary>
                <ul>{result.answerCheck.violations.map((line, i) => <li key={i}>{line}</li>)}</ul>
              </details>)}
            {/* 多步编排：把每一步的实际结果列出来（核查清单第 5 条：
                不要只返回"已执行两步"的文案，要能看出每步做了什么、结论是什么） */}
            {result.chain && result.chain.length > 0 && (
              <ol className="ain-ai-chain" aria-label="本次工具编排步骤">
                {result.chain.map((step, index) => (
                  <li key={`${step.tool}-${index}`} className={`ain-ai-chain-step${step.status && step.status !== 'ok' ? ' is-warn' : ''}`}>
                    <span className="ain-ai-chain-no">{index + 1}</span>
                    <div>
                      <strong>{step.title || step.tool}</strong>
                      {step.summary && <p>{step.summary}</p>}
                      {(step.window?.start || step.baseTime) && (
                        <p className="ain-ai-note">{
                          step.window?.start
                            ? `范围：${step.window.start} — ${step.window.end ?? ''}`
                            : `基准：${step.baseTime ?? ''}${step.horizonMinutes ? `（未来 ${step.horizonMinutes} 分钟）` : ''}`
                        }</p>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
            {!workspace && <p className="ain-ai-result-scope">返回范围：{scopeLabel(result.scope)}</p>}</div>}
          {analysis && (analysis.diagnosis || result !== analysis) && <>{(!workspace || result !== analysis) && <div className="ain-ai-analysis-caption">{result === analysis ? "本次研判" : "关联研判（保留）"}{result !== analysis && diagnosisQuestion && ` · ${diagnosisQuestion}`}</div>}
            <DiagnosisReply result={analysis} showScope={!workspace} onEvidence={selection => setEvidenceSelection(previous => ({ ...selection, id: (previous?.id ?? 0) + 1, diagnosisId: query.diagnosisId, requestId: query.requestId }))} /></>}
          {!forecastReview && !analysis && !result && !query.pending && !query.error && <p className="ain-ai-empty">{dataStatus ? `${dataStatus}，加载有效数据后开始研判。` : "先选择一个问题示例，或直接描述异常。回答与证据会展示在问题研判页。"}</p>}
        </div>
        {!data && userResult && !userMismatch && <section className="ain-ai-evidence" aria-label="辅助判断图表">
          <h4>研判证据图</h4><p className="ain-ai-note">背景网络数据尚未加载，先展示本次用户采样；覆盖与连接参考图需等待背景数据。</p>
          <UserTrendChart key={`${query.diagnosisId}-${userResult.subject?.id}-${currentEvidenceSelection?.id ?? 0}`} result={userResult} initialMetric={userMetricForEvidence(currentEvidenceSelection?.metric)} />
        </section>}
        {data && ((diagnosis && !analysisMismatch) || (userResult && !userMismatch) || (result?.chart && !mismatch)) && <DiagnosisCharts key={`${query.diagnosisId}-${result?.chart ? query.requestId : "evidence"}-${currentEvidenceSelection?.id ?? 0}`}
          data={data} diagnosis={analysisMismatch ? null : diagnosis} toolResult={mismatch ? null : result} userResult={userMismatch ? null : userResult}
          spatial={spatial} spatialPending={spatialPending} spatialError={spatialError} onSpatialRetry={onSpatialRetry}
          busy={busy} onTool={tool} selection={currentEvidenceSelection} />}
        {!workspace && diagnosis?.state === "anomaly" && diagnosis.suggestion.trim() && <button type="button" className="ain-ai-adopt-link"
          disabled={busy || analysisMismatch || !data} onClick={() => { managementRef.current?.prepare({ source: "chat", result: diagnosis, candidate: diagnosis.candidates[0] || null }); }}>
          根据此研判准备方案 →</button>}
        {/* key 让范围变化时重建面板，从而丢弃旧的回测结果 */}
        {!workspace && !forecastMode && <ForecastComparePanel key={scope ? `${scope.scenario}|${scope.start}|${scope.end}` : "none"}
          scope={scope ?? null} disabled={disabled} archiveParentId={query.archiveId} />}

      </section>
  );
  const v1PlanContent = (<>
{!forecastMode && (data && (analysis || (!query.pending && !query.error && result)) ? <ManagementModule key={`${data.generatedAt}-${query.diagnosisId}`} ref={managementRef} data={data}
        diagnosis={null} chatDiagnosis={diagnosis} focusedApId={focusedApId} disabled={busy} plans={analysisMismatch ? [] : analysis?.plans ?? result?.plans}
        userAssessment={analysisMismatch ? undefined : (analysis?.userAssessment ?? result?.userAssessment)}
        subject={analysisMismatch ? undefined : (analysis?.subject ?? result?.subject)}
        sourceQuestion={diagnosisQuestion || query.question} pending={query.pending} archiveParentId={query.archiveId} />
        : <section className="ain-ai-management-empty" aria-label="处理建议与效果"><h3>处理建议与效果</h3><p>{query.pending ? "正在研判本次问题，方案将在结果返回后展示。" : query.error ? "本次研判未完成，请返回问题研判页重试。" : "本次回答未提供处理方案，可继续提问需要处理的异常及目标。"}</p></section>)}
  </>);
  const diagnosisContent = v2Mode
    ? <>
        <V2Diagnosis view={v2} onSwitchToV1={() => onAnalysisModeChange("v1")} />
        {v2ChartReady && data && (
          <DiagnosisCharts
            key={`v2-chart-${v2.requestId}-${data.scope.start}-${data.scope.end}-${v2FocusTarget ?? "all"}`}
            data={data}
            diagnosis={null}
            toolResult={null}
            spatial={spatial}
            spatialPending={spatialPending}
            spatialError={spatialError}
            onSpatialRetry={onSpatialRetry}
            busy
            onTool={() => {}}
            selection={v2ChartSelection}
            headerNote={v2LoadedChartRefs.length > 0
              ? "按后端 charts 引用与当前窗口已加载的采样显示；图表交互沿用标准分析，不发起新的后端查询。"
              : "基于当前窗口已加载的采样与空间数据；图表交互沿用标准分析，不发起新的后端查询。基准窗口对比等待后端 charts 字段。"}
            allowToolQueries={false}
            focusOnSelection={false}
          />
        )}
      </>
    : v1DiagnosisContent;
  const planContent = v2Mode
    ? <V2Plan view={v2} onSwitchToV1={() => onAnalysisModeChange("v1")} />
    : v1PlanContent;
  return <div className="ain-ai-side">
    {/* 预测预警告警面板（用户要求）：放在「AI 网络助手」卡片**上方**的独立条，
        宽度等于整个右栏；长回答只在卡片内部滚动，告警入口始终留在顶部。
        预测研判模式下不重复展示，调整预测范围的入口保留在卡片内任务条里。 */}
    {!forecastMode && <div className={`ain-forecast-alert${!historical && forecastAlertCount > 0 ? " has-risk" : ""}`} role="region" aria-label="预测预警告警面板">
      <span className="ain-forecast-alert-icon" aria-hidden="true">
        {!historical && forecastAlertCount > 0
          ? <svg className="ain-forecast-risk-icon" viewBox="0 0 20 20"><path d="M10 2 19 18H1Z" fill="currentColor" /><path d="M10 7v5M10 15v.1" stroke="white" strokeWidth="2" strokeLinecap="round" /></svg>
          : <svg className="ain-forecast-radar-icon" viewBox="0 0 20 20"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" strokeWidth="1.6" /><circle cx="10" cy="10" r="2.2" fill="currentColor" /></svg>}
      </span>
      <div className="ain-forecast-alert-body">
        <strong>预测预警</strong>
        <span>{historical ? "历史回顾期间不提供未来预测" : forecastLabel}</span>
      </div>
      <button type="button" className="ain-button" disabled={historical || forecastDisabled || activePending || dataLoading || !onOpenForecast}
        onClick={onOpenForecast} title={historical ? "历史查看期间不提供未来预测" : `查看频谱态势、未来风险及相关指标${forecastResultTime ? `；最近预测基准：${forecastResultTime}（北京时间），打开后更新` : "；尚未查询预测"}`}>{historical ? "历史不可用" : "查看未来风险"}</button>
    </div>}
    <section className="ain-ai-panel ain-ai-v3 ain-feature-module" id="ain-ai-module" aria-labelledby="ain-ai-title">
    <header className="ain-ai-heading">
      <div className="ain-ai-heading-title"><span className="ain-ai-symbol" aria-hidden="true">AI</span>
        <div><h2 id="ain-ai-title">AI 网络助手</h2><p>{v2Mode ? "深度分析：先查证再判断，展示结论、关键数据与原因限制" : workspace ? "在此提问，在工作区查看研判与方案" : "提问 → 原因与证据 → 处理方案 → 仿真效果对比"}</p></div></div>
      <div className="ain-ai-heading-actions">
        <span className="ain-ai-status" data-tone={statusTone}>{status}</span>
      </div>
    </header>
    <div className="ain-ai-mode-row">
      <span className="ain-ai-mode-label">分析模式</span>
      <div className="ain-ai-mode-switch" role="group" aria-label="分析模式">
        <button type="button" className={!v2Selected ? "is-active" : undefined} aria-pressed={!v2Selected} disabled={activePending || forecastPending}
          onClick={() => { setSendNotice(""); onAnalysisModeChange("v1"); }}>标准分析</button>
        <button type="button" className={v2Selected ? "is-active" : undefined} aria-pressed={v2Selected} disabled={activePending || forecastPending || !v2Available}
          title={v2Available ? "深度分析：先查证再判断（校园单窗口）" : v2UnavailableReason}
          onClick={() => { setSendNotice(""); onAnalysisModeChange("v2"); }}>深度分析</button>
      </div>
      {v2Selected && (
        <span className="ain-ai-mode-note">
          {forecastMode
            ? "预测研判：使用本次预测快照，预测图表缺失时不回退历史实测"
            : "仅支持校园单窗口；支持历史时间窗；输入未来问题会打开预测预览"}
        </span>
      )}
      {!v2Selected && !v2Available && v2UnavailableReason && <span className="ain-ai-mode-note">{v2UnavailableReason}</span>}
    </div>
    {forecastMode && <div className="ain-forecast-task-mode"><strong>当前任务：预测风险研判</strong>
      <div className="ain-forecast-task-actions">
        <button type="button" className="ain-button" onClick={onOpenForecast} disabled={forecastDisabled || forecastPending || query.pending || !onOpenForecast}
          title={`调整预测范围${forecastResultTime ? `；最近预测基准：${forecastResultTime}（北京时间）` : ""}`}>调整预测范围</button>
        <button type="button" className="ain-button" onClick={() => { setDraft(''); setSendNotice(''); onLeaveForecast?.(); }} disabled={!onLeaveForecast}>切换到现存分析</button>
      </div>
    </div>}
    {/* 参考范围决定提问所用的时间基准；主时钟由顶部回放控制统一显示。
        详细的选择方式说明移到卡片最底部，可收起。 */}
    {!forecastMode && referenceControls}
    {replay ? <div className="ain-ai-scope ain-ai-replay-scope">
      {forecastMode ? <>
        <span>预测基准：{forecastContext?.result.baseTime ?? replay.viewTime}（北京时间）</span>
        {forecastContext && <span>关注时段：{(forecastContext.targetWindow ?? forecastContext.result.forecast).start} — {(forecastContext.targetWindow ?? forecastContext.result.forecast).end}</span>}
      </> : <>
        <span>查看截止时刻：{replay.viewTime ?? replay.analysisTime ?? replay.currentTime}（北京时间）</span>
        <span className="ain-ai-view-mode">查看状态：{historical ? "历史回顾" : followingLive ? "跟随当前" : "固定时刻分析"}</span>
      </>}
      {replay.mode ? <button type="button" className="ain-button" disabled={followingLive && disabled}
        onClick={() => { if (forecastMode) { setDraft(''); setSendNotice(''); } (followingLive ? replay.onFreeze : replay.onExit)?.(); }}>{forecastMode ? "退出预测，跟随主时钟" : followingLive ? "固定当前时刻" : "退出分析，返回当前"}</button>
        : <span>{replay.analysisTime ? `分析截至：${replay.analysisTime}（北京时间）` : "固定查看时刻后发送问题"}</span>}
    </div> : <p className="ain-ai-scope">分析范围：{scope ? scopeLabel(scope) : `${scenario} · 后端默认范围`}</p>}
    {!forecastMode && analysisNotice && <p className="ain-ai-warning" role="status">{analysisNotice}</p>}

    <div className="ain-query-examples" aria-label={forecastMode ? "预测问题示例" : v2Mode ? "深度分析问题示例" : "问题示例"}>
      {exampleList.map(item => <button className="ain-query-example" key={item.label} type="button" disabled={forecastPending || activePending || (historical && needsFutureForecast(item.question))}
        onClick={() => { setSendNotice(""); setDraft(v2Mode ? item.question : `${scenario}：${item.question}`); inputRef.current?.focus(); }}>
        <strong>{item.label}</strong><span>{item.hint}{historical && needsFutureForecast(item.question) && <small className="ain-example-pending">历史不可用</small>}</span></button>)}
    </div>
    <form className="ain-query-form" onSubmit={event => { event.preventDefault(); send(); }}>
      <div className="ain-query-composer"><textarea id="ain-question" ref={inputRef} rows={2} maxLength={v2Selected ? 1000 : 500} value={draft} disabled={activePending || forecastPending}
        aria-label={forecastMode ? "继续提问所选预测风险" : "输入你的网络问题"}
        placeholder={forecastMode ? "例如：这条预测风险为什么会发生？有哪些预防方案？" : v2Mode ? "例如：先看看校园整网信号指标，再判断是否存在故障。" : "分析异常及原因，给出处理方案并比较仿真预计效果。"}
        onChange={event => { setSendNotice(""); setDraft(event.target.value); event.target.style.height = "auto"; event.target.style.height = `${Math.min(event.target.scrollHeight, 100)}px`; }} onKeyDown={event => {
          if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault(); send();
          }
        }} /><button type="submit" className="ain-button ain-primary" disabled={sendBlocked || (!forecastMode && currentEmpty && (v2Mode || !questionTime)) || !draft.trim()}>
          {activePending || forecastPending ? "分析中…" : "发送"}</button></div>
      <div className="ain-query-input-meta"><span>{forecastMode ? `继续分析所选预测风险${v2Selected ? " · 深度分析" : ""} · Ctrl / Cmd + Enter` : v2Mode ? "深度分析 · 校园单窗口 · Ctrl / Cmd + Enter" : followingLive ? (replay?.canAnalyzeQuestionTime ? "历史时间或未来预测可直接发送；未来问题会固定查看时刻并打开预测。" : "可先编辑问题；固定当前时刻后发送，主时钟播放状态不变。") : "未来问题进入预测预警；点击示例填入后可编辑 · Ctrl / Cmd + Enter"}</span><span>{draft.length}/{v2Selected ? 1000 : 500}</span></div>
    </form>
    {forecastMode && <p className="ain-forecast-task-note">本次提问针对所选预测风险；查看当前或历史问题，请先切换分析模式。</p>}
    {sendNotice && <p className="ain-ai-warning" role="status">{sendNotice}</p>}
    {!forecastMode && currentEmpty && !disabled && !activePending && <p className="ain-ai-note" role="status">{v2Mode ? "当前窗口暂无采样，暂不能发起深度分析；请调整范围后重试。" : "当前窗口暂无采样，暂不能发起新分析；仍可查看及重试原截止时刻的分析。"}</p>}
    {!forecastMode && disabled && !activePending && <p className="ain-ai-note" role={dataError ? "alert" : "status"}>{dataLoading ? "正在读取历史数据，完成后固定时刻即可提问。" : dataError ? `${dataError}；请在顶部重载数据。` : "当前查看时刻暂无有效采样，请返回当前或查看已到达的历史数据。"}</p>}
    {/* 提问说明放在卡片最下方，默认收起；精简版只留要点，详细方法见预测弹窗。 */}
    {forecastMode ? <details className="ain-question-time-settings"><summary>预测依据与提问说明</summary>
      {forecastContext && <p>参考历史：{forecastContext.result.history.start} — {forecastContext.result.history.end}（北京时间）</p>}
      {v2Selected && <p>深度分析会调用本次预测快照的预测研判接口；预测图表只使用响应内的预测序列，未返回时不会用历史实测图替代。</p>}
      <p>本区继续提问只分析所选预测风险，沿用同一基准与关注时段；改动未来范围会重新打开预测预警。查询当前或历史问题请先切换分析模式。</p>
    </details> : workspace ? <details className="ain-question-time-settings"><summary>参考范围与提问说明</summary><TimeSelectionGuide historical={historical} /></details> : <TimeSelectionGuide historical={historical} />}

    {workspace ? <>
      {workspace.diagnosisHost && createPortal(diagnosisContent, workspace.diagnosisHost)}
      {workspace.plansHost && createPortal(planContent, workspace.plansHost)}
    </> : <div className="ain-ai-workspace">{diagnosisContent}{planContent}</div>}
    </section>
  </div>;
}
