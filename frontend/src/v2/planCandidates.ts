import type { V2PlanCandidate } from "./contract";
import type { TreatmentPlan } from "../types/plan";

/** Drop plans that two V2 tools reported under different names for the same target/parameter change. */
export function uniquePlanCandidates(plans: V2PlanCandidate[]): V2PlanCandidate[] {
  const seen = new Set<string>();
  const unique: V2PlanCandidate[] = [];
  for (const plan of plans) {
    const parameters = plan.parameters
      .map(parameter => `${parameter.name}:${parameter.current}->${parameter.suggested}${parameter.unit}`)
      .sort()
      .join("|");
    const effects = plan.effects
      .map(effect => `${effect.metric}:${effect.before}->${effect.after}${effect.unit}`)
      .sort()
      .join("|");
    // Same target AP and same parameter change is the same plan, even if two tools
    // named it differently or reported slightly different floating-point precision.
    const signature = parameters
      ? `${plan.target_ap}::${parameters}`
      : `${plan.target_ap}::${plan.name}::${effects}`;
    if (seen.has(signature)) continue;
    seen.add(signature);
    unique.push(plan);
  }
  return unique;
}

const V2_PARAMETER_IDS: Array<[RegExp, string]> = [
  [/倾角/, "tilt"],
  [/分流|卸载/, "offload_pct"],
  [/波束/, "beam_gain"],
  [/载波|扩容/, "capacity"],
  [/发射功率|功率/, "tx_power"],
];

const V2_PARAMETER_ALIASES: Record<string, string> = {
  tilt: "tilt",
  tx_power: "tx_power",
  power: "tx_power",
  beam_gain: "beam_gain",
  capacity: "capacity",
  offload_pct: "offload_pct",
};

function v2ParameterId(name: string): string | null {
  const text = name.trim();
  const alias = V2_PARAMETER_ALIASES[text.toLowerCase()];
  if (alias) return alias;
  return V2_PARAMETER_IDS.find(([pattern]) => pattern.test(text))?.[1] ?? null;
}

function parameterValue(value: unknown): string {
  const text = typeof value === "number" ? String(value) : String(value ?? "").trim();
  if (!text) return "";
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(text)) return text;
  const number = Number(text);
  return Number.isFinite(number) ? String(number) : text;
}

function candidateParameterSignature(plan: V2PlanCandidate): string | null {
  if (!plan.parameters.length) return null;
  const entries: string[] = [];
  for (const parameter of plan.parameters) {
    const id = v2ParameterId(parameter.name);
    if (!id) return null;
    entries.push(`${id}:${parameterValue(parameter.current)}->${parameterValue(parameter.suggested)}`);
  }
  return entries.sort().join("|");
}

function standardParameterSignature(plan: TreatmentPlan): string | null {
  if (!plan.parameters.length) return null;
  return plan.parameters
    .map(parameter => `${parameter.id}:${parameterValue(parameter.currentValue)}->${parameterValue(parameter.suggestedValue)}`)
    .sort()
    .join("|");
}

/**
 * 为深度分析返回的候选方案找到同一窗口、同一 AP、同一参数变化的标准方案。
 * 找到后直接复用标准方案的交互能力（改参数重算、应用到仿真网络、导出等）；
 * 只有全部候选都能一一对应时才返回，避免混用不同口径的方案。
 */
export function standardPlansForCandidates(
  candidates: V2PlanCandidate[],
  standardPlans: TreatmentPlan[],
): TreatmentPlan[] | null {
  if (candidates.length === 0) return null;
  const used = new Set<string>();
  const matched: TreatmentPlan[] = [];
  for (const candidate of candidates) {
    const signature = candidateParameterSignature(candidate);
    const target = candidate.target_ap.trim();
    if (!signature || !target) return null;
    const plan = standardPlans.find(item => !used.has(item.id)
      && item.name.trim() === candidate.name.trim()
      && item.objectIds.some(id => id.trim() === target)
      && standardParameterSignature(item) === signature);
    if (!plan) return null;
    used.add(plan.id);
    matched.push(plan);
  }
  return matched;
}
