import type { ReactNode, Ref } from "react";
import type { MetricKey, QueryScope } from "../../types/backend";
import { METRIC_META } from "../../types/backend";
import type { SimulationResult, TreatmentPlan } from "../../types/plan";
import { displayMetric } from "../../services/metrics";
import { goalLabels } from "../../services/userExperience";
import type { BaselineSnapshot } from "./managementDraft";
import { deltaUnit, formatParameterValue, judgeMetric } from "./planDetailModel";
import "./PlanDetail.css";

function signedDelta(value: number): string {
  return `${value > 0 ? "+" : ""}${displayMetric(value)}`;
}

export function PlanSection({ id, index, title, aside, className, sectionRef, children }: {
  id: string; index: string; title: string; aside?: ReactNode; className?: string;
  sectionRef?: Ref<HTMLElement>; children?: ReactNode;
}) {
  return <section ref={sectionRef} id={id} className={`ain-plan-section${className ? ` ${className}` : ""}`} aria-labelledby={`${id}-title`}>
    <header className="ain-plan-section-head">
      <span className="ain-plan-section-index" aria-hidden="true">{index}</span>
      <h4 id={`${id}-title`}>{title}</h4>
      {aside ? <div className="ain-plan-section-aside">{aside}</div> : null}
    </header>
    {children}
  </section>;
}

export function PlanSwitcher({ plans, selectedId, onSelect, disabled = false }: {
  plans: TreatmentPlan[]; selectedId: string; onSelect: (plan: TreatmentPlan) => void; disabled?: boolean;
}) {
  return <div className="ain-plan-switch" role="group" aria-label="选择方案">
    {plans.map(plan => <button key={plan.id} type="button" className="ain-plan-switch-button"
      aria-pressed={selectedId === plan.id} disabled={disabled} onClick={() => onSelect(plan)}>
      <strong>{plan.name}</strong>
    </button>)}
  </div>;
}

export function PlanParameterTable({ plan, values }: { plan: TreatmentPlan; values: Record<string, string> }) {
  if (!plan.parameters.length) return null;
  return <>
    <div className="ain-plan-table-wrap">
      <table className="ain-plan-table ain-plan-parameter-table">
        <caption className="ain-plan-sr-only">配置参数当前值与方案值</caption>
        <thead><tr><th scope="col">参数</th><th scope="col">当前</th><th scope="col">方案</th><th scope="col">变化</th></tr></thead>
        <tbody>
          {plan.parameters.map(param => {
            const value = values[param.id] ?? "";
            const hasValue = value !== "";
            const changed = param.currentValue !== null && param.currentValue !== undefined && hasValue
              ? String(param.currentValue) !== value : null;
            const changeLabel = param.currentValue === null || param.currentValue === undefined
              ? hasValue ? "设置" : "—"
              : !hasValue ? "未填写" : changed ? "调整" : "不变";
            return <tr key={param.id}>
              <th scope="row"><span>{param.label}</span><small>{param.objectId}</small></th>
              <td>{formatParameterValue(param, param.currentValue)}</td>
              <td className="is-plan-value">{formatParameterValue(param, value)}</td>
              <td data-changed={changed === null ? undefined : changed}>{changeLabel}</td>
            </tr>;
          })}
        </tbody>
      </table>
    </div>
    {plan.parameters.some(param => param.description || param.unavailableReason) && <details className="ain-plan-param-notes">
      <summary>参数说明</summary>
      <dl>
        {plan.parameters.filter(param => param.description || param.unavailableReason).map(param =>
          <div key={param.id}><dt>{param.label}</dt><dd>{param.description || param.unavailableReason}</dd></div>)}
      </dl>
    </details>}
  </>;
}

export function PlanParameterEditor({ plan, values, errors = [], disabled = false, onChange }: {
  plan: TreatmentPlan; values: Record<string, string>; errors?: string[]; disabled?: boolean;
  onChange: (id: string, value: string) => void;
}) {
  return <div className="ain-plan-param-editor" id="ain-plan-parameter-editor">
    {plan.parameters.map((param, index) => <label key={param.id} className="ain-plan-param-field">
      <span><strong>{param.objectId} · {param.label}</strong><small>当前 {formatParameterValue(param, param.currentValue)}</small></span>
      {param.type === "enum"
        ? <select value={values[param.id] ?? ""} disabled={disabled || !param.editable} aria-invalid={Boolean(errors[index])}
          onChange={event => onChange(param.id, event.target.value)}>
          <option value="">请选择</option>
          {param.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        : <input type="number" value={values[param.id] ?? ""} min={param.min ?? undefined} max={param.max ?? undefined}
          step={param.step ?? "any"} disabled={disabled || !param.editable} aria-invalid={Boolean(errors[index])}
          onChange={event => onChange(param.id, event.target.value)} />}
      <small>
        {param.description || "后端未提供参数用途"}
        {!param.editable && ` · ${param.unavailableReason || "此参数只读"}`}
        {param.type === "number" && ` · 范围 ${param.min ?? "不限"}～${param.max ?? "不限"} ${param.unit}`}
      </small>
      {errors[index] && <small className="ain-plan-field-error">{errors[index]}</small>}
    </label>)}
  </div>;
}

function limitLink(basisCount: number, onShowBasis?: () => void) {
  if (!basisCount || !onShowBasis) return null;
  return <button type="button" className="ain-plan-link" onClick={onShowBasis}>查看 {basisCount} 项限制与代价</button>;
}

export function PlanConclusion({ plan, result, resultLabel, stateText, basisCount = 0, onShowBasis }: {
  plan: TreatmentPlan | null; result: SimulationResult | null; resultLabel?: string;
  stateText?: string; basisCount?: number; onShowBasis?: () => void;
}) {
  if (!result || result.status !== "completed") {
    return <div className="ain-plan-conclusion">
      <p className="ain-plan-empty-inline">{stateText || "完成参数评估后生成结论。"}</p>
      {limitLink(basisCount, onShowBasis)}
    </div>;
  }

  const goal = result.goalAssessment;
  const goalTone = goal?.status === "estimated_met" ? "success" : goal?.status === "estimated_unmet" ? "warning" : "neutral";
  let better = 0, worse = 0, flat = 0;
  for (const metric of result.metrics) {
    const judgement = judgeMetric(metric.key, metric.before, metric.after);
    if (judgement.tone === "better") better += 1;
    else if (judgement.tone === "worse") worse += 1;
    else if (judgement.tone === "flat") flat += 1;
  }
  const parts: string[] = [];
  if (better) parts.push(`${better} 项改善`);
  if (worse) parts.push(`${worse} 项变差`);
  if (!better && !worse && flat) parts.push("各项指标基本不变");
  else if (flat) parts.push(`${flat} 项基本不变`);
  const sentence = better || worse
    ? `采用后 ${parts.join("、")}。`
    : flat ? "采用后各项指标基本不变。" : "本次未返回可判定的指标变化。";

  const goalOrder = new Map<MetricKey, number>(plan?.goals.map((key, index) => [key, index]) ?? []);
  const ranked = result.metrics
    .map((metric, index) => ({ metric, index }))
    .sort((a, b) => {
      const rank = (item: { metric: SimulationResult["metrics"][number] }) => {
        if (plan?.goals.includes(item.metric.key)) return goalOrder.get(item.metric.key) ?? 100;
        if (goal && item.metric.key === "throughputMbps") return -1;
        return 1000;
      };
      return rank(a) - rank(b) || a.index - b.index;
    });
  const keyMetrics = ranked.slice(0, 3).map(item => item.metric);

  return <div className="ain-plan-conclusion">
    <div className="ain-plan-verdict">
      {goal && <span className="ain-plan-goal-badge" data-goal-tone={goalTone}>{goalLabels[goal.status]}</span>}
      {resultLabel && <span className="ain-plan-result-tag">{resultLabel}</span>}
    </div>
    <p className="ain-plan-verdict-text">{result.metrics.length ? sentence : "本次未返回可对比的指标。"}</p>
    {keyMetrics.length > 0 && <div className="ain-plan-kpis">
      {keyMetrics.map(metric => {
        const meta = METRIC_META[metric.key];
        const judgement = judgeMetric(metric.key, metric.before, metric.after);
        const isGoalMetric = Boolean(goal && metric.key === "throughputMbps");
        const foot = isGoalMetric && goal && goal.target !== null
          ? `目标 ${displayMetric(goal.target)} ${meta.unit}${goal.gap && goal.gap > 0 ? ` · 距目标 ${displayMetric(goal.gap)}` : ""}`
          : judgement.tone === "better" || judgement.tone === "worse" || judgement.tone === "flat"
            ? judgement.tone === "flat" ? judgement.label : `${judgement.label} ${signedDelta(judgement.delta ?? 0)} ${deltaUnit(metric.key)}`
            : judgement.label;
        return <div key={`${metric.objectId}-${metric.key}`} className="ain-plan-kpi">
          <span className="ain-plan-kpi-label"><small>{metric.objectId}</small>{meta.label}</span>
          <strong className="ain-plan-kpi-value">
            <span>{displayMetric(metric.before ?? undefined)}</span>
            <span className="ain-plan-kpi-arrow" aria-label="变为">→</span>
            <span>{displayMetric(metric.after ?? undefined)}</span>
            <small>{meta.unit}</small>
          </strong>
          <span className="ain-plan-kpi-foot" data-metric-tone={judgement.tone}>{foot}</span>
        </div>;
      })}
    </div>}
    {limitLink(basisCount, onShowBasis)}
  </div>;
}

export function EvaluationBasis({ result, plan, scope, baseline, scopeNote, chartNote, children }: {
  result: SimulationResult | null; plan: TreatmentPlan | null; scope?: QueryScope | null; baseline?: BaselineSnapshot | null;
  scopeNote?: string; chartNote?: string; children?: ReactNode;
}) {
  const rows: { label: string; content: ReactNode }[] = [];
  const subject = result?.subject ?? plan?.subject;
  const list = (values: string[]) => <ul>{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</ul>;

  if (scope) rows.push({ label: "评估窗口", content: `${scope.start} — ${scope.end}（北京时间）` });
  const objectNote = scopeNote || subject?.note;
  if (objectNote) {
    const owner = scopeNote ? "" : subject
      ? subject.type === "user" ? `用户 ${subject.id}${subject.primaryAp ? `（执行 AP ${subject.primaryAp}）` : ""}：` : `${subject.id}：`
      : "";
    rows.push({ label: "对象与图表范围", content: `${owner}${objectNote}` });
  }
  if (result?.method) rows.push({ label: "评估方法", content: result.method });
  if (result?.assumptions.length) rows.push({ label: "假设", content: list(result.assumptions) });
  if (result?.limitations.length) rows.push({ label: "限制", content: list(result.limitations) });
  if (chartNote) rows.push({ label: "图表数据", content: chartNote });
  if (plan?.conditions.length) rows.push({ label: "适用条件", content: list(plan.conditions) });
  if (plan?.tradeoffs.length) rows.push({ label: "影响与代价", content: list(plan.tradeoffs) });
  if (baseline) {
    rows.push({
      label: "观测基线",
      content: <>
        <span>{baseline.apId} · {baseline.sampleCount} 条历史采样</span>
        <div className="ain-plan-baseline">
          {(["rsrpDbm", "sinrDb", "throughputMbps"] as const).map(key =>
            <span key={key}>{METRIC_META[key].label}：{displayMetric(baseline.metrics[key].mean ?? undefined)} {METRIC_META[key].unit}</span>)}
        </div>
      </>,
    });
  }

  if (!rows.length) return <p className="ain-plan-empty-inline">暂无额外依据与限制。</p>;
  return <div className="ain-plan-basis-wrap">
    <dl className="ain-plan-basis-list">
      {rows.map(row => <div key={row.label}><dt>{row.label}</dt><dd>{row.content}</dd></div>)}
    </dl>
    {children}
  </div>;
}

export function PlanOriginNote({ title = "效果说明原文", children }: { title?: string; children: ReactNode }) {
  if (!children) return null;
  return <details className="ain-plan-origin">
    <summary>{title}</summary>
    <div className="ain-plan-origin-body">{children}</div>
  </details>;
}
