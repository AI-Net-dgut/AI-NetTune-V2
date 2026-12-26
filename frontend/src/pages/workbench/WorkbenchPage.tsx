import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { loadDashboard, scopeLabel, toEpoch } from "../../services/backend";
import type { MetricRecord, NetworkNode } from "../../types/backend";
import { resolveHistoryQuestion } from "../../replay/historyQuestion";
import useNetworkQuery from "../../hooks/useNetworkQuery";
import { initialQueryState } from "../../chat/queryState";
import QueryPanel from "../../chat/QueryPanel";
import DataObservation from "../../components/observation/DataObservation";
import { REPLAY_CONFIG } from "../../replay/config";
import { formatReplayTime, viewScope, replayContextKey, viewTime } from "../../replay/replayState";
import type { ReplayAction } from "../../replay/replayState";
import { buildReplayDashboard, createReplayBuffer, replayCovers, replayCoveredThrough } from "../../replay/replayData";
import type { ReplayRange } from "../../replay/replayData";
import { SIM_CONFIG_CHANGED, type SimConfigChangeDetail } from "../../components/management/SimConfigBar";
import { captureAnalysis, needsFutureForecast } from "../../replay/analysisSnapshot";
import type { AnalysisSnapshot } from "../../replay/analysisSnapshot";
import useReplay from "../../replay/useReplay";
import useScopedSpatial from "../../replay/useScopedSpatial";
import ReplayControls from "../../replay/ReplayControls";
import HistoryControls from "../../replay/HistoryControls";
import ReferenceWindowControls from "../../replay/ReferenceWindowControls";
import CaseEventButtons from "../../replay/CaseEventButtons";
import type { ReplayConfig } from "../../replay/config";
import useForecastPreview from "../../forecast/useForecastPreview";
import ForecastDialog from "../../forecast/ForecastDialog";
import ForecastReview from "../../forecast/ForecastReview";
import ForecastV2Review from "../../forecast/ForecastV2Review";
import { FORECAST_CONFIG, FORECAST_LIMITS } from "../../forecast/config";
import type { ForecastHandoff } from "../../forecast/types";
import { resolveForecastQuestion } from '../../forecast/questionTime';
import { minuteForecastRequest } from '../../forecast/main4Adapter';
import { forecastQuestionKind } from '../../forecast/interaction';
import "./WorkbenchPage.css";
import "./BackendIntegration.css";
import { AnalysisContextBanner } from './WorkspacePresentation';
import { WorkspacePresentationContext } from './WorkspacePresentationContext';
import type { AnalysisContext } from './WorkspacePresentation';
import type { WorkspaceTab } from './WorkspacePresentationContext';
import './WorkbenchTabs.css';
import WorkspaceStageFooter from './WorkspaceStageFooter';
import { useV2Analysis } from "../../v2/useV2Analysis";
import type { AnalysisMode, V2SubmitOutcome } from "../../v2/useV2Analysis";
import {
  fallbackFromUnavailable,
  fallbackFromV2Error,
  fallbackFromV2Response,
  FORECAST_FALLBACK_METHOD,
  type V2Fallback,
} from "../../v2/fallback";

interface ReplaySource {
  status: "loading" | "ready" | "error";
  records: MetricRecord[]; ranges: ReplayRange[]; aps: NetworkNode[]; error: string; notice: string;
}

export default function WorkbenchPage({ config = REPLAY_CONFIG }: { config?: ReplayConfig } = {}) {
  const bufferRef = useRef<ReturnType<typeof createReplayBuffer> | null>(null);
  const coveredThrough = useCallback((at: number) =>
    replayCoveredThrough(bufferRef.current?.ranges ?? [], at) ?? at, []);
  const replay = useReplay(config, coveredThrough);
  const { state: clock, act: dispatchClock, latest, readClock } = replay;
  const contextKey = replayContextKey(clock);
  const [source, setSource] = useState<ReplaySource>(
    { status: "loading", records: [], ranges: [], aps: [], error: "", notice: "" });
  const [reloadCount, reload] = useState(0);
  // 仿真配置变更后重新取数用的计数（与 reloadCount 分开：不能重置时钟，也不能回到演示起点）
  const [simRevision, setSimRevision] = useState(0);
  // 点案例后要预填进输入框的问题（只填不发送）
  const [rangeFailure, setRangeFailure] = useState<{ key: string; message: string } | null>(null);
  const [prefetchError, setPrefetchError] = useState("");
  const [rangeRetry, setRangeRetry] = useState(0);
  const [caseQuestion, setCaseQuestion] = useState("");
  const [analysisNotice, setAnalysisNotice] = useState<{ key: string; text: string }>({ key: "", text: "" });
  const [analysisFallback, setAnalysisFallback] = useState<V2Fallback | null>(null);
  const [forecastFallback, setForecastFallback] = useState<(V2Fallback & { key: string }) | null>(null);
  const [focus, setFocus] = useState<{ contextKey: string; id: string | null }>({ contextKey, id: null });
  const focusedApId = focus.contextKey === contextKey ? focus.id : null;
  const [snapshot, setSnapshot] = useState<AnalysisSnapshot | null>(null);
  const snapshotRef = useRef<AnalysisSnapshot | null>(null);
  const query = useNetworkQuery();
  const v2 = useV2Analysis();
  // 深度分析是唯一入口；这个状态只记录当前结果展示来自深度链路还是自动降级链路。
  const [analysisMode, setAnalysisMode] = useState<AnalysisMode>("v2");
  const [forecastTransfer, setForecastTransfer] = useState<{ key: string; handoff: ForecastHandoff; revision: number } | null>(null);
  // 预测研判交接后主时钟已固定在基准时刻，后台摘要不再重复请求同一快照，
  // 避免预测明细核查较慢时被同 ID 的新预览替换，导致 40903“预测快照已变化”。
  const forecastReviewActive = forecastTransfer?.key === contextKey;
  const forecast = useForecastPreview({ clock, config, readClock, summaryEnabled: !forecastReviewActive });
  const forecastReviewSequence = useRef(0);
  const [forecastActivity, setForecastActivity] = useState({ key: '', pending: true, failed: false, reason: '' });
  const reportForecastStatus = useCallback((key: string, pending: boolean, failed = false, reason = "") =>
    setForecastActivity({ key, pending, failed, reason: failed ? reason : "" }), []);
  const [diagnosisHost, setDiagnosisHost] = useState<HTMLDivElement | null>(null);
  const [plansHost, setPlansHost] = useState<HTMLDivElement | null>(null);
  const [tabChoice, setTabChoice] = useState<{ context: string; analysis: string; tab: WorkspaceTab } | null>(null);
  const resetQuery = query.reset;
  const resetV2 = v2.reset;
  const clearedContext = useRef(contextKey);
  const requestSerial = useRef(0);
  const clearContext = useCallback((key: string) => {
    clearedContext.current = key; requestSerial.current++;
    snapshotRef.current = null; setSnapshot(null); resetQuery(); resetV2(); setForecastTransfer(null);
  }, [resetQuery, resetV2]);
  const act = useCallback((action: ReplayAction) => {
    const before = replayContextKey(readClock());
    dispatchClock(action);
    const after = replayContextKey(readClock());
    if (after !== before) clearContext(after);
  }, [dispatchClock, readClock, clearContext]);

  const ensureReplayRange = useCallback(async (scope: ReturnType<typeof viewScope>) => {
    const buffer = bufferRef.current;
    if (!buffer) throw new DOMException("回放数据已重置", "AbortError");
    await buffer.ensure(scope);
    if (bufferRef.current !== buffer) throw new DOMException("回放数据已重置", "AbortError");
    const { records, ranges } = buffer;
    setSource(current => current.ranges === ranges ? current : { ...current, records, ranges });
    return records;
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const buffer = createReplayBuffer(config.scenario, controller.signal);
    bufferRef.current = buffer;
    void buffer.ensure(viewScope(config, readClock())).then(records => {
      if (controller.signal.aborted || bufferRef.current !== buffer) return;
      setSource({ status: "ready", records, ranges: buffer.ranges, aps: [], error: "", notice: "" });
      if (!readClock().ready) act({ type: "ready" });
      // 主图从已返回采样构建；静态 AP 补充独立加载。
      void loadDashboard({ scenario: config.scenario, start: config.start, end: config.start }, controller.signal)
        .then(result => {
          if (!controller.signal.aborted && bufferRef.current === buffer)
            setSource(current => ({ ...current, aps: result?.nodes.filter(node => node.type === "ap") ?? [] }));
        }).catch(() => {
          if (!controller.signal.aborted && bufferRef.current === buffer)
            setSource(current => ({ ...current, notice: "静态部署暂未返回，主图使用当前采样。" }));
        });
    }).catch(reason => {
      if (!controller.signal.aborted && bufferRef.current === buffer) setSource({ status: "error", records: [], ranges: [], aps: [],
        error: reason instanceof Error ? reason.message : "历史数据读取失败", notice: "" });
    });
    return () => { controller.abort(); bufferRef.current = null; };
  }, [reloadCount, simRevision, act, config, readClock]);

  // 仿真配置应用/回滚后：丢弃旧配置下的分析（结论、方案、证据都不再成立），
  // 保持当前观看时刻，然后重新取数。用事件解耦，避免三层 props 透传（复查 P0-3）。
  useEffect(() => {
    const onChanged = (event: Event) => {
      const detail = (event as CustomEvent<SimConfigChangeDetail>).detail;
      const key = replayContextKey(readClock());
      clearContext(key);                       // 取消在途请求 + 清旧分析与快照
      setAnalysisNotice({
        key,
        text: detail?.active
          ? `已应用仿真配置（修订 ${detail.revision}）：正在按新配置刷新数据与图表；旧结论已清空，请重新研判。`
          : `已回滚仿真配置（修订 ${detail?.revision ?? 0}）：正在恢复原始数据；旧结论已清空，请重新研判。`,
      });
      bufferRef.current = null;
      setSource({ status: "loading", records: [], ranges: [], aps: [], error: "", notice: "" });
      setRangeFailure(null);
      setPrefetchError("");
      setSimRevision(value => value + 1);      // 触发重新取数（不重置时钟）
    };
    window.addEventListener(SIM_CONFIG_CHANGED, onChanged);
    return () => window.removeEventListener(SIM_CONFIG_CHANGED, onChanged);
  }, [clearContext, readClock]);

  // timer直接跨轮的情况也要清上下文；手动操作已同步清理，避免取消随后发起的新请求。
  useEffect(() => {
    if (clearedContext.current !== contextKey) clearContext(contextKey);
  }, [contextKey, clearContext]);

  const selectedTime = viewTime(clock);
  const scope = viewScope(config, clock);
  const scopeStart = scope.start, scopeEnd = scope.end, scopeScenario = scope.scenario;
  const windowLoaded = replayCovers(source.ranges, scope);
  const rangeKey = `${simRevision}|${scopeScenario}|${scopeStart}|${scopeEnd}`;
  const windowError = !windowLoaded && rangeFailure?.key === rangeKey ? rangeFailure.message : "";
  useEffect(() => {
    if (source.status !== "ready" || windowLoaded) return;
    let current = true;
    // 历史滑块停下来后再查，普通回放直接补缺失窗口。
    const timer = setTimeout(() => {
      void ensureReplayRange({ scenario: scopeScenario, start: scopeStart, end: scopeEnd }).catch(reason => {
        if (current) setRangeFailure({ key: rangeKey, message: reason instanceof Error ? reason.message : "读取时段失败" });
      });
    }, clock.viewMode === "history" ? 200 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [source.status, windowLoaded, scopeScenario, scopeStart, scopeEnd, clock.viewMode, ensureReplayRange, rangeKey, rangeRetry]);

  const availableEnd = replayCoveredThrough(source.ranges, clock.currentMs);
  const prefetchStart = clock.playing && source.status === "ready" && !prefetchError
    && (availableEnd ?? clock.currentMs) < clock.endMs
    && (availableEnd ?? clock.currentMs) - clock.currentMs <= Math.max(15 * 60_000, 2_000 * 60 / clock.realSecondsPerMinute * clock.speed)
    ? availableEnd === undefined
      ? Math.max(clock.startMs, Math.floor(clock.currentMs / 1000) * 1000 - clock.referenceMinutes * 60_000)
      : availableEnd + 1000
    : null;
  const prefetchEnd = prefetchStart === null ? null : Math.min(clock.endMs,
    (availableEnd === undefined ? Math.floor(clock.currentMs / 1000) * 1000 : prefetchStart - 1000) + 60 * 60_000);
  useEffect(() => {
    if (prefetchStart === null || prefetchEnd === null) return;
    let current = true;
    void ensureReplayRange({ scenario: config.scenario, start: formatReplayTime(prefetchStart), end: formatReplayTime(prefetchEnd) })
      .catch(reason => {
        if (current) setPrefetchError(reason instanceof Error ? reason.message : "回放补数失败");
      });
    return () => { current = false; };
  }, [config.scenario, ensureReplayRange, prefetchStart, prefetchEnd, simRevision, reloadCount]);

  const buffering = source.status === "ready" && clock.playing && clock.currentMs < clock.endMs
    && (availableEnd ?? clock.currentMs) <= clock.currentMs;

  const viewData = useMemo(() => source.status === "ready" && windowLoaded
    ? buildReplayDashboard(source.records, { scenario: scopeScenario, start: scopeStart, end: scopeEnd }, source.aps)
    : null, [source, windowLoaded, scopeStart, scopeEnd, scopeScenario]);
  const activeSnapshot = snapshot?.epoch === clock.epoch && snapshot.viewRevision === clock.viewRevision ? snapshot : null;
  const data = activeSnapshot?.data ?? viewData;
  const visibleSpatial = useScopedSpatial(clock.viewMode !== "live" && data?.metrics.length ? scope : null);
  // 循环或跳转后的首次渲染就隐藏较晚时刻的回答，不等 effect 清理。
  const visibleQuery = activeSnapshot ? query : { ...query, ...initialQueryState };
  const currentTime = formatReplayTime(clock.currentMs);
  const displayedTime = formatReplayTime(selectedTime);
  const loading = source.status === "loading";

  async function submitAnalysis(
    message: string,
    preserveDiagnosis = false,
    retry = false,
    options: { forceStandard?: boolean } = {},
  ) {
    let current = latest.current;
    if (!message.trim() || source.status !== "ready") return;
    if (current.locked && !options.forceStandard) return;
    // 用户要求：**有内容就能发**。跟随主时钟时在此自动固定时刻（无需先手动点固定），
    // 然后按冻结后的时刻取范围，保证"分析截至"等于用户点击瞬间。
    if (!current.locked && current.viewMode === "live") {
      act({ type: "freeze" });
      current = readClock();
    }
    // 深度分析是唯一入口；只有本问题在深度链路无法完成时才自动用标准链路重跑一次。
    const deepMode = !options.forceStandard
      && !preserveDiagnosis
      && !retry
      && forecastTransfer?.key !== replayContextKey(current);
    if (deepMode) {
      setAnalysisFallback(null);
      if (!v2Available) {
        setAnalysisFallback(fallbackFromUnavailable(v2UnavailableReason));
        setAnalysisMode("v1");
        await submitAnalysis(message, false, false, { forceStandard: true });
        return;
      }
      setAnalysisMode("v2");
      const key = replayContextKey(current);
      if (needsFutureForecast(message)) {
        const sentMasterTime = formatReplayTime(current.currentMs);
        const future = resolveForecastQuestion(message, {
          knownTime: sentMasterTime,
          baseTime: FORECAST_CONFIG.responseProfile === "main4"
            ? minuteForecastRequest(viewScope(config, current), forecast.horizonMinutes).baseTime
            : viewScope(config, current).end,
          defaultHorizonMinutes: forecast.horizonMinutes,
          maxHorizonMinutes: FORECAST_LIMITS.maxHorizonMinutes,
        });
        if (future.kind === "error") {
          setAnalysisNotice({ key, text: `${future.message} 本次未发送，查看范围未改变。` });
          return;
        }
        if (future.kind === "forecast") {
          if (current.viewMode === "history") {
            setAnalysisNotice({ key, text: "历史回顾期间不提供未来预测，请返回当前后再提问。" });
            return;
          }
          if (current.viewMode === "live") act({ type: "freeze" });
          const next = readClock();
          clearContext(replayContextKey(next));
          setAnalysisNotice({
            key: replayContextKey(next),
            text: `已固定查看时刻并打开预测预览，预测未来${future.horizonMinutes}分钟。${future.targetWindow ? `关注：${future.targetWindow.start} — ${future.targetWindow.end}。` : ""}主时钟保持原播放状态。`,
          });
          forecast.open({
            horizonMinutes: future.horizonMinutes,
            targetWindow: future.targetWindow,
            question: message,
            follow: false,
            recordQuestion: false,
          });
          return;
        }
      }
      if (!data?.metrics.length) {
        setAnalysisNotice({ key, text: "当前窗口暂无可用采样，无法发起深度分析；请调整范围后重试。" });
        return;
      }
      if (clearedContext.current !== key) clearContext(key);
      setForecastTransfer(null);
      setAnalysisNotice({ key, text: "" });
      const serial = ++requestSerial.current;
      act({ type: "lock", value: true });
      if (typeof document !== "undefined") requestAnimationFrame(() =>
        document.getElementById("ain-tab-diagnosis")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" }));
      let outcome: V2SubmitOutcome;
      try {
        outcome = await v2.submit(message, viewScope(config, current));
      } catch {
        outcome = { status: "failed", error: "深度分析请求失败", errorKind: "unknown" };
      } finally {
        if (requestSerial.current === serial && replayContextKey(latest.current) === key) act({ type: "lock", value: false });
      }
      if (outcome.status === "cancelled") return;
      if (requestSerial.current !== serial || replayContextKey(latest.current) !== key) return;
      const fallback = outcome.status === "completed"
        ? fallbackFromV2Response(outcome.response)
        : fallbackFromV2Error(outcome.errorKind);
      if (fallback) {
        setAnalysisFallback(fallback);
        setAnalysisMode("v1");
        await submitAnalysis(message, false, false, { forceStandard: true });
      }
      return;
    }
    if (forecastTransfer?.key === replayContextKey(current)) {
      setAnalysisNotice({ key: replayContextKey(current), text: '当前为预测风险研判；请先点击“切换到现存分析”，再查询当前或历史问题。' });
      return;
    }
    const sentMasterTime = formatReplayTime(current.currentMs);
    if (!preserveDiagnosis && !retry) {
      const future = resolveForecastQuestion(message, {
        knownTime: sentMasterTime,
        baseTime: FORECAST_CONFIG.responseProfile === "main4"
          ? minuteForecastRequest(viewScope(config, current), forecast.horizonMinutes).baseTime : viewScope(config, current).end,
        defaultHorizonMinutes: forecast.horizonMinutes, maxHorizonMinutes: FORECAST_LIMITS.maxHorizonMinutes,
      });
      if (future.kind === 'error') {
        setAnalysisNotice({ key: replayContextKey(current), text: `${future.message} 本次未发送，查看范围未改变。` }); return;
      }
      // 复合问法（"哪个 AP 最差，未来 3 小时会怎样"）不能抢先开预测弹窗：
      // 后端的工具链编排会先研判找对象、再做预测，并返回可渲染的步骤（核查清单第 5 条）。
      // 只有**纯未来**问题才走弹窗。
      const compound = ["最差", "最严重", "哪个 AP", "哪个ap", "哪里最"].some(k => message.includes(k));
      if (future.kind === 'forecast' && !compound) {
        if (current.viewMode === 'history') {
          setAnalysisNotice({ key: replayContextKey(current), text: '历史回顾期间不提供未来预测，请返回当前后再提问。' }); return;
        }
        if (current.viewMode === 'live') act({ type: 'freeze' });
        current = readClock();
        clearContext(replayContextKey(current));
        setAnalysisNotice({ key: replayContextKey(current), text: `已固定查看时刻并打开预测预警，预测未来${future.horizonMinutes}分钟。${future.targetWindow ? `关注：${future.targetWindow.start} — ${future.targetWindow.end}。` : ''}主时钟保持原播放状态。` });
        forecast.open({ horizonMinutes: future.horizonMinutes, targetWindow: future.targetWindow, question: message, follow: false });
        return;
      }
      const resolved = resolveHistoryQuestion(message, { scenario: config.scenario, masterTime: sentMasterTime, dataStart: config.start, dataEnd: config.end });
      if (resolved.kind === "error") {
        setAnalysisNotice({ key: replayContextKey(current), text: `${resolved.message} 本次问题未发送，查看范围未改变。` }); return;
      }
      if (resolved.kind === "range") {
        act({ type: "select-range", startMs: toEpoch(resolved.scope.start), endMs: toEpoch(resolved.scope.end) });
        current = latest.current;
        setAnalysisNotice({ key: replayContextKey(current), text: `已按问题切换到 ${resolved.scope.start} — ${resolved.scope.end}（北京时间）。${resolved.notice}` });
      } else if (current.viewMode === "live") return;
      else setAnalysisNotice({ key: replayContextKey(current), text: "" });
    } else if (current.viewMode === "live") return;
    if (current.viewMode === "live") return;
    const key = replayContextKey(current);
    // 可能恰好经历timer跨轮且尚未执行effect；先取消旧上下文，再开启本次请求。
    if (clearedContext.current !== key) clearContext(key);
    const serial = ++requestSerial.current;
    const previous = snapshotRef.current?.epoch === current.epoch && snapshotRef.current.viewRevision === current.viewRevision ? snapshotRef.current : null;
    let captured = (preserveDiagnosis || retry) && previous ? previous : null;
    if (!captured) {
      try {
        const records = await ensureReplayRange(viewScope(config, current));
        if (requestSerial.current !== serial || replayContextKey(readClock()) !== key) return;
        captured = captureAnalysis(records, config, current, source.aps, focus.contextKey === key ? focus.id : null);
      } catch (reason) {
        if (requestSerial.current === serial && replayContextKey(readClock()) === key)
          setAnalysisNotice({ key, text: `分析数据读取失败：${reason instanceof Error ? reason.message : "请重试"}` });
        return;
      }
    }
    if (!captured.data.metrics.length) { setAnalysisNotice({ key, text: "指定范围暂无监测采样，未发送分析；可以调整范围或返回当前。" }); return; }
    setForecastTransfer(null);
    snapshotRef.current = captured; setSnapshot(captured);
    act({ type: "lock", value: true });
    if (!preserveDiagnosis && !retry && typeof document !== 'undefined') requestAnimationFrame(() =>
      document.getElementById('ain-tab-diagnosis')?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' }));
    try {
      await query.submit(message, config.scenario, captured.data.scope, {
        preserveDiagnosis, analysisMode: current.viewMode, currentTime: sentMasterTime, workspaceSnapshot: captured.data,
        validateResult: response => {
          const requested = captured.data.scope;
          if (response.scope.scenario !== requested.scenario || response.scope.start !== requested.start || response.scope.end !== requested.end
            || toEpoch(response.scope.end) > toEpoch(sentMasterTime))
            throw new Error("后端返回范围与本次请求不一致，已停止展示该回答、图表和方案；请核对后端采用的时间窗口。");
        },
      });
    } finally {
      if (requestSerial.current === serial && replayContextKey(latest.current) === key) act({ type: "lock", value: false });
    }
  }
  function reloadSource() {
    if (replay.latest.current.locked || loading) return;
    act({ type: "restart" }); act({ type: "unready" });
    setSource({ status: "loading", records: [], ranges: [], aps: [], error: "", notice: "" });
    bufferRef.current = null;
    setRangeFailure(null);
    setPrefetchError("");
    reload(value => value + 1);
  }

  function reviewForecast(handoff: ForecastHandoff) {
    const current = readClock(), session = forecast.session;
    if (!session || current.locked || current.viewMode === "history" || session.key !== replayContextKey(current)
      || forecast.result !== handoff.result || handoff.result.status !== "ready") return;
    act({ type: "forecast-analysis", startMs: toEpoch(handoff.result.history.start), endMs: toEpoch(handoff.result.baseTime) });
    const next = readClock();
    if (next.viewMode !== "analysis" || formatReplayTime(viewTime(next)) !== handoff.result.baseTime) return;
    setCaseQuestion('');
    setForecastTransfer({ key: replayContextKey(next), handoff, revision: ++forecastReviewSequence.current }); forecast.close();
    if (typeof document !== "undefined") requestAnimationFrame(() => document.getElementById("ain-tab-diagnosis")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" }));
  }

  const transferred = forecastTransfer?.key === contextKey ? forecastTransfer.handoff : null;
  const v2UnavailableReason = config.scenario !== "校园"
    ? "深度分析当前仅支持校园场景"
    : transferred
      ? transferred.result.source === "demo"
        ? "示例预测不支持深度分析"
        : !transferred.result.id
          ? "本次预测缺少快照编号，请重新预览预测"
          : transferred.result.status === "unavailable"
            ? "本次预测暂不可用，无法深度研判"
            : ""
      : "";
  const v2Available = !v2UnavailableReason;
  const v2Mode = analysisMode === "v2" && v2Available;
  useEffect(() => {
    if (analysisMode === "v2" && !v2Available) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setAnalysisMode("v1");
      resetV2();
    }
  }, [analysisMode, v2Available, resetV2]);
  const forecastNoticeResult = forecast.result ?? forecast.lastResult ?? transferred?.result;
  // 入口必须展示**独立检查**的结果（复查 P1-1）：打开弹窗前也要能更新；
  // 检查失败时显示"检查失败"，绝不能显示成"0 项/无风险"。
  const forecastSummary = forecast.summary;
  // 固定时刻下摘要按冻结基准只检查一次；把"截至时刻"写进标签，避免用户以为它跟随主时钟。
  const frozenSuffix = (clock.locked || clock.viewMode === "analysis") && forecastSummary.status === "ready" && forecastSummary.baseTime
    ? ` · 截至 ${forecastSummary.baseTime.slice(11, 16)}` : "";
  // 已有上一次结果时的后台重算不切换文案（否则 4× 播放每 15 秒闪一次"检查中…"）
  const forecastEntryLabel = forecastSummary.status === "error" ? "风险检查失败"
    : forecastSummary.status === "loading" ? "检查中…"
      : forecastSummary.status === "ready"
        ? `${forecastSummary.alertCount} 项${forecastSummary.alertCount > 0 ? "需关注" : "（未检出风险）"}${frozenSuffix}`
        : forecastNoticeResult?.status === "ready"
          ? `${forecastNoticeResult.source === "demo" ? "示例·" : "最近查看·"}${forecastNoticeResult.alerts.length}项`
          : FORECAST_CONFIG.mode === "demo" ? "示例预览" : "查看预测";  const forecastEntryCount = forecastSummary.status === "ready" ? forecastSummary.alertCount
    : forecastSummary.status === "error" ? 0
      : (forecastNoticeResult?.status === "ready" ? forecastNoticeResult.alerts.length : 0);
  const forecastEntryTime = forecastSummary.baseTime || forecastNoticeResult?.baseTime;
  const forecastReviewKey = transferred ? `${contextKey}|${forecastTransfer!.revision}` : '';
  const forecastPending = Boolean(transferred && (forecastActivity.key !== forecastReviewKey || forecastActivity.pending));
  const forecastFailed = Boolean(transferred && forecastActivity.key === forecastReviewKey
    && !forecastActivity.pending && forecastActivity.failed);
  const forecastUseV2 = Boolean(transferred && v2Available && forecastFallback?.key !== forecastReviewKey);
  useEffect(() => {
    if (!transferred || !forecastUseV2 || !forecastFailed) return;
    // 预测深度链路失败后自动改用 V1 预测研判，和现有分析入口的降级策略保持一致。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setForecastFallback({
      key: forecastReviewKey,
      reason: forecastActivity.reason || "深度预测研判未完成",
      method: FORECAST_FALLBACK_METHOD,
    });
  }, [transferred, forecastUseV2, forecastFailed, forecastReviewKey, forecastActivity.reason]);

  function askForecast(message: string): string {
    if (!transferred || forecastPending || source.status !== 'ready') return '预测研判尚未就绪，请稍后重试。';
    // 按这轮固定基准解释时间，不采用继续前进的主时钟。
    const horizon = Math.round((toEpoch(transferred.result.forecast.end) - toEpoch(transferred.result.baseTime)) / 60_000);
    const kind = forecastQuestionKind(message, config.scenario);
    if (kind === 'existing') {
      return '当前为预测风险研判，请先点击“切换到现存分析”，再查询当前或历史问题。本次未发送，预测结果已保留。';
    }
    if (kind === 'range') {
      const future = resolveForecastQuestion(message, { baseTime: transferred.result.baseTime,
        defaultHorizonMinutes: horizon, maxHorizonMinutes: FORECAST_LIMITS.maxHorizonMinutes });
      if (future.kind === 'error') return future.message;
      if (future.kind !== 'forecast') return '请使用“预测未来60分钟”等明确范围，或点击“调整预测范围”。';
      forecast.open({
        horizonMinutes: future.horizonMinutes,
        targetWindow: future.targetWindow,
        question: message,
        follow: false,
        recordQuestion: !forecastUseV2,
      });
      return '';
    }
    // 普通追问原样保留预测轮次、所选预警、基准与关注时段。
    setForecastTransfer({ key: contextKey, handoff: { ...transferred, question: message }, revision: ++forecastReviewSequence.current });
    return '';
  }
  function leaveForecast() {
    setCaseQuestion('');
    clearContext(contextKey);
    setAnalysisNotice({ key: contextKey, text: '已切换到现存分析，查看时刻仍固定；请选择当前或历史问题后发送。' });
  }
  const hasV1Analysis = Boolean(transferred || (activeSnapshot && (visibleQuery.question || visibleQuery.pending || visibleQuery.error || visibleQuery.result)));
  const hasV2Analysis = v2Mode && Boolean(v2.question || v2.pending || v2.error || v2.result);
  const hasAnalysis = Boolean(transferred) || (v2Mode ? hasV2Analysis : hasV1Analysis);
  const canViewPlans = Boolean(transferred ? !forecastPending : (hasV1Analysis && !visibleQuery.pending && (visibleQuery.diagnosisResult || (!visibleQuery.error && visibleQuery.result))));
  const analysisKey = transferred
    ? `forecast:${forecastReviewKey}:${transferred.result.id}:${transferred.alertId}:${transferred.targetWindow?.start ?? ''}:${transferred.targetWindow?.end ?? ''}`
    : hasAnalysis ? (v2Mode ? `v2:${v2.requestId}` : `query:${visibleQuery.requestId}`) : '';
  useEffect(() => {
    // New analysis starts at its type/time header, rather than the previous answer's scroll position.
    for (const id of ['ain-panel-diagnosis', 'ain-panel-plans']) {
      const panel = document.getElementById(id);
      if (panel) panel.scrollTop = 0;
    }
  }, [analysisKey, contextKey]);
  const activeTab: WorkspaceTab = tabChoice?.context === contextKey && tabChoice.analysis === analysisKey
    ? tabChoice.tab : hasAnalysis ? 'diagnosis' : 'data';
  const selectTab = (tab: WorkspaceTab) => {
    setTabChoice({ context: contextKey, analysis: analysisKey, tab });
  };
  const focusQuestion = () => {
    const input = document.getElementById('ain-question');
    input?.focus({ preventScroll: true });
    input?.scrollIntoView({ block: 'center' });
  };
  // Evidence queries keep the original diagnosis and its plans. Their headers
  // must keep that same question/forecast context, even if the helper fails.
  const contextResult = visibleQuery.contextRequest && visibleQuery.diagnosisResult ? visibleQuery.diagnosisResult : visibleQuery.result;
  const contextQuestion = visibleQuery.contextRequest && visibleQuery.diagnosisResult ? visibleQuery.diagnosisQuestion : visibleQuery.question;
  const chainForecast = contextResult?.chainForecast;
  const chainBase = chainForecast?.baseTime;
  const chainHorizon = chainForecast?.horizonMinutes ?? contextResult?.horizonMinutes;
  let chainFuture: { start: string; end: string } | undefined;
  if (chainBase && chainHorizon && Number.isFinite(chainHorizon) && chainHorizon > 0) {
    try { chainFuture = { start: chainBase, end: formatReplayTime(toEpoch(chainBase) + chainHorizon * 60_000) }; }
    catch { /* An optional malformed chain timestamp must not crash the workbench. */ }
  }
  const selectedForecastAlert = transferred?.result.alerts.find(a => a.id === transferred.alertId);
  const analysisContext: AnalysisContext = transferred ? {
    kind: 'forecast', question: transferred.question || '',
    history: { scenario: transferred.result.scenario, ...transferred.result.history },
    baseTime: transferred.result.baseTime, future: transferred.targetWindow ?? transferred.result.forecast,
    selectedRisk: selectedForecastAlert ? (selectedForecastAlert.title.includes(selectedForecastAlert.target) ? selectedForecastAlert.title : `${selectedForecastAlert.target} · ${selectedForecastAlert.title}`) : undefined,
  } : v2Mode ? {
    kind: clock.viewMode === 'history' ? 'history' : 'current',
    history: v2.window ?? scope,
    question: v2.question,
  } : {
    kind: chainForecast ? 'mixed' : clock.viewMode === 'history' ? 'history' : 'current',
    history: activeSnapshot?.data.scope ?? scope, question: contextQuestion,
    baseTime: chainBase, future: chainFuture,
    anomalySpans: contextResult?.diagnosis?.anomalySpans,
    anomalyScope: contextResult?.diagnosis?.anomalyScope,
  };

  const analysisStatus: 'pending' | 'error' | undefined = transferred
    ? forecastPending ? 'pending' : forecastFailed ? 'error' : undefined
    : v2Mode
      ? v2.pending
        ? 'pending'
        : v2.error || (v2.result && !(v2.result.code === 0 && v2.result.data?.status === "success"))
          ? 'error'
          : undefined
      : visibleQuery.pending
        ? 'pending'
        : visibleQuery.error && !visibleQuery.diagnosisResult && !visibleQuery.result
          ? 'error'
          : undefined;
  const v1StageGuidance = activeTab === 'data'
    ? loading || (source.status === 'ready' && !windowLoaded && !windowError)
      ? '正在读取数据，完成后即可提问。'
      : source.error || windowError
        ? '当前窗口数据读取失败，可先重试或调整查看时间后再提问。'
        : !data?.metrics.length
          ? '当前窗口暂无可用采样，可先调整查看时间，再在 AI 网络助手中提问。'
          : hasAnalysis
            ? '本次研判已生成，可切到“问题研判”核对结论与证据，或继续提问。'
            : '选择对象观察指标后，在 AI 网络助手中提问开始研判。'
    : activeTab === 'diagnosis'
      ? forecastPending || visibleQuery.pending
        ? '研判完成后，可继续查看方案与效果。'
        : visibleQuery.error
          ? visibleQuery.contextRequest && visibleQuery.diagnosisResult
            ? '辅助查询失败，原研判与方案仍可查看。'
            : '本次研判未完成，可重试；也可先打开方案效果页查看说明。'
          : !hasAnalysis
            ? '尚未开始研判，提问后这里会显示结论与证据；也可先打开方案效果页查看说明。'
            : '核对研判与证据后，继续选择方案并比较预计效果。'
      : forecastPending || visibleQuery.pending
        ? '方案将在研判完成后显示。'
        : visibleQuery.error && !canViewPlans
          ? '本次研判未完成，可返回问题研判重试，或查看数据展示。'
          : !hasAnalysis
            ? '尚未完成研判，可先提问，或返回问题研判/数据展示查看。'
            : '核对候选方案与仿真预计效果；修改参数或切换方案后需重新评估。';
  const v2VerdictStatus = v2.result?.data?.presentation?.verdict?.status;
  const v2StageGuidance = activeTab === 'data'
    ? hasV2Analysis
      ? '深度分析已开始，可切到“问题研判”查看结论与关键数据。'
      : '在右侧 AI 网络助手中输入问题。'
    : activeTab === 'diagnosis'
      ? v2.pending
        ? '正在深入核查关键数据和证据，完成后展示结论。'
        : v2.error
        ? '深度分析未完成。'
          : v2.result && !(v2.result.code === 0 && v2.result.data?.status === "success")
            ? '本次分析未通过核对；可调整问题或时间范围后重试，不会自动切换分析方式。'
            : v2VerdictStatus === "insufficient_data"
              ? '数据不足：请调整时间范围或查询对象后重试。'
            : hasV2Analysis
              ? '深度分析已完成；本页展示结论、关键数据与原因，方案说明见“方案效果”。'
              : '在右侧 AI 网络助手中输入问题开始深度分析。'
      : v2.pending
        ? '正在分析，方案说明将在结果返回后展示。'
        : v2.error
          ? '深度分析未完成，暂未生成方案说明。'
          : v2VerdictStatus === "insufficient_data"
            ? '数据不足，未生成候选方案；请调整时间范围或查询对象后重试。'
            : '可查看结构化候选方案、调整参数并评估预期效果；修改参数后需重新评估。';
  const forecastStageGuidance = activeTab === 'data'
    ? (forecastPending ? '预测研判已开始，可切到“问题研判”查看结论与预测图表。' : '可切到“问题研判”查看结论、预测图表与方案说明。')
    : activeTab === 'diagnosis'
      ? forecastPending
        ? '正在研判所选预测风险，完成后展示结论与预测图表。'
        : forecastFailed
          ? '预测研判未完成，可重试；预测结果不会回退到历史实测。'
          : '预测研判结果见本页；预测图表只取本次预测序列，未返回时不会用历史实测图替代。'
      : forecastPending
        ? '正在研判所选预测风险，方案将在结果返回后展示。'
        : forecastFailed
          ? '预测研判未完成，暂未生成预测方案。'
          : '可查看预测候选方案；效果按历史基线仿真估算，不是未来实测。';
  const stageGuidance = transferred ? forecastStageGuidance : v2Mode ? v2StageGuidance : v1StageGuidance;
  // 预测研判默认复用 V2 预测接口；结构不满足或自动降级后改走 V1。
  // 只在预测移交仍属于当前查看上下文时渲染，避免旧风险结果出现在新上下文。
  const forecastReview = transferred
    ? (forecastUseV2
      ? <ForecastV2Review
        key={forecastReviewKey}
        reviewKey={forecastReviewKey}
        onStatusChange={reportForecastStatus}
        handoff={transferred}
        onOpenForecast={() => forecast.open()}
      />
      : <ForecastReview
        key={forecastReviewKey}
        reviewKey={forecastReviewKey}
        onStatusChange={reportForecastStatus}
        handoff={transferred}
      />)
    : undefined;
  const forecastFallbackNotice = transferred
    ? (forecastFallback?.key === forecastReviewKey
      ? forecastFallback
      : !v2Available
        ? { ...fallbackFromUnavailable(v2UnavailableReason), method: FORECAST_FALLBACK_METHOD }
        : null)
    : null;
  const visibleFallback = transferred ? forecastFallbackNotice : analysisFallback;

  return <WorkspacePresentationContext.Provider value={{ diagnosisHost, plansHost }}>
  <main className="ain-workbench ain-tabbed-workbench">
    <div className="ain-workbench-title"><div><h1>网络分析与管理</h1>
      <p>主时钟支持暂停与继续，固定查看时刻研判原因与处理方案。</p></div>
      <span className="ain-source-badge">历史数据回放</span></div>

    <ReplayControls state={clock} act={act} loading={loading} buffering={buffering} onReload={reloadSource} config={config} />

    <section className="ain-workspace-results" aria-label="数据与分析工作区">
      <div className="ain-workspace-tabs" role="tablist" aria-label="工作区内容" onKeyDown={event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button[role="tab"]'));
        const at = tabs.indexOf(document.activeElement as HTMLButtonElement);
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (at + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
        event.preventDefault(); tabs[next]?.focus(); tabs[next]?.click();
      }}>
        {([{ id: 'data', label: '数据展示' }, { id: 'diagnosis', label: '问题研判' }, { id: 'plans', label: '方案效果' }] as const).map(tab =>
          <button key={tab.id} id={`ain-tab-${tab.id}`} type="button" role="tab" aria-selected={activeTab === tab.id}
            aria-controls={`ain-panel-${tab.id}`} tabIndex={activeTab === tab.id ? 0 : -1}
            onClick={() => selectTab(tab.id)}>{tab.label}</button>)}
        {hasAnalysis && <span>{analysisContext.kind === 'forecast' ? '预测分析' : analysisContext.kind === 'mixed' ? '现存 + 预测' : '现存分析'}</span>}
      </div>
      <div className="ain-workspace-body">
    <section hidden={activeTab !== 'data'} role="tabpanel" aria-labelledby="ain-tab-data" id="ain-panel-data" className="ain-data-module ain-feature-module">
      <header className="ain-feature-heading ain-data-heading"><div className="ain-module-title">
        <h2 className="ain-feature-title" id="ain-data-title">数据展示</h2>
        <p>{clock.viewMode === "live" ? "跟随主时钟更新" : "与AI查看时刻同步固定"} · 选择对象观察指标、地图与连接</p></div>
        <span className="ain-feature-context">{clock.viewMode === "history" ? "历史回顾" : clock.viewMode === "analysis" ? "固定分析" : "跟随当前"}</span>
        <HistoryControls state={clock} act={act} loading={loading} config={config} />
      </header>
      {/* 预置案例：事件来自后端 /api/data/events（data/fault_events.csv），非手写时间戳 */}
      <CaseEventButtons key={`cases-${clock.viewMode}`} state={clock} act={act} scope={scope}
        disabled={loading || Boolean(source.error)}
        onPrefill={setCaseQuestion} />
      <section className="ain-filter-panel ain-replay-data-info" aria-label="回放数据来源与统计口径">
        <div className="ain-data-bar">
          <div className="ain-data-meta-summary">
            <span className="ain-data-scene">{config.scenario}</span>
            <span>查看截止：<time dateTime={displayedTime.replace(" ", "T") + "+08:00"}>{displayedTime}</time></span>
            {data && <span className="ain-data-meta-count">{data.metrics.length} 条 · {data.nodes.filter(node => node.type === "ap").length} AP / {data.nodes.filter(node => node.type === "ue").length} UE</span>}
          </div>
          <details className="ain-data-meta-details"><summary>范围与采样详情</summary>
            <dl><div><dt>数据来源</dt><dd>仿真实时数据流（历史 CSV 回放）</dd></div>
              <div><dt>分析范围</dt><dd>{scopeLabel(scope)}</dd></div>
              <div><dt>主时钟</dt><dd>{currentTime} · {clock.playing ? "持续运行" : clock.currentMs >= clock.endMs ? "已到末尾" : "已暂停"}</dd></div>
              <div><dt>最近有效采样</dt><dd>{data?.metrics.at(-1)?.backendTime ?? "暂无"}</dd></div></dl>
            <p>设备数为截至查看时刻的已知设备；主图默认窗口主连接与平均位置，采样信号使用最近有效帧，可切换最新帧实际连接。时间均为北京时间。</p>
          </details>
        </div>
        {hasAnalysis && <button type="button" className="ain-data-analysis-link" title={analysisContext.question || '查看本次研判'}
          onClick={() => selectTab('diagnosis')}>本次研判：{analysisContext.question || '查看结论与证据'} →</button>}
        {source.notice && <p className="ain-filter-note">{source.notice}</p>}
      </section>
      {loading && <p className="ain-load-state" role="status">正在读取历史数据，完成后自动开始回放…</p>}
      {source.error && <div className="ain-error" role="alert"><p>{source.error}</p>
        <button type="button" className="ain-button" disabled={clock.locked} onClick={reloadSource}>重试读取历史数据</button></div>}
      {source.status === "ready" && !windowLoaded && (windowError
        ? <div className="ain-error" role="alert"><p>{windowError}</p>
          <button type="button" className="ain-button" onClick={() => { setRangeFailure(null); setRangeRetry(n => n + 1); }}>重试所选时段</button></div>
        : <p className="ain-load-state" role="status">正在加载所选时段…</p>)}
      {prefetchError && <div className="ain-error" role="alert"><p>回放补数失败：{prefetchError}</p>
        <button type="button" className="ain-button" onClick={() => setPrefetchError("")}>重试回放补数</button></div>}
      {data && <>
        {!data.metrics.length && <p className="ain-load-state" role="status">当前查看窗口尚无采样，可返回当前或查看已经到达的历史时段。</p>}
        <DataObservation key={contextKey} data={data} spatial={visibleSpatial.data} pending={visibleSpatial.loading}
          error={visibleSpatial.error} onRetry={visibleSpatial.retry} onFocusedAP={id => setFocus({ contextKey, id })}
          spatialNotice={clock.viewMode === "live" ? "实时跟随展示最新采样；固定查看时刻后可使用覆盖估算和估计可信度。" : ""} />
      </>}
    </section>
        <section id="ain-panel-diagnosis" className="ain-workspace-panel ain-ai-v3" role="tabpanel" aria-labelledby="ain-tab-diagnosis" hidden={activeTab !== 'diagnosis'}>
          {hasAnalysis
            ? <AnalysisContextBanner context={analysisContext} section="问题研判" status={analysisStatus} fallback={visibleFallback} />
            : <div className="ain-workspace-empty">
              {v2Mode ? <>
                <h2>开始深度分析</h2>
                <p>在 AI 网络助手中输入问题。这里会展示研判结论、关键数据和原因限制。</p>
              </> : <>
                <h2>从一个网络问题开始</h2>
                <p>在 AI 网络助手中选择示例或输入问题。发送后，这里会展示研判结论、判断依据和相关图表。</p>
              </>}
              <button type="button" className="ain-button ain-primary" onClick={focusQuestion}>去提问</button>
            </div>}
          <div ref={setDiagnosisHost} hidden={!hasAnalysis} />
        </section>
        <section id="ain-panel-plans" className="ain-workspace-panel ain-ai-v3" role="tabpanel" aria-labelledby="ain-tab-plans" hidden={activeTab !== 'plans'}>
          {hasAnalysis
            ? <AnalysisContextBanner context={analysisContext} section="方案效果" status={analysisStatus} fallback={visibleFallback} />
            : <div className="ain-workspace-empty">
              {v2Mode ? <>
                <h2>完成深度分析后查看方案</h2>
                <p>深度分析生成的候选方案会显示在这里；可调整参数并评估预期效果。</p>
                <button type="button" className="ain-button ain-primary" onClick={focusQuestion}>去提问</button>
              </> : <>
                <h2>完成研判后比较方案</h2>
                <p>提出需要处理的网络问题后，可在此查看候选方案，并对比参数调整前后的仿真指标。</p>
                <button type="button" className="ain-button ain-primary" onClick={focusQuestion}>去提问</button>
              </>}
            </div>}
          {transferred && forecastPending && <p className="ain-load-state" role="status">正在研判所选风险，方案将在结果返回后展示。</p>}
          <div ref={setPlansHost} hidden={!hasAnalysis} />
        </section>
      </div>
      <WorkspaceStageFooter tab={activeTab} guidance={stageGuidance} onSelectTab={selectTab} onAsk={focusQuestion} />
    </section>
    <QueryPanel analysisMode={v2Mode ? "v2" : "v1"} activeTab={activeTab} v2={v2}
      prefillQuestion={caseQuestion} analysisNotice={analysisNotice.key === contextKey ? analysisNotice.text : ""} referenceControls={<ReferenceWindowControls key={contextKey} state={clock} act={act} scope={scope} disabled={loading || Boolean(source.error)} />} query={visibleQuery} scenario={config.scenario} window={scope}
      onOpenForecast={() => forecast.open()} forecastDisabled={source.status !== "ready" || clock.locked}
      forecastLabel={forecastEntryLabel} forecastAlertCount={forecastEntryCount} forecastResultTime={forecastEntryTime}
      forecastReview={forecastReview}
      forecastContext={transferred ?? undefined} forecastPending={forecastPending}
      onForecastQuestion={askForecast} onLeaveForecast={leaveForecast}
      disabled={!data?.metrics.length || loading || Boolean(source.error)} data={data}
      spatial={visibleSpatial.data} spatialPending={visibleSpatial.loading} spatialError={visibleSpatial.error}
      onSpatialRetry={visibleSpatial.retry} focusedApId={activeSnapshot ? activeSnapshot.focusedApId : focusedApId}
      dataLoading={loading || (source.status === "ready" && !windowLoaded && !windowError)} dataError={source.error || windowError} onSubmitAnalysis={submitAnalysis}
      replay={{ playing: clock.playing, currentTime, analysisTime: activeSnapshot?.data.scope.end ?? null,
        viewTime: displayedTime, mode: clock.viewMode, canAnalyzeQuestionTime: source.status === "ready", hasCurrentData: Boolean(data?.metrics.length),
        onFreeze: () => act({ type: "freeze" }), onExit: () => act({ type: "live" }) }} />

    {forecast.session && <ForecastDialog request={forecast.session.request} result={forecast.result} pending={forecast.pending}
      error={forecast.error} onClose={forecast.close} onRefresh={forecast.refresh} onAnalyze={reviewForecast}
      canAnalyze={!clock.locked && clock.viewMode !== "history" && source.status === "ready"} fixedView={clock.viewMode === "analysis"}
      follow={forecast.follow} onToggleFollow={forecast.toggleFollow} followStepMinutes={forecast.followStepMinutes}
      onHorizonChange={forecast.setHorizonMinutes} currentTime={currentTime} />}
  </main>
  </WorkspacePresentationContext.Provider>;
}
