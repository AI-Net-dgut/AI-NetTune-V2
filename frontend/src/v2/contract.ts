/**
 * 校园 V2 独立分析接口的前端契约与运行时解析。
 *
 * 字段来源：docs/V2-frontend-contract.md。
 * steps / initial_violations / hypotheses / hypothesis_summary 是增量字段，
 * 旧服务不返回时保持 undefined，由页面隐藏对应区块。
 */

export type V2VersionValue = string | number | boolean | null;
export type V2Versions = Record<string, V2VersionValue>;

export interface V2EvidenceTarget {
  object_type: string;
  object_id: string;
  metric: string;
}

export interface V2Evidence {
  id: string;
  tool: string;
  status: string;
  cited: boolean;
  versions?: V2Versions;
  title?: string;
  summary?: string;
  window?: V2WindowRange;
  data_status?: string;
  targets?: V2EvidenceTarget[];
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

export interface V2WindowRange {
  start: string;
  end: string;
}

export interface V2PresentationThreshold {
  value: string;
  operator: string;
  label: string;
}

export interface V2PresentationFact {
  id: string;
  object_type: string;
  object_id: string;
  metric: string;
  label: string;
  value: string;
  unit: string;
  stat: string;
  period: string;
  window: V2WindowRange | null;
  threshold: V2PresentationThreshold | null;
  assessment: string;
  sample_count: number | null;
  evidence_ids: string[];
  source_tool: string;
}

export interface V2Verdict {
  status: string;
  label: string;
  target: string;
  severity: string;
  current_state: string;
  summary: string;
  confidence_note: string;
}

export interface V2Cause {
  statement: string;
  status: string;
  rationale: string;
  supporting_evidence_ids: string[];
  against_evidence_ids: string[];
  limitations: string[];
}

export interface V2Recommendation {
  title: string;
  detail: string;
  targets: string[];
  expected_effect: string;
  risk: string;
  evidence_ids: string[];
  plan_id: string;
}

export interface V2DataQuality {
  requested_window: V2WindowRange | null;
  effective_window: V2WindowRange | null;
  data_status: string;
  range_notice: string;
  sample_count: number | null;
}

export interface V2CoverageItem {
  key: string;
  label: string;
}

export interface V2Coverage {
  checked: V2CoverageItem[];
  not_checked: V2CoverageItem[];
}

export interface V2PlanParameter {
  name: string;
  current: string;
  suggested: string;
  unit: string;
}

export interface V2PlanEffect {
  metric: string;
  before: string;
  after: string;
  unit: string;
  delta: string;
}

export interface V2PlanCandidate {
  id: string;
  name: string;
  target_ap: string;
  parameters: V2PlanParameter[];
  effects: V2PlanEffect[];
  rationale: string;
  prerequisites: string[];
  risks: string[];
  evidence_ids: string[];
  source: string;
}

export interface V2ChartThreshold {
  metric: string;
  value: number | null;
  unit: string;
  operator: string;
  label: string;
}

export interface V2ChartCriterion {
  min_ratio?: number;
  min_minutes?: number;
}

export interface V2Chart {
  kind: string;
  object_type: string;
  object_id: string;
  metric: string;
  window: V2WindowRange | null;
  evidence_ids: string[];
  /**
   * 预测图表携带降采样序列；其它图表（对比、频谱、用户影响、假设检验）
   * 也使用同名扩展字段。保留原始对象，由对应图表组件按类型校验。
   */
  series?: unknown;
  forecast_window?: V2WindowRange | null;
  source?: string;
  unit?: string;
  threshold?: V2ChartThreshold | null;
  criterion?: V2ChartCriterion | null;
  has_interval?: boolean;
  related_alert_ids?: string[];
  band_count?: number | null;
  series_id?: string;
}

/**
 * 面向用户的结构化展示结果（后端补充清单中的可选 data.presentation）。
 * 所有字段都按“缺失即回退现有字段”处理：旧服务不返回时保持 undefined，
 * 页面继续使用 answer_validation.metrics.checks 与 hypotheses。
 */
export interface V2Presentation {
  verdict?: V2Verdict;
  facts?: V2PresentationFact[];
  causes?: V2Cause[];
  limitations?: string[];
  recommendations?: V2Recommendation[];
  plan_absent_reason?: string;
  data_quality?: V2DataQuality;
  coverage?: V2Coverage;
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
  presentation?: V2Presentation;
  /** 组长确认的顶层字段：plans/charts 为对象数组，plan_absent_reason 为字符串。 */
  plans?: V2PlanCandidate[];
  charts?: V2Chart[];
  plan_absent_reason?: string;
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
  const title = asString(source.title);
  const summary = asString(source.summary);
  const dataStatus = asString(source.data_status);
  const window = parseWindowRange(source.window);
  const targets = parseEvidenceTargets(source.targets);
  if (title) evidence.title = title;
  if (summary) evidence.summary = summary;
  if (dataStatus) evidence.data_status = dataStatus;
  if (window) evidence.window = window;
  if (targets !== undefined) evidence.targets = targets;
  return evidence;
}

function parseEvidenceTargets(value: unknown): V2EvidenceTarget[] | undefined {
  if (!Array.isArray(value)) return undefined;
  return value.flatMap(item => {
    const source = asRecord(item);
    if (!source) return [];
    const objectId = asString(source.object_id);
    const metric = asString(source.metric);
    if (!objectId && !metric) return [];
    return [{ object_type: asString(source.object_type), object_id: objectId, metric }];
  });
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

function parseWindowRange(value: unknown): V2WindowRange | null {
  const source = asRecord(value);
  if (!source) return null;
  const start = asString(source.start);
  const end = asString(source.end);
  return start || end ? { start, end } : null;
}

function parsePresentationVerdict(value: unknown): V2Verdict | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const verdict: V2Verdict = {
    status: asString(source.status),
    label: asString(source.label),
    target: asString(source.target),
    severity: asString(source.severity),
    current_state: asString(source.current_state),
    summary: asString(source.summary),
    confidence_note: asString(source.confidence_note),
  };
  return Object.values(verdict).some(Boolean) ? verdict : undefined;
}

function parsePresentationThreshold(value: unknown): V2PresentationThreshold | null {
  const source = asRecord(value);
  if (!source) return null;
  const threshold: V2PresentationThreshold = {
    value: asText(source.value),
    operator: asString(source.operator),
    label: asString(source.label),
  };
  return Object.values(threshold).some(Boolean) ? threshold : null;
}

function parsePresentationFact(value: unknown, index: number): V2PresentationFact | null {
  const source = asRecord(value);
  if (!source) return null;
  const valueText = asText(source.value);
  const metric = asString(source.metric);
  const label = asString(source.label);
  if (!valueText && !metric && !label) return null;
  return {
    id: asString(source.id) || `F${index + 1}`,
    object_type: asString(source.object_type),
    object_id: asString(source.object_id),
    metric,
    label,
    value: valueText,
    unit: asString(source.unit),
    stat: asString(source.stat),
    period: asString(source.period),
    window: parseWindowRange(source.window),
    threshold: parsePresentationThreshold(source.threshold),
    assessment: asString(source.assessment),
    sample_count: asNumber(source.sample_count),
    evidence_ids: asStrings(source.evidence_ids),
    source_tool: asString(source.source_tool),
  };
}

function parsePresentationCause(value: unknown): V2Cause | null {
  const source = asRecord(value);
  if (!source) return null;
  const statement = asString(source.statement);
  if (!statement) return null;
  return {
    statement,
    status: asString(source.status),
    rationale: asString(source.rationale),
    supporting_evidence_ids: asStrings(source.supporting_evidence_ids),
    against_evidence_ids: asStrings(source.against_evidence_ids),
    limitations: asStrings(source.limitations),
  };
}

function parsePresentationRecommendation(value: unknown): V2Recommendation | null {
  const source = asRecord(value);
  if (!source) return null;
  const title = asString(source.title);
  const detail = asString(source.detail);
  if (!title && !detail) return null;
  return {
    title,
    detail,
    targets: asStrings(source.targets),
    expected_effect: asString(source.expected_effect),
    risk: asString(source.risk),
    evidence_ids: asStrings(source.evidence_ids),
    plan_id: asString(source.plan_id),
  };
}

function parsePresentationDataQuality(value: unknown): V2DataQuality | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const quality: V2DataQuality = {
    requested_window: parseWindowRange(source.requested_window),
    effective_window: parseWindowRange(source.effective_window),
    data_status: asString(source.data_status),
    range_notice: asString(source.range_notice),
    sample_count: asNumber(source.sample_count),
  };
  const hasContent = Boolean(
    quality.requested_window
    || quality.effective_window
    || quality.data_status
    || quality.range_notice
    || quality.sample_count !== null,
  );
  return hasContent ? quality : undefined;
}

function parseCoverageItems(value: unknown): V2CoverageItem[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap(item => {
    if (typeof item === "string") return item ? [{ key: item, label: item }] : [];
    const source = asRecord(item);
    if (!source) return [];
    const key = asString(source.key);
    const label = asString(source.label);
    return key || label ? [{ key, label }] : [];
  });
}

function parsePresentation(value: unknown): V2Presentation | undefined {
  const source = asRecord(value);
  if (!source) return undefined;
  const presentation: V2Presentation = {};
  const verdict = parsePresentationVerdict(source.verdict);
  if (verdict) presentation.verdict = verdict;
  if (Array.isArray(source.facts)) {
    presentation.facts = source.facts
      .map(parsePresentationFact)
      .filter((item): item is V2PresentationFact => item !== null);
  }
  if (Array.isArray(source.causes)) {
    presentation.causes = source.causes
      .map(parsePresentationCause)
      .filter((item): item is V2Cause => item !== null);
  }
  if (Array.isArray(source.limitations)) presentation.limitations = asStrings(source.limitations);
  if (Array.isArray(source.recommendations)) {
    presentation.recommendations = source.recommendations
      .map(parsePresentationRecommendation)
      .filter((item): item is V2Recommendation => item !== null);
  }
  if (typeof source.plan_absent_reason === "string") {
    presentation.plan_absent_reason = source.plan_absent_reason;
  }
  const dataQuality = parsePresentationDataQuality(source.data_quality);
  if (dataQuality) presentation.data_quality = dataQuality;
  const coverage = asRecord(source.coverage);
  if (coverage) {
    presentation.coverage = {
      checked: parseCoverageItems(coverage.checked),
      not_checked: parseCoverageItems(coverage.not_checked),
    };
  }
  return Object.keys(presentation).length > 0 ? presentation : undefined;
}

function parsePlanParameters(value: unknown): V2PlanParameter[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap(item => {
    const source = asRecord(item);
    if (!source) return [];
    const name = asString(source.name);
    const current = asText(source.current);
    const suggested = asText(source.suggested);
    if (!name && !current && !suggested) return [];
    return [{ name, current, suggested, unit: asString(source.unit) }];
  });
}

function parsePlanEffects(value: unknown): V2PlanEffect[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap(item => {
    const source = asRecord(item);
    if (!source) return [];
    const metric = asString(source.metric);
    const before = asText(source.before);
    const after = asText(source.after);
    if (!metric && !before && !after) return [];
    return [{
      metric,
      before,
      after,
      unit: asString(source.unit),
      delta: asText(source.delta),
    }];
  });
}

function parsePlanCandidate(value: unknown, index: number): V2PlanCandidate | null {
  const source = asRecord(value);
  if (!source) return null;
  const name = asString(source.name);
  const targetAp = asString(source.target_ap);
  if (!name && !targetAp) return null;
  return {
    id: asString(source.id) || `plan-${index + 1}`,
    name,
    target_ap: targetAp,
    parameters: parsePlanParameters(source.parameters),
    effects: parsePlanEffects(source.effects),
    rationale: asString(source.rationale),
    prerequisites: asStrings(source.prerequisites),
    risks: asStrings(source.risks),
    evidence_ids: asStrings(source.evidence_ids),
    source: asString(source.source),
  };
}

function parseChartThreshold(value: unknown): V2ChartThreshold | null {
  const source = asRecord(value);
  if (!source) return null;
  const threshold: V2ChartThreshold = {
    metric: asString(source.metric),
    value: asNumber(source.value),
    unit: asString(source.unit),
    operator: asString(source.operator),
    label: asString(source.label),
  };
  return Object.values(threshold).some(item => item !== null && item !== "")
    ? threshold
    : null;
}

function parseChartCriterion(value: unknown): V2ChartCriterion | null {
  const source = asRecord(value);
  if (!source) return null;
  const criterion: V2ChartCriterion = {};
  const minRatio = asNumber(source.min_ratio);
  const minMinutes = asNumber(source.min_minutes);
  if (minRatio !== null) criterion.min_ratio = minRatio;
  if (minMinutes !== null) criterion.min_minutes = minMinutes;
  return Object.keys(criterion).length > 0 ? criterion : null;
}

function parseChart(value: unknown): V2Chart | null {
  const source = asRecord(value);
  if (!source) return null;
  const kind = asString(source.kind);
  const objectId = asString(source.object_id);
  const metric = asString(source.metric);
  if (!kind && !objectId && !metric) return null;
  const chart: V2Chart = {
    kind,
    object_type: asString(source.object_type),
    object_id: objectId,
    metric,
    window: parseWindowRange(source.window),
    evidence_ids: asStrings(source.evidence_ids),
  };
  if (source.series !== undefined) chart.series = source.series;
  const forecastWindow = parseWindowRange(source.forecast_window);
  if (forecastWindow) chart.forecast_window = forecastWindow;
  const chartSource = asString(source.source);
  if (chartSource) chart.source = chartSource;
  const unit = asString(source.unit);
  if (unit) chart.unit = unit;
  const threshold = parseChartThreshold(source.threshold);
  if (threshold) chart.threshold = threshold;
  const criterion = parseChartCriterion(source.criterion);
  if (criterion) chart.criterion = criterion;
  if (typeof source.has_interval === "boolean") chart.has_interval = source.has_interval;
  if (Array.isArray(source.related_alert_ids)) {
    chart.related_alert_ids = asStrings(source.related_alert_ids);
  }
  const bandCount = asNumber(source.band_count);
  if (bandCount !== null) chart.band_count = bandCount;
  const seriesId = asString(source.series_id);
  if (seriesId) chart.series_id = seriesId;
  return chart;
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
  const presentation = parsePresentation(source.presentation);
  if (presentation) data.presentation = presentation;
  if (Array.isArray(source.plans)) {
    data.plans = source.plans
      .map(parsePlanCandidate)
      .filter((item): item is V2PlanCandidate => item !== null);
  }
  if (Array.isArray(source.charts)) {
    data.charts = source.charts
      .map(parseChart)
      .filter((item): item is V2Chart => item !== null);
  }
  if (typeof source.plan_absent_reason === "string") {
    data.plan_absent_reason = source.plan_absent_reason;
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
