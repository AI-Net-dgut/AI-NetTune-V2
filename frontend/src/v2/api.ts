import { API_BASE } from "../services/apiBase";
import { parseV2Response, type V2Response } from "./contract";

/** 多工具分析会串行调用模型和工具，给足余量；V2 页面等待期间只显示“分析中”。 */
export const V2_TIMEOUT_MS = 240_000;

export class V2RequestError extends Error {
  readonly httpStatus: number | null;

  constructor(message: string, httpStatus: number | null = null) {
    super(message);
    this.name = "V2RequestError";
    this.httpStatus = httpStatus;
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
    const response = await fetcher(`${API_BASE}/api/v2/agent/chat`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        scenario: "校园",
        window_start: windowStart,
        window_end: windowEnd,
      }),
      signal: controller.signal,
    });
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      if (response.ok) {
        throw new V2RequestError("深度分析返回了无法解析的响应，请稍后重试。");
      }
      return {
        code: response.status,
        message: `深度分析请求失败（HTTP ${response.status}）`,
        data: null,
        httpStatus: response.status,
      };
    }
    return parseV2Response(payload, response.status);
  } catch (error) {
    if (error instanceof V2RequestError) throw error;
    if (controller.signal.aborted) {
      if (timedOut) {
        throw new V2RequestError(
          `深度分析超时（${V2_TIMEOUT_MS / 1000} 秒），请稍后重试或使用标准分析。`,
        );
      }
      if (signal?.aborted) throw new DOMException("请求已取消", "AbortError");
      throw new V2RequestError("深度分析请求已取消。");
    }
    throw new V2RequestError(
      "无法连接深度分析服务，请稍后重试或使用标准分析。",
    );
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abortFromCaller);
  }
}
