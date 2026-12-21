/**
 * 校园 V2 独立分析接口的前端契约与运行时解析。
 *
 * 字段来源：docs/V2-frontend-contract.md。
 * steps / initial_violations / hypotheses / hypothesis_summary 是增量字段，
 * 旧服务不返回时保持 undefined，由页面隐藏对应区块。
 */

export type V2VersionValue = string | number | boolean | null;
export type V2Versions = Record<string, V2VersionValue>;

export interface V2Evidence {
  id: string;
  tool: string;
  status: string;
  cited: boolean;
  versions?: V2Versions;
}

export interface V2Step {
  step: number;
  tool: string;
  status: string;
  evidence_id: string | null;
}

export interface V2Hypothesis {
  hypothesis_id: string;
  statement: string;
  test_id: string | null;
  test_name: string | null;
  status: string;
  verifiable: boolean | null;
  evidence_id: string | null;
  supersedes_id: string | null;
  superseded_by: string | null;
}

export interface V2HypothesisSummary {
  total: number;
  by_status: Record<string, number>;
  external_suggestions: number;
}

export interface V2Check {
  status?: string;
  violations: string[];
}

export interface V2MetricCheck {
  metric: string;
  value: string;
  unit: string;
  ap_ids: string[];
  references: string[];
  stat: string;
  period: string;
  sources: string[];
  ok: boolean;
}

export interface V2MetricsCheck extends V2Check {
  checked?: number;
  checks?: V2MetricCheck[];
}

export interface V2AnswerValidation {
  ok: boolean;
  violations: string[];
  cited_evidence?: string[];
  valid_evidence?: string[];
  window?: V2Check;
  metrics?: V2MetricsCheck;
}

export interface V2Data {
  status: string;
  answer: string | null;
  tool_calls: number;
  retry_count: number;
  answer_validation: V2AnswerValidation | null;
  evidence: V2Evidence[];
  versions: V2Versions | null;
  steps?: V2Step[];
  initial_violations?: string[];
  hypotheses?: V2Hypothesis[];
  hypothesis_summary?: V2HypothesisSummary | null;
}

export interface V2Response {
  code: number;
  message: string;
  data: V2Data | null;
  httpStatus: number;
}

type RawRecord = Record<string, unknown>;

function asRecord(value: unknown): RawRecord | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as RawRecord
    : null;
}

function asString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asStrings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && item.length > 0)
    : [];
}

function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  return "";
}

function parseVersions(value: unknown): V2Versions | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const versions: V2Versions = {};
  for (const [key, raw] of Object.entries(source)) {
    if (typeof raw === "string" || typeof raw === "number" || typeof raw === "boolean" || raw === null) {
      versions[key] = raw;
    }
  }
  return versions;
}

function parseEvidence(value: unknown): V2Evidence | null {
  const source = asRecord(value);
  if (!source) return null;
  const id = asString(source.id);
  const tool = asString(source.tool);
  if (!id || !tool) return null;
  const evidence: V2Evidence = {
    id,
    tool,
    status: asString(source.status) || "unknown",
    cited: source.cited === true,
  };
  const versions = parseVersions(source.versions);
  if (versions) evidence.versions = versions;
  return evidence;
}

function parseStep(value: unknown, index: number): V2Step | null {
  const source = asRecord(value);
  if (!source) return null;
  const tool = asString(source.tool);
  if (!tool) return null;
  const evidenceId = asString(source.evidence_id);
  return {
    step: asNumber(source.step) ?? index + 1,
    tool,
    status: asString(source.status) || "unknown",
    evidence_id: evidenceId || null,
  };
}

function parseHypothesis(value: unknown): V2Hypothesis | null {
  const source = asRecord(value);
  if (!source) return null;
  const hypothesisId = asString(source.hypothesis_id);
  if (!hypothesisId) return null;
  const testId = asString(source.test_id);
  const testName = asString(source.test_name);
  const evidenceId = asString(source.evidence_id);
  const supersedesId = asString(source.supersedes_id);
  const supersededBy = asString(source.superseded_by);
  return {
    hypothesis_id: hypothesisId,
    statement: asString(source.statement),
    test_id: testId || null,
    test_name: testName || null,
    status: asString(source.status) || "pending",
    verifiable: typeof source.verifiable === "boolean" ? source.verifiable : null,
    evidence_id: evidenceId || null,
    supersedes_id: supersedesId || null,
    superseded_by: supersededBy || null,
  };
}

function parseHypothesisSummary(value: unknown): V2HypothesisSummary | null {
  const source = asRecord(value);
  if (!source) return null;
  const byStatusSource = asRecord(source.by_status) ?? {};
  const byStatus: Record<string, number> = {};
  for (const [key, count] of Object.entries(byStatusSource)) {
    const parsed = asNumber(count);
    if (parsed !== null) byStatus[key] = parsed;
  }
  return {
    total: asNumber(source.total) ?? 0,
    by_status: byStatus,
    external_suggestions: asNumber(source.external_suggestions) ?? 0,
  };
}

function parseCheck(value: unknown): V2Check | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const status = asString(source.status);
  return {
    ...(status ? { status } : {}),
    violations: asStrings(source.violations),
  };
}

function parseMetricCheck(value: unknown): V2MetricCheck | null {
  const source = asRecord(value);
  if (!source) return null;
  const metric = asString(source.metric);
  const rawValue = asText(source.value);
  if (!metric || !rawValue) return null;
  return {
    metric,
    value: rawValue,
    unit: asString(source.unit),
    ap_ids: asStrings(source.ap_ids),
    references: asStrings(source.references),
    stat: asString(source.stat),
    period: asString(source.period),
    sources: asStrings(source.sources),
    ok: source.ok === true,
  };
}

function parseMetricsCheck(value: unknown): V2MetricsCheck | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const status = asString(source.status);
  const checks = Array.isArray(source.checks)
    ? source.checks.map(parseMetricCheck).filter((item): item is V2MetricCheck => item !== null)
    : undefined;
  const metrics: V2MetricsCheck = {
    ...(status ? { status } : {}),
    violations: asStrings(source.violations),
  };
  const checked = asNumber(source.checked);
  if (checked !== null) metrics.checked = checked;
  if (checks !== undefined) metrics.checks = checks;
  return metrics;
}

function parseAnswerValidation(value: unknown): V2AnswerValidation | null {
  const source = asRecord(value);
  if (!source) return null;
  const validation: V2AnswerValidation = {
    ok: source.ok === true,
    violations: asStrings(source.violations),
  };
  if (Array.isArray(source.cited_evidence)) validation.cited_evidence = asStrings(source.cited_evidence);
  if (Array.isArray(source.valid_evidence)) validation.valid_evidence = asStrings(source.valid_evidence);
  const window = parseCheck(source.window);
  if (window) validation.window = window;
  const metrics = parseMetricsCheck(source.metrics);
  if (metrics) validation.metrics = metrics;
  return validation;
}

export function parseV2Data(value: unknown): V2Data {
  const source = asRecord(value) ?? {};
  const evidence = Array.isArray(source.evidence)
    ? source.evidence.map(parseEvidence).filter((item): item is V2Evidence => item !== null)
    : [];
  const steps = Array.isArray(source.steps)
    ? source.steps.map(parseStep).filter((item): item is V2Step => item !== null)
    : undefined;
  const hypotheses = Array.isArray(source.hypotheses)
    ? source.hypotheses.map(parseHypothesis).filter((item): item is V2Hypothesis => item !== null)
    : undefined;
  const data: V2Data = {
    status: asString(source.status),
    answer: typeof source.answer === "string" ? source.answer : null,
    tool_calls: asNumber(source.tool_calls) ?? steps?.length ?? evidence.length,
    retry_count: asNumber(source.retry_count) ?? 0,
    answer_validation: parseAnswerValidation(source.answer_validation),
    evidence,
    versions: parseVersions(source.versions) ?? null,
  };
  if (steps !== undefined) data.steps = steps;
  if (Array.isArray(source.initial_violations)) data.initial_violations = asStrings(source.initial_violations);
  if (hypotheses !== undefined) data.hypotheses = hypotheses;
  if (asRecord(source.hypothesis_summary)) {
    data.hypothesis_summary = parseHypothesisSummary(source.hypothesis_summary);
  }
  return data;
}

function defaultMessage(code: number, httpStatus: number): string {
  if (code === 0) return "分析完成";
  if (code === 40901) return "回答未通过核对";
  if (code === 40902) return "分析未在限定步数内完成";
  if (code === 50201) return "分析执行失败，请稍后重试";
  if (code === 50301) return "深度分析服务暂不可用";
  if (httpStatus === 400 || httpStatus === 422) return "请求参数不正确";
  if (httpStatus === 502) return "分析执行失败，请稍后重试";
  if (httpStatus === 503) return "深度分析服务暂不可用";
  return `深度分析返回异常（code ${code}）`;
}

function detailMessage(payload: unknown): string {
  const source = asRecord(payload);
  if (!source) return "";
  const detail = source.detail;
  if (typeof detail === "string") return detail.trim().slice(0, 600);
  if (!Array.isArray(detail)) return "";
  const messages = detail.flatMap(item => {
    if (typeof item === "string") return [item];
    const detailItem = asRecord(item);
    const message = asString(detailItem?.msg).trim();
    return message ? [message] : [];
  });
  return messages.join("；").slice(0, 600);
}

export function parseV2Response(payload: unknown, httpStatus: number): V2Response {
  if (httpStatus === 405) {
    return {
      code: 405,
      message: "深度分析暂未启用，请稍后重试或使用标准分析。",
      data: null,
      httpStatus,
    };
  }
  const source = asRecord(payload);
  const code = asNumber(source?.code);
  if (source && code !== null) {
    const rawData = asRecord(source.data);
    return {
      code,
      message: asString(source.message) || defaultMessage(code, httpStatus),
      data: rawData ? parseV2Data(rawData) : null,
      httpStatus,
    };
  }
  const detail = detailMessage(payload);
  return {
    code: httpStatus,
    message: detail || (httpStatus >= 400
      ? `深度分析请求失败（HTTP ${httpStatus}）`
      : "深度分析返回格式不正确"),
    data: null,
    httpStatus,
  };
}
