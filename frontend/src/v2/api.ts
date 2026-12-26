import { API_BASE } from "../services/apiBase";
import { parseV2Response, type V2Response } from "./contract";

/** 多工具分析会串行调用模型和工具，给足余量；V2 页面等待期间只显示“分析中”。 */
export const V2_TIMEOUT_MS = 240_000;

export type V2RequestFailureKind =
  | "parse"
  | "timeout"
  | "connection"
  | "cancelled"
  | "invalid"
  | "unknown";

export class V2RequestError extends Error {
  readonly httpStatus: number | null;
  readonly kind: V2RequestFailureKind;

  constructor(message: string, httpStatus: number | null = null, kind: V2RequestFailureKind = "unknown") {
    super(message);
    this.name = "V2RequestError";
    this.httpStatus = httpStatus;
    this.kind = kind;
  }
}

interface V2RequestLabels {
  name: string;
  parseMessage: string;
  timeoutMessage: string;
  cancelledMessage: string;
  connectionMessage: string;
}

const ANALYSIS_LABELS: V2RequestLabels = {
  name: "深度分析",
  parseMessage: "深度分析返回了无法解析的响应，请稍后重试。",
  timeoutMessage: `深度分析超时（${V2_TIMEOUT_MS / 1000} 秒），请稍后重试。`,
  cancelledMessage: "深度分析请求已取消。",
  connectionMessage: "无法连接深度分析服务，请稍后重试。",
};

const FORECAST_LABELS: V2RequestLabels = {
  name: "预测研判",
  parseMessage: "预测研判返回了无法解析的响应，请稍后重试。",
  timeoutMessage: `预测研判超时（${V2_TIMEOUT_MS / 1000} 秒），请稍后重试或重新预览预测。`,
  cancelledMessage: "预测研判请求已取消。",
  connectionMessage: "无法连接预测研判服务，请稍后重试或重新预览预测。",
};

async function requestV2(
  path: string,
  body: unknown,
  signal: AbortSignal | undefined,
  fetcher: typeof fetch,
  labels: V2RequestLabels,
): Promise<V2Response> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, V2_TIMEOUT_MS);
  const abortFromCaller = () => controller.abort();
  if (signal?.aborted) controller.abort();
  else signal?.addEventListener("abort", abortFromCaller, { once: true });

  try {
    const response = await fetcher(`${API_BASE}${path}`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      if (response.ok) {
        throw new V2RequestError(labels.parseMessage, null, "parse");
      }
      return {
        code: response.status,
        message: `${labels.name}请求失败（HTTP ${response.status}）`,
        data: null,
        httpStatus: response.status,
      };
    }
    return parseV2Response(payload, response.status);
  } catch (error) {
    if (error instanceof V2RequestError) throw error;
    if (controller.signal.aborted) {
      if (timedOut) throw new V2RequestError(labels.timeoutMessage, null, "timeout");
      if (signal?.aborted) throw new DOMException("请求已取消", "AbortError");
      throw new V2RequestError(labels.cancelledMessage, null, "cancelled");
    }
    throw new V2RequestError(labels.connectionMessage, null, "connection");
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abortFromCaller);
  }
}

/**
 * 调用独立 V2 分析接口。
 *
 * 与 V1 的 request 不同：HTTP 200 下的 40901/40902 必须保留 data 中的校验信息，
 * 不能当作普通业务错误直接抛出。HTTP 400/502/503 同样交给页面按 message 展示。
 */
export async function analyzeV2(
  message: string,
  windowStart: string,
  windowEnd: string,
  signal?: AbortSignal,
  fetcher: typeof fetch = fetch,
): Promise<V2Response> {
  return requestV2("/api/v2/agent/chat", {
    message,
    scenario: "校园",
    window_start: windowStart,
    window_end: windowEnd,
  }, signal, fetcher, ANALYSIS_LABELS);
}

export interface V2ForecastAnalysisInput {
  message: string;
  scenario?: string;
  forecastId: string;
  alertId?: string | null;
  targetWindow?: { start: string; end: string } | null;
}

/**
 * 调用 V2 预测研判接口。
 *
 * forecast_id 来自同一进程内 /api/forecast/preview 的 data.id；本函数不请求预览。
 * 预测数据不作为历史实测证据，页面也不回退到当前窗口图表。
 */
export async function analyzeV2Forecast(
  input: V2ForecastAnalysisInput,
  signal?: AbortSignal,
  fetcher: typeof fetch = fetch,
): Promise<V2Response> {
  if (!input.forecastId.trim()) {
    throw new V2RequestError("本次预测缺少快照编号，请重新预览预测后再研判。", null, "invalid");
  }
  const body: Record<string, unknown> = {
    message: input.message.trim(),
    scenario: input.scenario || "校园",
    forecast_id: input.forecastId,
    include_debug: false,
  };
  if (input.alertId) body.alert_id = input.alertId;
  if (input.targetWindow) body.target_window = input.targetWindow;
  return requestV2("/api/v2/agent/forecast/chat", body, signal, fetcher, FORECAST_LABELS);
}
