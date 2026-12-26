import type { V2Response } from "./contract";
import type { V2RequestFailureKind } from "./api";

/** 深度分析无法完成时，页面改用指标规则研判继续给出结果。 */
export const FALLBACK_METHOD = "指标规则研判";
/** 预测深度研判无法完成时，页面改用常规预测研判继续给出结果。 */
export const FORECAST_FALLBACK_METHOD = "规则预测研判";

export interface V2Fallback {
  reason: string;
  method: string;
}

const fallback = (reason: string): V2Fallback => ({ reason, method: FALLBACK_METHOD });

/** 根据 V2 响应判断是否需要自动降级。 */
export function fallbackFromV2Response(response: V2Response): V2Fallback | null {
  const data = response.data;
  if (response.code === 0 && data?.status === "success") {
    return data.presentation?.verdict?.status === "insufficient_data"
      ? fallback("当前窗口未取得可用采样")
      : null;
  }
  if (response.code === 40901 || data?.status === "validation_failed") return fallback("深度结论未通过数值核对");
  if (response.code === 40902 || data?.status === "max_steps_reached") return fallback("深度分析步骤已达上限");
  if (response.code === 50201 || response.httpStatus === 502) return fallback("深度分析服务暂不可用");
  if (response.code === 50301 || response.httpStatus === 503) return fallback("深度分析服务未启用");
  if (response.httpStatus === 405) return fallback("深度分析未启用");
  if (response.httpStatus === 400 || response.httpStatus === 422) return fallback("该问题暂不支持深度分析");
  return fallback("深度分析未完成");
}

/** 根据网络/超时/解析异常判断是否需要自动降级。 */
export function fallbackFromV2Error(kind: V2RequestFailureKind | null | undefined): V2Fallback | null {
  if (kind === "cancelled") return null;
  if (kind === "timeout") return fallback("深度分析超时");
  if (kind === "parse") return fallback("深度分析返回异常");
  if (kind === "connection") return fallback("无法连接深度分析服务");
  if (kind === "invalid") return fallback("深度分析请求不完整");
  return fallback("深度分析未完成");
}

/** 根据 V2 预测响应判断是否需要自动降级。 */
export function fallbackFromForecastResponse(response: V2Response): V2Fallback | null {
  const data = response.data;
  if (response.code === 0 && data?.status === "success") return null;
  const reason = (text: string): V2Fallback => ({ reason: text, method: FORECAST_FALLBACK_METHOD });
  if (response.code === 409 || response.code === 40903 || response.httpStatus === 409) return reason("预测快照已失效");
  if (response.code === 40901 || data?.status === "validation_failed") return reason("预测结论未通过数值核对");
  if (response.code === 40902 || data?.status === "max_steps_reached") return reason("预测研判步骤已达上限");
  if (response.code === 50201 || response.httpStatus === 502) return reason("预测研判服务暂不可用");
  if (response.code === 50301 || response.httpStatus === 503) return reason("预测研判服务未启用");
  if (response.httpStatus === 400 || response.httpStatus === 422) return reason("本次预测暂不支持深度研判");
  return reason("深度预测研判未完成");
}

/** 根据预测请求的网络/超时/解析异常判断是否需要自动降级。 */
export function fallbackFromForecastError(kind: V2RequestFailureKind | null | undefined): V2Fallback | null {
  if (kind === "cancelled") return null;
  const reason = (text: string): V2Fallback => ({ reason: text, method: FORECAST_FALLBACK_METHOD });
  if (kind === "timeout") return reason("预测研判超时");
  if (kind === "parse") return reason("预测研判返回异常");
  if (kind === "connection") return reason("无法连接预测研判服务");
  if (kind === "invalid") return reason("预测研判请求不完整");
  return reason("深度预测研判未完成");
}

/** 深度分析在结构上不可用时（例如场景不支持），直接说明原因。 */
export function fallbackFromUnavailable(reason: string): V2Fallback {
  const text = reason.trim();
  if (/校园/.test(text)) return fallback("当前场景暂不支持深度分析");
  if (/示例预测/.test(text)) return fallback("示例预测缺少深度分析所需快照");
  if (/快照/.test(text)) return fallback("本次预测缺少可用快照");
  if (/暂不可用/.test(text)) return fallback("本次预测暂不可用");
  return fallback(text || "当前问题暂不适合深度分析");
}
