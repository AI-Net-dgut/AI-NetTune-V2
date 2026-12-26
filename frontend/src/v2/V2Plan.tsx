import { useRef, useState } from "react";
import type {
  V2PlanCandidate,
  V2PlanEffect,
  V2PlanParameter,
  V2Recommendation,
} from "./contract";
import type { V2AnalysisView } from "./useV2Analysis";
import { digestAnswer } from "./presentation";
import { uniquePlanCandidates } from "./planCandidates";
import { ReplyText } from "../chat/AnalysisNarrative";
import "../components/management/PlanDetail.css";
import "./V2Result.css";

// 后端候选方案参数保存的是枚举值，页面只展示用户可读标签。
// 对应 plan_model.py 中 capacity 参数的选项文案。
const PARAMETER_ENUM_LABELS: Record<string, string> = {
  none: "不扩容",
  one_carrier: "新增 1 个载波",
};
const parameterValue = (value: string) => PARAMETER_ENUM_LABELS[value] ?? value;

function RecommendationList({ recommendations }: { recommendations: V2Recommendation[] }) {
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-action" aria-labelledby="ain-v2-recommendations-title">
        <h4 id="ain-v2-recommendations-title">处理建议</h4>
        <ul className="ain-v2-recommendations">
          {recommendations.map((recommendation, index) => (
            <li
              key={`${recommendation.plan_id || recommendation.title}-${index}`}
              className="ain-v2-recommendation"
            >
              <h5>{recommendation.title || "处理建议"}</h5>
              {recommendation.detail && <p>{recommendation.detail}</p>}
              {recommendation.targets.length > 0 && (
                <p className="ain-v2-note">对象：{recommendation.targets.join("、")}</p>
              )}
              {recommendation.expected_effect && (
                <p className="ain-v2-note"><strong>预计效果：</strong>{recommendation.expected_effect}</p>
              )}
              {recommendation.risk && (
                <p className="ain-v2-note"><strong>风险：</strong>{recommendation.risk}</p>
              )}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

interface PlanMetricMeta {
  key: string;
  label: string;
  unit: string;
  deltaUnit: string;
  direction: -1 | 0 | 1;
}

const PLAN_METRIC_RULES: Array<{ pattern: RegExp; meta: PlanMetricMeta }> = [
  { pattern: /^RSRP/i, meta: { key: "rsrpDbm", label: "RSRP", unit: "dBm", deltaUnit: "dB", direction: 1 } },
  { pattern: /^SINR/i, meta: { key: "sinrDb", label: "SINR", unit: "dB", deltaUnit: "dB", direction: 1 } },
  { pattern: /^吞吐/, meta: { key: "throughputMbps", label: "吞吐量", unit: "Mbps", deltaUnit: "Mbps", direction: 1 } },
  { pattern: /^(时延|延迟)/, meta: { key: "latencyMs", label: "时延", unit: "ms", deltaUnit: "ms", direction: -1 } },
  { pattern: /^丢包/, meta: { key: "packetLossPct", label: "丢包率", unit: "%", deltaUnit: "个百分点", direction: -1 } },
  { pattern: /^PRB/i, meta: { key: "resourceUtilizationPct", label: "PRB 占用率", unit: "%", deltaUnit: "个百分点", direction: -1 } },
];

function planMetricMeta(label: string, fallbackUnit = ""): PlanMetricMeta {
  const text = label.trim();
  const rule = PLAN_METRIC_RULES.find(item => item.pattern.test(text));
  return rule?.meta ?? {
    key: text || "metric",
    label: text || "指标",
    unit: fallbackUnit,
    deltaUnit: fallbackUnit,
    direction: 0,
  };
}

function planNumber(value: string): number | null {
  const text = String(value ?? "").trim();
  if (!text) return null;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatPlanNumber(value: number | null): string {
  return value === null ? "—" : String(Number(value.toFixed(1)));
}

function signedPlanDelta(value: number | null, unit: string): string {
  if (value === null) return "—";
  return `${value > 0 ? "+" : ""}${formatPlanNumber(value)}${unit ? ` ${unit}` : ""}`;
}

interface PlanEffectView {
  meta: PlanMetricMeta;
  effect: V2PlanEffect;
  before: number | null;
  after: number | null;
  delta: number | null;
}

function planEffectView(effect: V2PlanEffect): PlanEffectView {
  const meta = planMetricMeta(effect.metric, effect.unit);
  const before = planNumber(effect.before);
  const after = planNumber(effect.after);
  const suppliedDelta = planNumber(effect.delta);
  return {
    meta,
    effect,
    before,
    after,
    delta: suppliedDelta ?? (before !== null && after !== null ? after - before : null),
  };
}

function planJudgement(view: PlanEffectView): { tone: "better" | "worse" | "flat" | "unknown"; label: string; delta: number | null } {
  if (view.before === null || view.after === null) {
    return { tone: "unknown", label: "无法比较", delta: null };
  }
  const delta = view.after - view.before;
  const tolerance = Math.max(0.05, Math.abs(view.before) * 0.001);
  if (Math.abs(delta) <= tolerance) return { tone: "flat", label: "基本不变", delta };
  if (view.meta.direction === 0) return { tone: "unknown", label: "不判定", delta };
  const better = view.meta.direction > 0 ? delta > 0 : delta < 0;
  return { tone: better ? "better" : "worse", label: better ? "改善" : "变差", delta };
}

function planConclusionText(views: PlanEffectView[]): string {
  if (views.length === 0) return "本次未返回可对比的指标。";
  let better = 0;
  let worse = 0;
  let flat = 0;
  for (const view of views) {
    const judgement = planJudgement(view);
    if (judgement.tone === "better") better += 1;
    else if (judgement.tone === "worse") worse += 1;
    else if (judgement.tone === "flat") flat += 1;
  }
  const parts: string[] = [];
  if (better) parts.push(`${better} 项改善`);
  if (worse) parts.push(`${worse} 项变差`);
  if (!better && !worse && flat) return "采用后各项指标基本不变。";
  if (flat) parts.push(`${flat} 项基本不变`);
  return better || worse ? `采用后 ${parts.join("、")}。` : "本次未返回可判定的指标变化。";
}

function formatPlanParameter(param: V2PlanParameter, value: string): string {
  const text = String(value ?? "").trim();
  if (!text) return "—";
  return `${parameterValue(text)}${param.unit ? ` ${param.unit}` : ""}`;
}

function planTextSummary(plan: V2PlanCandidate): string {
  const parts = [plan.name];
  for (const parameter of plan.parameters) {
    parts.push(`${parameter.name}：${formatPlanParameter(parameter, parameter.current)} → ${formatPlanParameter(parameter, parameter.suggested)}`);
  }
  for (const effect of plan.effects) {
    const unit = effect.unit ? ` ${effect.unit}` : "";
    parts.push(`${effect.metric}：${effect.before || "—"}${unit} → ${effect.after || "—"}${unit}${effect.delta ? `（变化 ${effect.delta}${unit}）` : ""}`);
  }
  return parts.filter(Boolean).join("；");
}

function planMethodLabel(plan: V2PlanCandidate, forecast: boolean): string {
  if (forecast || plan.source === "forecast") return "预测方案：基于历史基线的同窗仿真估算（不是未来实测）";
  if (plan.source === "simulate_plan_candidates") return "同基线候选方案仿真（经验系数估算）";
  if (plan.source === "fault_diagnosis") return "故障研判候选方案（同窗历史基线仿真）";
  if (plan.source === "analyze_user_impact") return "用户影响分析";
  return "深度分析候选方案";
}

function PlanReport({ plans, forecast, scope, embedded = false }: {
  plans: V2PlanCandidate[];
  forecast: boolean;
  scope?: { start: string; end: string } | null;
  embedded?: boolean;
}) {
  const [selectedId, setSelectedId] = useState(plans[0]?.id ?? "");
  const [basisOpen, setBasisOpen] = useState(false);
  const basisRef = useRef<HTMLElement | null>(null);
  const selected = plans.find(plan => plan.id === selectedId) ?? plans[0];
  if (!selected) return null;

  const views = selected.effects.map(planEffectView);
  const keyMetrics = views.slice(0, 3);
  const basisCount = selected.risks.length;
  const targetAp = selected.target_ap || "—";
  const method = planMethodLabel(selected, forecast);

  function openBasis() {
    setBasisOpen(true);
    requestAnimationFrame(() => basisRef.current?.scrollIntoView({ block: "nearest" }));
  }

  return (
    <>
      {!embedded && (
        <div className="ain-v2-plan-head">
          <h3 id="ain-v2-plan-candidates-title">候选方案</h3>
          <span>{plans.length} 个方案</span>
        </div>
      )}
      {plans.length > 1 ? (
        <div className="ain-plan-switch-block">
          <div className="ain-plan-switch-label"><span>切换方案</span><span>{plans.length} 个方案</span></div>
          <div className="ain-plan-switch" role="group" aria-label="选择候选方案">
            {plans.map(plan => (
              <button
                key={plan.id}
                type="button"
                className="ain-plan-switch-button"
                aria-pressed={plan.id === selected.id}
                onClick={() => setSelectedId(plan.id)}
              >
                <strong>{plan.name || plan.id}</strong>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="ain-v2-plan-single">
          <strong>{selected.name || selected.id}</strong>
          {selected.target_ap && <span className="ain-v2-badge" data-tone="info">{selected.target_ap}</span>}
        </div>
      )}
      <p className="ain-plan-sr-only">{planTextSummary(selected)}</p>

      <div className="ain-plan-sections">
        <section id="ain-v2-plan-conclusion" className="ain-plan-section is-conclusion" aria-labelledby="ain-v2-plan-conclusion-title">
          <header className="ain-plan-section-head">
            <span className="ain-plan-section-index" aria-hidden="true">01</span>
            <h4 id="ain-v2-plan-conclusion-title">方案结论</h4>
          </header>
          <div className="ain-plan-conclusion">
            <div className="ain-plan-verdict">
              <span className="ain-plan-result-tag">建议参数</span>
            </div>
            <p className="ain-plan-verdict-text">{planConclusionText(views)}</p>
            {keyMetrics.length > 0 && (
              <div className="ain-plan-kpis">
                {keyMetrics.map((view, index) => {
                  const judgement = planJudgement(view);
                  return (
                    <div key={`${view.effect.metric}-${index}`} className="ain-plan-kpi">
                      <span className="ain-plan-kpi-label"><small>{targetAp}</small>{view.meta.label}</span>
                      <strong className="ain-plan-kpi-value">
                        <span>{formatPlanNumber(view.before)}</span>
                        <span className="ain-plan-kpi-arrow" aria-label="变为">→</span>
                        <span>{formatPlanNumber(view.after)}</span>
                        <small>{view.meta.unit}</small>
                      </strong>
                      <span className="ain-plan-kpi-foot" data-metric-tone={judgement.tone}>
                        {judgement.tone === "flat" || judgement.tone === "unknown"
                          ? judgement.label
                          : `${judgement.label} ${signedPlanDelta(judgement.delta, view.meta.deltaUnit)}`}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
            {basisCount > 0 && (
              <button type="button" className="ain-plan-link" onClick={openBasis}>
                查看 {basisCount} 项限制与代价
              </button>
            )}
          </div>
        </section>

        <section id="ain-v2-plan-parameters" className="ain-plan-section" aria-labelledby="ain-v2-plan-parameters-title">
          <header className="ain-plan-section-head">
            <span className="ain-plan-section-index" aria-hidden="true">02</span>
            <h4 id="ain-v2-plan-parameters-title">参数变更</h4>
            <div className="ain-plan-section-aside">
              {selected.parameters.length > 0 && <span>{selected.parameters.length} 项参数</span>}
              <span className="ain-plan-result-tag">建议值</span>
            </div>
          </header>
          <p className="ain-plan-action-summary">{selected.rationale || "系统未提供方案说明。"}</p>
          {selected.parameters.length > 0 ? (
            <div className="ain-plan-table-wrap">
              <table className="ain-plan-table ain-plan-parameter-table">
                <caption className="ain-plan-sr-only">配置参数当前值与方案值</caption>
                <thead>
                  <tr><th scope="col">参数</th><th scope="col">当前</th><th scope="col">方案</th><th scope="col">变化</th></tr>
                </thead>
                <tbody>
                  {selected.parameters.map((parameter, index) => {
                    const current = formatPlanParameter(parameter, parameter.current);
                    const suggested = formatPlanParameter(parameter, parameter.suggested);
                    const hasCurrent = Boolean(String(parameter.current ?? "").trim());
                    const hasSuggested = Boolean(String(parameter.suggested ?? "").trim());
                    const changed = hasCurrent && hasSuggested ? current !== suggested : null;
                    return (
                      <tr key={`${parameter.name}-${index}`}>
                        <th scope="row"><span>{parameter.name}</span><small>{targetAp}</small></th>
                        <td>{current}</td>
                        <td className="is-plan-value">{suggested}</td>
                        <td data-changed={changed === null ? undefined : changed}>
                          {hasCurrent && hasSuggested ? (changed ? "调整" : "不变") : hasSuggested ? "设置" : hasCurrent ? "未填写" : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="ain-plan-note">本方案没有可参数化的配置变更。</p>
          )}
          {selected.prerequisites.length > 0 && (
            <div className="ain-plan-tasks">
              <strong>执行前提</strong>
              <ul>{selected.prerequisites.map((item, index) => <li key={index}>{item}</li>)}</ul>
            </div>
          )}
        </section>

        <section id="ain-v2-plan-effects" className="ain-plan-section" aria-labelledby="ain-v2-plan-effects-title">
          <header className="ain-plan-section-head">
            <span className="ain-plan-section-index" aria-hidden="true">03</span>
            <h4 id="ain-v2-plan-effects-title">效果对比</h4>
            {views.length > 0 && <div className="ain-plan-section-aside"><span>{views.length} 项指标</span></div>}
          </header>
          {views.length > 0 ? (
            <div className="ain-plan-table-wrap">
              <table className="ain-plan-table">
                <caption className="ain-plan-sr-only">全部指标对比</caption>
                <thead>
                  <tr><th scope="col">指标</th><th scope="col">原配置</th><th scope="col">方案预计</th><th scope="col">变化</th><th scope="col">判定</th></tr>
                </thead>
                <tbody>
                  {views.map((view, index) => {
                    const judgement = planJudgement(view);
                    return (
                      <tr key={`${view.effect.metric}-${index}`}>
                        <th scope="row"><span>{view.meta.label}</span><small>{targetAp}</small></th>
                        <td>{formatPlanNumber(view.before)}<small>{view.meta.unit}</small></td>
                        <td className="is-plan-value">{formatPlanNumber(view.after)}<small>{view.meta.unit}</small></td>
                        <td>{judgement.delta === null ? "—" : signedPlanDelta(judgement.delta, view.meta.deltaUnit)}</td>
                        <td data-metric-tone={judgement.tone}>{judgement.label}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="ain-plan-note">本次未返回可对比的效果指标。</p>
          )}
        </section>

        <section ref={basisRef} id="ain-v2-plan-basis" className="ain-plan-section is-basis" aria-labelledby="ain-v2-plan-basis-title">
          <header className="ain-plan-section-head">
            <span className="ain-plan-section-index" aria-hidden="true">04</span>
            <h4 id="ain-v2-plan-basis-title">依据与限制</h4>
            <div className="ain-plan-section-aside">
              <span>{basisCount > 0 ? `${basisCount} 项限制/代价` : "方法、假设与条件"}</span>
              <button
                type="button"
                className="ain-plan-toggle"
                aria-expanded={basisOpen}
                aria-controls="ain-v2-plan-basis-body"
                onClick={() => setBasisOpen(open => !open)}
              >
                {basisOpen ? "收起" : "展开"}
              </button>
            </div>
          </header>
          <div id="ain-v2-plan-basis-body" hidden={!basisOpen}>
            <div className="ain-plan-basis-wrap">
              <dl className="ain-plan-basis-list">
                {scope?.start && scope?.end && (
                  <div><dt>评估窗口</dt><dd>{scope.start} — {scope.end}（北京时间）</dd></div>
                )}
                <div><dt>评估方法</dt><dd>{method}</dd></div>
                {selected.risks.length > 0 && (
                  <div><dt>限制</dt><dd><ul>{selected.risks.map((item, index) => <li key={index}>{item}</li>)}</ul></dd></div>
                )}
              </dl>
            </div>
          </div>
        </section>
      </div>

      <p className="ain-v2-note">
        {forecast
          ? "以上为预测候选方案；效果按历史基线仿真估算，不是未来实测。"
          : "以上为深度分析方案。"}
      </p>
    </>
  );
}

export default function V2Plan({
  view,
  variant = "analysis",
  embedded = false,
}: {
  view: V2AnalysisView;
  /** 预测研判的方案来自预测响应，文案需说明预测口径与历史基线仿真。 */
  variant?: "analysis" | "forecast";
  /** 历史记录详情已有外层“方案效果”标题，嵌入时不重复显示内部标题。 */
  embedded?: boolean;
}) {
  const forecast = variant === "forecast";
  if (view.pending) {
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果" aria-busy="true">
        <p className="ain-ai-pending" role="status">正在分析，方案说明将在结果返回后展示。</p>
      </section>
    );
  }

  const data = view.result?.data;
  const success = view.result?.code === 0 && data?.status === "success";
  if (!success || !data) {
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果">
        <h3>{forecast ? "本次预测研判未生成处理方案" : "本次深度分析未生成处理方案"}</h3>
        <p className="ain-v2-note">
          {forecast
            ? "本次预测研判未返回可调参数与仿真方案。"
            : "本次深度分析未返回可调参数与仿真方案。"}
        </p>
      </section>
    );
  }

  const presentation = data.presentation;
  const absentReason = data.plan_absent_reason || presentation?.plan_absent_reason || "";
  const structuredPlans = uniquePlanCandidates(data.plans ?? []);
  const hasStructuredRecommendations = Boolean(
    structuredPlans.length > 0
    || Boolean(absentReason)
    || (presentation && presentation.recommendations !== undefined),
  );
  if (hasStructuredRecommendations) {
    const recommendations = presentation?.recommendations ?? [];
    const showAbsence = structuredPlans.length === 0 && recommendations.length === 0;
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果">
        {structuredPlans.length > 0 && (
          <PlanReport plans={structuredPlans} forecast={forecast} scope={view.window} embedded={embedded} />
        )}
        {structuredPlans.length === 0 && recommendations.length > 0 && (
          <>
            <RecommendationList recommendations={recommendations} />
            <p className="ain-v2-note">
              {forecast
                ? "以上为预测研判建议。"
                : "以上为深度分析的结构化建议。"}
            </p>
          </>
        )}
        {showAbsence && (
          <div className="ain-diagnosis-sections">
            <section className="ain-diagnosis-section is-action">
              <h4>处理建议与效果</h4>
              <p className="ain-v2-note">
                {absentReason || "本次深度分析未生成处理方案。"}
              </p>
            </section>
          </div>
        )}
      </section>
    );
  }

  const digest = digestAnswer(data.answer);
  if (!digest.plan && !digest.limitations) {
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果">
        <h3>{forecast ? "本次预测研判未生成处理方案" : "本次深度分析未生成处理方案"}</h3>
        <p className="ain-v2-note">
          {forecast
            ? "本次预测研判未返回可调参数与仿真方案。"
            : "本次深度分析未返回可调参数与仿真方案。"}
        </p>
      </section>
    );
  }

  return (
    <section className="ain-v2-plan" aria-label="处理建议与效果">
      {digest.plan ? (
        <div className="ain-diagnosis-sections">
          <section className="ain-diagnosis-section is-action">
            <h4>{digest.planTitle || "处理方案"}</h4>
            <ReplyText text={digest.plan} />
            <p className="ain-v2-note">
              {forecast
                ? "以上为预测研判的文字方案。"
                : "以上为深度分析的文字方案。"}
            </p>
          </section>
        </div>
      ) : (
        <p className="ain-v2-note">本次深度分析未生成处理方案，仅返回分析限制。</p>
      )}
      {digest.limitations && (
        <div className="ain-diagnosis-sections">
          <section className="ain-diagnosis-section is-reason">
            <h4>{digest.limitationsTitle || "分析限制"}</h4>
            <ReplyText text={digest.limitations} />
          </section>
        </div>
      )}
    </section>
  );
}
