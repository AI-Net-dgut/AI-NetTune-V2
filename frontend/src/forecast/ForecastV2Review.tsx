import { record } from "../history/store";
import { useContext, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { WorkspacePresentationContext } from "../pages/workbench/WorkspacePresentationContext";
import { analyzeV2Forecast, V2RequestError } from "../v2/api";
import type { V2Response } from "../v2/contract";
import { fallbackFromForecastError, fallbackFromForecastResponse } from "../v2/fallback";
import V2ForecastCharts from "../v2/V2ForecastCharts";
import V2Plan from "../v2/V2Plan";
import V2Result from "../v2/V2Result";
import type { ForecastHandoff } from "./types";

interface ReviewState {
  pending: boolean;
  response: V2Response | null;
  error: string;
}

/**
 * 预测研判 V2：只把预测快照 id 和所选风险交给 /api/v2/agent/forecast/chat，
 * 图表只用响应内预测序列，不回退工作台当前窗口的历史实测图。
 */
export default function ForecastV2Review({
  handoff,
  reviewKey = "",
  onStatusChange,
  onOpenForecast,
}: {
  handoff: ForecastHandoff;
  reviewKey?: string;
  onStatusChange?: (key: string, pending: boolean, failed?: boolean, reason?: string) => void;
  onOpenForecast?: () => void;
}) {
  const workspace = useContext(WorkspacePresentationContext);
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ReviewState>({ pending: true, response: null, error: "" });
  const { result, alertId, question, targetWindow } = handoff;
  const alert = result.alerts.find(item => item.id === alertId);
  const alertTitle = alert
    ? (alert.title.includes(alert.target) ? alert.title : `${alert.target} · ${alert.title}`)
    : "";
  const recordQuestion = question?.trim() || alertTitle || "预测风险详细研判";
  const message = question?.trim()
    || (alert ? `针对所选预测风险（${alert.target}）进行研判，说明原因、影响与处置方案。` : "分析本次预测窗口内的风险和处置方案。");
  const scope = {
    scenario: result.scenario,
    start: result.history.start,
    end: result.history.end,
  };
  const forecastMeta = {
    forecastId: result.id,
    scenario: result.scenario,
    baseTime: result.baseTime,
    history: result.history,
    forecast: result.forecast,
    targetWindow: targetWindow ?? null,
    alertId: alertId ?? null,
    source: result.source,
  };

  useEffect(() => {
    const abort = new AbortController();
    let active = true;
    onStatusChange?.(reviewKey, true);
    const submittedAt = new Date().toISOString();
    const recordId = record({
      kind: "forecast-analysis",
      mode: "v2",
      question: recordQuestion,
      createdAt: submittedAt,
      scope,
      analysisTime: result.baseTime,
      status: "pending",
      payload: { v2: true, forecast: forecastMeta },
    });
    void analyzeV2Forecast({
      message,
      scenario: result.scenario,
      forecastId: result.id,
      alertId,
      targetWindow,
    }, abort.signal).then(response => {
      const success = response.code === 0 && response.data?.status === "success";
      record({
        id: recordId || undefined,
        kind: "forecast-analysis",
        mode: "v2",
        question: recordQuestion,
        createdAt: submittedAt,
        scope,
        analysisTime: result.baseTime,
        status: success ? "completed" : "failed",
        payload: { v2: true, response, forecast: forecastMeta },
      });
      if (!active) return;
      setState({ pending: false, response, error: "" });
      onStatusChange?.(reviewKey, false, !success, success ? undefined : fallbackFromForecastResponse(response)?.reason);
    }).catch(reason => {
      const error = reason instanceof Error ? reason.message : "预测研判失败，请稍后重试。";
      record({
        id: recordId || undefined,
        kind: "forecast-analysis",
        mode: "v2",
        question: recordQuestion,
        createdAt: submittedAt,
        scope,
        analysisTime: result.baseTime,
        status: abort.signal.aborted ? "cancelled" : "failed",
        payload: { v2: true, error, forecast: forecastMeta },
      });
      if (!active) return;
      setState({ pending: false, response: null, error });
      const kind = reason instanceof V2RequestError ? reason.kind : "unknown";
      onStatusChange?.(reviewKey, false, true, fallbackFromForecastError(kind)?.reason);
    });
    return () => {
      active = false;
      abort.abort();
    };
    // 组件按 reviewKey 重建；这里沿用 V1 预测研判的依赖写法，问题/风险或重试变化时重发。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, alertId, attempt, question, targetWindow, reviewKey, onStatusChange]);

  const response = state.response;
  const data = response?.data;
  const success = Boolean(response && response.code === 0 && data?.status === "success");
  const insufficient = data?.presentation?.verdict?.status === "insufficient_data";
  const failed = Boolean(state.error || (response && !success));
  const staleSnapshot = Boolean(response && (response.code === 409 || response.code === 40903));
  const charts = data?.charts ?? [];
  const planView = {
    pending: state.pending,
    error: state.error,
    result: response,
    question: recordQuestion,
    window: scope,
    requestId: 0,
  };

  return (
    <article className="ain-forecast-review ain-v2-forecast-review" aria-label="预测研判" aria-busy={state.pending}>
      {!workspace && (
        <header>
          <strong>{result.source === "demo" ? "示例 · " : ""}预测风险研判</strong>
          <span>{alertTitle || "整体预测态势"}</span>
        </header>
      )}
      {!workspace && question && <p className="ain-ai-user-question"><strong>本次未来提问</strong>{question}</p>}
      {!workspace && targetWindow && (
        <p className="ain-forecast-review-scope">关注时段：{targetWindow.start} — {targetWindow.end}（北京时间）</p>
      )}
      {!workspace && (
        <p className="ain-forecast-review-scope">基准：{result.baseTime} · 预测至：{result.forecast.end}（北京时间）</p>
      )}
      {state.pending && <p role="status">正在研判这份预测结果…</p>}
      {state.error && (
        <div role="alert">
          <p>{state.error}</p>
        </div>
      )}
      {response && <V2Result result={response} variant="forecast" />}
      {response && success && !insufficient && <V2ForecastCharts charts={charts} />}
      {response && success && !insufficient && charts.length === 0 && (
        <p className="ain-v2-note" role="note">本次研判未返回预测图表；未用历史实测图替代。</p>
      )}
      {failed && (
        <div className="ain-forecast-review-actions">
          <button
            type="button"
            className="ain-button"
            onClick={() => {
              setState({ pending: true, response: null, error: "" });
              setAttempt(value => value + 1);
            }}
          >
            重试预测研判
          </button>
          {staleSnapshot && onOpenForecast && (
            <button type="button" className="ain-button" onClick={onOpenForecast}>
              重新预览预测
            </button>
          )}
        </div>
      )}
      {workspace?.plansHost
        ? createPortal(
          <V2Plan view={planView} variant="forecast" />,
          workspace.plansHost,
        )
        : <V2Plan view={planView} variant="forecast" />}
    </article>
  );
}
