import type { Diagnosis, MetricKey, PerformanceHint, QueryScope } from "../types/backend";
import { evidenceLabel, evidenceNumber, evidenceText, evidenceUnit } from "../components/analysis/diagnosisPresentation";
import { displayMetric } from "../services/metrics";

export function sameQueryScope(a: QueryScope, b: QueryScope) {
  return a.scenario === b.scenario && a.start === b.start && a.end === b.end;
}
export function diagnosisMetric(result: Diagnosis): MetricKey {
  if (result.answerFocus?.kind === 'congestion') return 'resourceUtilizationPct';
  if (result.answerFocus?.kind === 'coverage') return 'rsrpDbm';
  const keys: Record<string, MetricKey> = {
    rsrp: "rsrpDbm", sinr: "sinrDb", throughput: "throughputMbps",
    prb_usage: "resourceUtilizationPct", packet_loss: "packetLossPct",
  };
  const evidenceMetric = keys[result.evidence[0]?.metric];
  if (evidenceMetric) return evidenceMetric;
  if (/拥塞|负载|congestion/i.test(result.anomalyType)) return "resourceUtilizationPct";
  if (/覆盖|coverage/i.test(result.anomalyType)) return "rsrpDbm";
  return "throughputMbps";
}

export function performanceHintText(hint: PerformanceHint) {
  const labels: Record<string, [string, string]> = {
    rsrp: ["RSRP", "dBm"], sinr: ["SINR", "dB"], throughput: ["吞吐量", "Mbps"],
    prb_usage: ["PRB占用率", "%"], packet_loss: ["丢包率", "%"],
    sinr_low_share: ["低SINR采样占比", "%"], weak_coverage_ratio: ["弱覆盖采样占比", "%"],
    congestion_ratio: ["拥塞采样占比", "%"],
  };
  const [label, unit] = labels[hint.metric] ?? [hint.metric || "性能指标", ""];
  const ratio = /(?:_ratio|_share)$/.test(hint.metric);
  const value = (n: number) => Number.isFinite(n) ? displayMetric(ratio ? n * 100 : n) : "未提供";
  return `${hint.apId || "未指定对象"} · ${label} ${value(hint.value)}${unit ? ` ${unit}` : ""}；提示阈值 ${value(hint.threshold)}${unit ? ` ${unit}` : ""}`;
}

export type VerdictTone = "danger" | "warning" | "normal" | "info";

export interface DiagnosisVerdict {
  target: string;
  type: string;
  stateLabel: string;
  summary: string;
  tone: VerdictTone;
}

function targetText(ids: string[]) {
  const unique = [...new Set(ids.map(id => id.trim()).filter(Boolean))];
  if (!unique.length) return "";
  if (unique.length <= 2) return unique.join("、");
  return `${unique[0]} 等 ${unique.length} 个 AP`;
}

function currentStateLabel(result: Diagnosis) {
  if (result.currentState === "fault_active") return "当前故障中";
  if (result.currentState === "recovered_in_window") return "窗口内故障·已恢复";
  if (result.currentState === "performance_warning") return "性能提示（未确诊）";
  return "未发现明显异常";
}

/** 把后端的结构化研判收束成一句可快速扫读的结论，正文细节仍保留在下方。 */
export function diagnosisVerdict(result: Diagnosis): DiagnosisVerdict {
  const focus = result.answerFocus;
  const target = targetText(focus?.targetAps.length ? focus.targetAps : focus?.observedAps ?? result.affectedAps);
  const hourNote = result.anomalyScope === "hour" ? "仅个别片段越阈，不代表整窗持续异常。" : "";

  if (result.state === "empty") {
    return { target: "", type: "暂无可分析数据", stateLabel: "暂无数据", tone: "info", summary: "请更换数据范围后重试。" };
  }

  if (focus?.status === "insufficient") {
    return {
      target, type: focus.label || "证据不足", stateLabel: "证据不足", tone: "info",
      summary: "现有数据不足以确认该专项结论，仅可参考已返回的指标。",
    };
  }
  if (focus?.status === "not_confirmed") {
    return {
      target, type: focus.label || "未确诊", stateLabel: "未确诊", tone: "warning",
      summary: "现有规则结果未确诊该专项，暂不提供其他异常的处理方案。",
    };
  }
  if (focus?.status === "no_fault" || result.state === "normal") {
    const performance = result.currentState === "performance_warning";
    return {
      target,
      type: performance ? "性能提示" : "未发现明显异常",
      stateLabel: performance ? "性能提示（未确诊）" : "未发现明显异常",
      tone: performance ? "warning" : "normal",
      summary: `结论限于已返回的指标和诊断规则${hourNote ? `；${hourNote}` : "。"}`,
    };
  }

  return {
    target,
    type: result.anomalyType || "网络异常",
    stateLabel: currentStateLabel(result),
    tone: result.currentState === "fault_active" ? "danger" : "warning",
    summary: hourNote,
  };
}

export interface DiagnosisKeyFact {
  key: string;
  label: string;
  value: string;
  unit: string;
  threshold: string;
  status: string;
  tone: "danger" | "warning";
  object?: string;
}

function factValue(metric: string, value: number | undefined, threshold: number | undefined, status: string, object?: string)
  : Omit<DiagnosisKeyFact, "key"> {
  const unit = evidenceUnit(metric);
  const suffix = unit ? ` ${unit}` : "";
  const valueNumber = typeof value === "number" ? evidenceNumber(metric, value) : undefined;
  const thresholdNumber = typeof threshold === "number" ? evidenceNumber(metric, threshold) : threshold;
  const statusLabel = status || "提示";
  return {
    label: evidenceLabel(metric),
    value: displayMetric(valueNumber),
    unit,
    threshold: Number.isFinite(thresholdNumber) ? `阈值 ${displayMetric(thresholdNumber)}${suffix}` : "",
    status: statusLabel,
    tone: /异常|越阈|故障/.test(statusLabel) ? "danger" : "warning",
    ...(object ? { object } : {}),
  };
}

/** 首屏只放最重要的 4 项指标，其余证据放在可展开区域中。 */
export function diagnosisKeyFacts(result: Diagnosis): DiagnosisKeyFact[] {
  const evidence = result.evidence.filter(item => item.status !== "正常" || result.evidence.length <= 4);
  if (evidence.length) {
    return evidence.slice(0, 4).map((item, index) => ({
      ...factValue(item.metric, item.value, item.threshold, item.status),
      key: `evidence-${item.metric}-${index}`,
    }));
  }
  return result.performanceHints.slice(0, 4).map((hint, index) => ({
    ...factValue(hint.metric, hint.value, hint.threshold, "提示", hint.apId || undefined),
    key: `hint-${hint.apId}-${hint.metric}-${index}`,
  }));
}

export function diagnosisParagraphs(result: Diagnosis) {
  if (result.answerFocus?.sections.length) return result.answerFocus.sections;
  const anomaly = result.state === "anomaly";
  const hints = result.performanceHints ?? [];
  const performance = result.state !== "empty" && !anomaly && (result.currentState === "performance_warning" || hints.length > 0);
  const objects = result.affectedAps.join("、") || "尚未明确的异常对象";
  const alarms = result.alarms.filter(item => item.time && result.affectedAps.includes(item.ap));
  const timing = result.anomalySpans?.length
    ? ""
    : alarms.length
      ? `有 ${alarms.length} 条相关告警；告警时刻不能直接确定连续故障时长。`
      : "尚无明确的故障起止时间，当前结论针对所选分析范围。";
  const candidate = result.candidates[0];
  const reasons = [candidate?.cause || result.cause, ...(candidate?.against || []).slice(0, 2)].filter(Boolean);
  const finding = result.currentState === "recovered_in_window"
    ? `${objects} 在所选窗口内出现过异常，截至分析时刻已恢复。`
    : `${objects} 在所选窗口内被判定存在异常。`;
  const hintReasons = hints.map(h => `${h.apId || "未指定对象"}：${h.cause || "尚无具体原因"}`).join("；");
  const hintAdvice = [...new Set(hints.map(h => h.suggestion).filter(Boolean))].join("；");
  return [
    { title: "研判结论", text: result.state === "empty" ? "此范围没有可分析数据，请更换数据范围。"
      : anomaly ? `${finding}主异常概括为${result.anomalyType || "网络异常"}${result.level ? `（主异常等级：${result.level}）` : ""}。${timing}`
        : performance ? `当前范围未确诊故障，但存在性能提示${hints.length ? `，涉及${[...new Set(hints.map(h => h.apId).filter(Boolean))].join("、") || "部分对象"}` : ""}，需要结合下方指标继续观察。`
          : "当前范围未发现明显异常；结论限于已返回的指标和诊断规则。" },
    { title: "判断依据", text: result.evidence.length
      ? result.evidence.slice(0, 4).map(item => `${evidenceText(item)}${item.status ? `（${item.status}）` : ""}`).join("；") + "。"
      : performance && hints.length ? hints.map(performanceHintText).join("；") + "。"
        : "尚无逐项指标证据，可结合下方真实采样趋势核查。" },
    { title: "原因与限制", text: anomaly
      ? `${reasons.length ? reasons.join("；") : "当前证据不足以确认具体原因"}。候选原因仍需验证，不能直接视为已确认根因。`
      : performance ? `${hintReasons || "现有结果仅提示性能变化，尚无具体原因"}。性能提示不等于确诊故障。`
        : "现有结果不足以排除短时异常或尚未采集的因素。" },
    { title: "处理与预估", text: anomaly && result.suggestion.trim()
      ? `${result.suggestion}。预计效果需要对应的仿真数据支持。`
      : performance ? `${hintAdvice || "持续观察提示涉及的指标，必要时补充采样或人工检查"}。本项建议不代表已完成配置或效果仿真。`
        : "继续观察关键指标；出现异常后再确定调整方案。" },
  ];
}
