import type { MetricKey } from "../../types/backend";
import { METRIC_META } from "../../types/backend";
import type { ParameterValue, PlanParameter } from "../../types/plan";

const HIGHER_BETTER = new Set<MetricKey>(["rsrpDbm", "sinrDb", "throughputMbps"]);
const LOWER_BETTER = new Set<MetricKey>(["latencyMs", "packetLossPct", "retransmissions", "resourceUtilizationPct"]);

export type MetricTone = "better" | "worse" | "flat" | "unknown";

export interface MetricJudgement {
  delta: number | null;
  label: string;
  tone: MetricTone;
}

/** 判断指标变化方向：不同指标有各自的好坏方向，不能把数值上升一律标成改善。 */
export function judgeMetric(key: MetricKey, before: number | null, after: number | null): MetricJudgement {
  if (before === null || after === null || !Number.isFinite(before) || !Number.isFinite(after)) {
    return { delta: null, label: "无法比较", tone: "unknown" };
  }
  const delta = after - before;
  const tolerance = Math.max(0.05, Math.abs(before) * 0.001);
  if (Math.abs(delta) <= tolerance) return { delta, label: "基本不变", tone: "flat" };
  if (!HIGHER_BETTER.has(key) && !LOWER_BETTER.has(key)) return { delta, label: "不判定", tone: "unknown" };
  const better = HIGHER_BETTER.has(key) ? delta > 0 : delta < 0;
  return { delta, label: better ? "改善" : "变差", tone: better ? "better" : "worse" };
}

export function deltaUnit(key: MetricKey): string {
  const meta = METRIC_META[key];
  if (meta.unit === "dBm") return "dB";
  if (meta.unit === "%") return "个百分点";
  return meta.unit;
}

export function formatParameterValue(param: PlanParameter, value: ParameterValue | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  if (param.type === "enum") {
    return param.options.find(option => option.value === String(value))?.label ?? String(value);
  }
  return `${value}${param.unit ? ` ${param.unit}` : ""}`;
}
