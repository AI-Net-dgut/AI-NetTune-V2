import type { V2AnswerValidation, V2Hypothesis, V2Response } from "./contract";

export type Tone = "success" | "warning" | "error" | "info" | "neutral";

export function resultStatus(response: V2Response): { label: string; tone: Tone } {
  const status = response.data?.status;
  if (status === "success") return { label: "分析完成", tone: "success" };
  if (status === "validation_failed") return { label: "核对未通过", tone: "error" };
  if (status === "max_steps_reached") return { label: "分析未完成", tone: "warning" };
  if (!response.data) {
    if (response.httpStatus === 405) return { label: "深度分析未启用", tone: "error" };
    if (response.httpStatus === 503 || response.code === 50301) return { label: "深度分析暂不可用", tone: "warning" };
    if (response.httpStatus === 502 || response.code === 50201) return { label: "分析服务暂不可用", tone: "error" };
    if (response.httpStatus === 400 || response.httpStatus === 422) return { label: "请求参数有误", tone: "error" };
    return { label: "分析未完成", tone: "error" };
  }
  if (response.code === 0) return { label: "分析完成", tone: "success" };
  return { label: "分析未完成", tone: "error" };
}

export function hypothesisStatusLabel(status: string): string {
  if (status === "pending") return "待核查";
  if (status === "supported") return "证据支持";
  if (status === "refuted") return "证据反驳";
  if (status === "inconclusive") return "证据不足";
  return status || "未知";
}

export function hypothesisStatusTone(status: string): Tone {
  if (status === "supported") return "success";
  if (status === "refuted") return "warning";
  if (status === "pending") return "info";
  return "neutral";
}

const METRIC_LABELS: Record<string, string> = {
  RSRP: "RSRP",
  SINR: "SINR",
  "吞吐量": "吞吐量",
  PRB: "PRB 利用率",
};

const STAT_LABELS: Record<string, string> = {
  mean: "均值",
  median: "中位数",
  p50: "P50",
  p90: "P90",
  p95: "P95",
  min: "最小值",
  max: "最大值",
};

const PERIOD_LABELS: Record<string, string> = {
  current_window: "当前窗口",
  baseline_window: "基准窗口",
};

export interface MetricFact {
  key: string;
  object: string;
  metric: string;
  value: string;
  unit: string;
  detail: string;
  citations: string[];
}

/**
 * 把校验器已经核对过的数值转成用户可读的关键数据卡。
 * 这些事实只来自 answer_validation.metrics.checks，不解析回答正文，也不猜测阈值。
 */
export function metricFacts(validation: V2AnswerValidation | null | undefined): MetricFact[] {
  const checks = validation?.metrics?.checks ?? [];
  const facts = new Map<string, MetricFact & { sources: Set<string> }>();
  for (const check of checks) {
    if (!check.ok || !check.metric || !check.value) continue;
    const object = check.ap_ids.join("、");
    const stat = STAT_LABELS[check.stat] ?? (check.stat || "均值");
    const period = PERIOD_LABELS[check.period] ?? (check.period || "当前窗口");
    const detail = [period, stat].filter(Boolean).join(" · ");
    const key = [object, check.metric, check.value, check.unit, detail].join("|");
    const current = facts.get(key);
    if (current) {
      for (const reference of check.references) current.sources.add(reference);
      continue;
    }
    facts.set(key, {
      key,
      object,
      metric: METRIC_LABELS[check.metric] ?? check.metric,
      value: check.value,
      unit: check.unit,
      detail,
      citations: [],
      sources: new Set(check.references),
    });
  }
  return [...facts.values()].map(fact => ({
    key: fact.key,
    object: fact.object,
    metric: fact.metric,
    value: fact.value,
    unit: fact.unit,
    detail: fact.detail,
    citations: [...fact.sources],
  }));
}

/** 只保留当前有效的假设记录；已被替代的旧记录不进用户主界面。 */
export function activeHypotheses(hypotheses: V2Hypothesis[] | undefined): V2Hypothesis[] {
  return (hypotheses ?? []).filter(hypothesis => !hypothesis.superseded_by);
}

/**
 * 回答中的 E 编号是证据校验用的内部引用，不是用户阅读所需的正文。
 * 主界面只展示已核对标记；核对明细留给接口与验收脚本，避免正文出现开发期编号。
 */
export function stripEvidenceRefs(text: string): string {
  return text
    .replace(/(?<![A-Za-z0-9_])[ \t]*(?:[（(][ \t]*)?(?:证据(?:编号)?[ \t]*)?E\d{3,}(?:[ \t]*[）)])?(?![A-Za-z0-9_])/g, "")
    .replace(/[ \t]+([，。；：、！？])/g, "$1")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export type AnswerSectionKind =
  | "conclusion"
  | "basis"
  | "hypotheses"
  | "plan"
  | "limitations"
  | "other";

export interface AnswerSection {
  title: string;
  kind: AnswerSectionKind;
  text: string;
}

export interface AnswerDigest {
  /** 只保留结论，供主结论卡使用。 */
  conclusion: string;
  /** 以下段落只在当前接口没有结构化字段、或需要把细节放到独立页签时使用。 */
  basis: string;
  hypotheses: string;
  plan: string;
  planTitle: string;
  limitations: string;
  limitationsTitle: string;
  extras: AnswerSection[];
}

function sectionKind(title: string): AnswerSectionKind {
  const compact = title.replace(/\s+/g, "");
  if (/结论/.test(compact)) return "conclusion";
  if (/假设/.test(compact)) return "hypotheses";
  if (/依据/.test(compact)) return "basis";
  if (/限制|边界|风险/.test(compact)) return "limitations";
  if (/方案|处理|建议|仿真/.test(compact)) return "plan";
  return "other";
}

function splitAnswerSections(text: string): AnswerSection[] {
  const headings = [...text.matchAll(/(?:^|\n)[ \t]*【([^】\n]{1,30})】[ \t]*/g)]
    .map(match => ({
      title: match[1].trim(),
      headingStart: match.index + (match[0].startsWith("\n") ? 1 : 0),
      textStart: match.index + match[0].length,
    }))
    .filter(heading => heading.title.length > 0);
  if (headings.length === 0) return [];

  const sections: AnswerSection[] = [];
  const prefix = text.slice(0, headings[0].headingStart).trim();
  if (prefix) sections.push({ title: "", kind: "other", text: prefix });
  headings.forEach((heading, index) => {
    const end = headings[index + 1]?.headingStart ?? text.length;
    const body = text.slice(heading.textStart, end).trim();
    if (body) sections.push({ title: heading.title, kind: sectionKind(heading.title), text: body });
  });
  return sections;
}

function firstFallbackDigest(text: string): AnswerDigest {
  const paragraphs = text.split(/\n\s*\n/).map(paragraph => paragraph.trim()).filter(Boolean);
  const [first, ...remaining] = paragraphs;
  if (remaining.length > 0) {
    return {
      conclusion: first ?? text,
      basis: "",
      hypotheses: "",
      plan: "",
      planTitle: "",
      limitations: "",
      limitationsTitle: "",
      extras: [{ title: "补充说明", kind: "other", text: remaining.join("\n\n") }],
    };
  }
  const sentences = text.match(/[^。！？!?]+[。！？!?]?/g)?.map(sentence => sentence.trim()).filter(Boolean) ?? [text];
  return {
    conclusion: sentences.slice(0, 2).join(""),
    basis: "",
    hypotheses: "",
    plan: "",
    planTitle: "",
    limitations: "",
    limitationsTitle: "",
    extras: sentences.length > 2
      ? [{ title: "补充说明", kind: "other", text: sentences.slice(2).join("") }]
      : [],
  };
}

/**
 * 把模型的自由文本回答拆成可分别放置的段落。
 * 主界面只取“结论”；判断依据由关键数据卡承担，假设由结构化的假设记录承担，
 * 方案和限制移到方案页签，避免同一段信息在页面上出现两次。
 * 没有【章节】标记时退化为“首段结论 + 余下补充说明”，不丢弃原文。
 */
export function digestAnswer(answer: string | null | undefined): AnswerDigest {
  const cleaned = stripEvidenceRefs(answer ?? "");
  if (!cleaned) {
    return {
      conclusion: "",
      basis: "",
      hypotheses: "",
      plan: "",
      planTitle: "",
      limitations: "",
      limitationsTitle: "",
      extras: [],
    };
  }

  const sections = splitAnswerSections(cleaned);
  if (sections.length === 0) return firstFallbackDigest(cleaned);

  const join = (kind: AnswerSectionKind) => sections
    .filter(section => section.kind === kind)
    .map(section => section.text)
    .join("\n\n");
  const first = (kind: AnswerSectionKind) => sections.find(section => section.kind === kind);
  const conclusionSection = first("conclusion");
  const conclusionSectionForFallback = conclusionSection ?? sections[0];
  const planSection = first("plan");
  const limitationSection = first("limitations");

  return {
    conclusion: conclusionSection?.text || conclusionSectionForFallback?.text || "",
    basis: join("basis"),
    hypotheses: join("hypotheses"),
    plan: planSection?.text || "",
    planTitle: planSection?.title || "",
    limitations: limitationSection?.text || "",
    limitationsTitle: limitationSection?.title || "",
    extras: sections.filter(section =>
      section.kind === "other" && section !== conclusionSectionForFallback),
  };
}

function mentionedObjectIds(text: string): string[] {
  return (text.match(/\b(?:AP|UE)-\d+\b/gi) ?? []).map(id => id.toUpperCase());
}

export interface SelectedFacts {
  primary: MetricFact[];
  rest: MetricFact[];
  focus: string[];
}

/**
 * 主界面只突出最相关的少量数据。优先展示当前假设所指向的对象（例如 AP-03），
 * 其余指标保留在“其余已核对数据”中，不在首屏铺开所有 AP 的所有指标。
 */
export function selectKeyFacts(
  facts: MetricFact[],
  hypotheses: V2Hypothesis[] | undefined,
  conclusion: string,
  limit = 4,
): SelectedFacts {
  if (facts.length <= limit) return { primary: facts, rest: [], focus: [] };

  const hypothesisIds = activeHypotheses(hypotheses).flatMap(hypothesis => mentionedObjectIds(hypothesis.statement));
  const focus = hypothesisIds.length > 0 ? [...new Set(hypothesisIds)] : [...new Set(mentionedObjectIds(conclusion))];
  const focusSet = new Set(focus);
  const objectIds = (fact: MetricFact) => fact.object
    ? fact.object.split(/[、,，\s]+/).filter(Boolean).map(id => id.toUpperCase())
    : [];
  const focusFacts = focusSet.size > 0
    ? facts.filter(fact => objectIds(fact).some(id => focusSet.has(id)))
    : [];
  const networkFacts = facts.filter(fact => objectIds(fact).length === 0);
  const primary = focusFacts.length > 0
    ? [...focusFacts.slice(0, limit), ...networkFacts.slice(0, Math.max(0, limit - focusFacts.length))]
    : facts.slice(0, limit);
  const selectedKeys = new Set(primary.map(fact => fact.key));
  return {
    primary: facts.filter(fact => selectedKeys.has(fact.key)),
    rest: facts.filter(fact => !selectedKeys.has(fact.key)),
    focus,
  };
}
