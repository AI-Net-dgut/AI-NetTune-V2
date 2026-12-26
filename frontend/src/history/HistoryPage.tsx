import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { listRecords, deleteRecords, downloadRecords, retryRecords, historyProblem, kindLabels, MAX_HISTORY_QUESTIONS } from './store';
import type { HistoryRecord } from './store';
import { object, text, questionEntries, recordContent, searchable, isV2Record, isV2ForecastRecord, v2RecordResponse } from './historyModel';
import type { QuestionEntry, EffectView, EvaluationView, PlanView } from './historyModel';
import HistoryErrorBoundary from './HistoryErrorBoundary';
import DiagnosisAnswer from '../chat/DiagnosisAnswer';
import { ReplyText } from '../chat/AnalysisNarrative';
import type { ChatResult, MetricKey, QueryScope } from '../types/backend';
import { PlanOriginNote, PlanSection } from '../components/management/PlanDetail';
import { deltaUnit, judgeMetric } from '../components/management/planDetailModel';
import { goalLabels } from '../services/userExperience';
import { displayMetric } from '../services/metrics';
import V2Result from '../v2/V2Result';
import V2Plan from '../v2/V2Plan';
import { uniquePlanCandidates } from '../v2/planCandidates';
import V2ForecastCharts from '../v2/V2ForecastCharts';
import './HistoryPage.css';

function savedTime(value: unknown) {
  const raw = text(value), date = new Date(raw);
  return Number.isNaN(date.getTime()) ? '时间未记录' : date.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
}
const evaluationLabels: Record<EvaluationView['state'], string> = {
  completed: '已评估', failed: '评估失败', draft: '未评估', unavailable: '暂无可比指标', pending: '评估未完成', cancelled: '评估已中断',
};
const versionSource = (version: EvaluationView) => version.source === 'suggested' ? '建议参数' : '参数评估';

function defaultEvaluation(plan: PlanView | null | undefined): EvaluationView | null {
  if (!plan?.evaluations.length) return null;
  for (let index = plan.evaluations.length - 1; index >= 0; index -= 1) {
    const version = plan.evaluations[index];
    if (version.state === 'completed' && version.effect && !version.effect.error) return version;
  }
  return plan.evaluations[plan.evaluations.length - 1];
}
function scopeText(scope: QueryScope) {
  return `${scope.scenario} · ${scope.start} — ${scope.end}（北京时间）`;
}
function sameScope(a: QueryScope, b: QueryScope) {
  return a.scenario === b.scenario && a.start === b.start && a.end === b.end;
}
function scopeSummaryText(record: HistoryRecord) {
  const scope = object(record.scope);
  return [text(scope.scenario), text(scope.start) && text(scope.end) ? `${text(scope.start)} — ${text(scope.end)}（北京时间）` : text(scope.start) || '时间未记录']
    .filter(Boolean).join(' · ');
}
function metricText(value: number | null, fallback: string) {
  return value === null ? fallback : displayMetric(value);
}
function versionOption(version: EvaluationView, index: number, latest: boolean) {
  return `版本 ${index + 1} · ${versionSource(version)} · ${evaluationLabels[version.state]}${latest ? ' · 最新' : ''} · ${savedTime(version.time)}`;
}

function MetricTable({ effect }: { effect: EffectView }) {
  if (!effect.metrics.length) return <p className="ain-plan-empty-inline">本次未返回可对比的指标。</p>;
  return <div className="ain-plan-table-wrap">
    <table className="ain-plan-table">
      <caption className="ain-plan-sr-only">保存的效果指标对比</caption>
      <thead><tr><th scope="col">指标</th><th scope="col">原配置</th><th scope="col">方案预计</th><th scope="col">变化</th><th scope="col">判定</th></tr></thead>
      <tbody>
        {effect.metrics.map((metric, index) => {
          const judgement = judgeMetric(metric.key, metric.beforeValue, metric.afterValue);
          return <tr key={`${metric.objectId}-${metric.key}-${index}`}>
            <th scope="row"><span>{metric.metricLabel}</span>{metric.objectId && <small>{metric.objectId}</small>}</th>
            <td>{metricText(metric.beforeValue, metric.before)}{metric.before !== '—' && <small>{metric.unit}</small>}</td>
            <td className="is-plan-value">{metricText(metric.afterValue, metric.after)}{metric.after !== '—' && <small>{metric.unit}</small>}</td>
            <td>{judgement.delta === null ? '—' : `${judgement.delta > 0 ? '+' : ''}${displayMetric(judgement.delta)} ${deltaUnit(metric.key)}`}</td>
            <td data-metric-tone={judgement.tone}>{judgement.label}</td>
          </tr>;
        })}
      </tbody>
    </table>
  </div>;
}

function conclusionState(version: EvaluationView | null, effect: EffectView | null) {
  if (!version) return '该方案没有保存评估版本。';
  if (effect?.error) return '本次评估未成功，暂无结论。';
  if (version.state === 'failed') return '本次评估未成功，暂无结论。';
  if (version.state === 'pending') return '本次评估尚未完成。';
  if (version.state === 'cancelled') return '本次评估已中断。';
  if (version.state === 'draft') return '该版本尚未评估。';
  if (version.state === 'unavailable') return '该版本没有可对比的指标。';
  return effect ? '本次未返回可对比的指标。' : '该版本未保存效果。';
}

function HistoryConclusion({ plan, version, basisCount, onShowBasis }: {
  plan: PlanView; version: EvaluationView | null; basisCount: number; onShowBasis: () => void;
}) {
  const effect = version?.effect && !version.effect.error ? version.effect : null;
  const usable = Boolean(effect && effect.metrics.length > 0);
  if (!effect || !usable) {
    return <div className="ain-plan-conclusion">
      <p className="ain-plan-empty-inline">{conclusionState(version, version?.effect ?? null)}</p>
      {basisCount > 0 && <button type="button" className="ain-plan-link" onClick={onShowBasis}>查看 {basisCount} 项限制与代价</button>}
    </div>;
  }

  const goal = effect.goal;
  const goalTone = goal?.status === 'estimated_met' ? 'success' : goal?.status === 'estimated_unmet' ? 'warning' : 'neutral';
  let better = 0, worse = 0, flat = 0;
  for (const metric of effect.metrics) {
    const judgement = judgeMetric(metric.key, metric.beforeValue, metric.afterValue);
    if (judgement.tone === 'better') better += 1;
    else if (judgement.tone === 'worse') worse += 1;
    else if (judgement.tone === 'flat') flat += 1;
  }
  const parts: string[] = [];
  if (better) parts.push(`${better} 项改善`);
  if (worse) parts.push(`${worse} 项变差`);
  if (!better && !worse && flat) parts.push('各项指标基本不变');
  else if (flat) parts.push(`${flat} 项基本不变`);
  const sentence = better || worse
    ? `采用后 ${parts.join('、')}。`
    : flat ? '采用后各项指标基本不变。' : '本次未返回可判定的指标变化。';

  const goalOrder = new Map<MetricKey, number>(plan.goals.map((key, index) => [key, index]));
  const ordered = effect.metrics.map((metric, index) => ({ metric, index })).sort((a, b) => {
    const aGoal = goalOrder.get(a.metric.key), bGoal = goalOrder.get(b.metric.key);
    if (aGoal !== undefined || bGoal !== undefined) return (aGoal ?? 1000) - (bGoal ?? 1000) || a.index - b.index;
    const aTone = judgeMetric(a.metric.key, a.metric.beforeValue, a.metric.afterValue).tone;
    const bTone = judgeMetric(b.metric.key, b.metric.beforeValue, b.metric.afterValue).tone;
    const aChanged = aTone === 'better' || aTone === 'worse';
    const bChanged = bTone === 'better' || bTone === 'worse';
    return aChanged === bChanged ? a.index - b.index : aChanged ? -1 : 1;
  });
  const keyMetrics = ordered.slice(0, 3).map(item => item.metric);

  return <div className="ain-plan-conclusion">
    <div className="ain-plan-verdict">
      {goal && <span className="ain-plan-goal-badge" data-goal-tone={goalTone}>{goalLabels[goal.status]}</span>}
      {version && <span className="ain-plan-result-tag">{versionSource(version)}</span>}
    </div>
    <p className="ain-plan-verdict-text">{sentence}</p>
    {keyMetrics.length > 0 && <div className="ain-plan-kpis">
      {keyMetrics.map(metric => {
        const judgement = judgeMetric(metric.key, metric.beforeValue, metric.afterValue);
        const isGoalMetric = Boolean(goal && metric.key === 'throughputMbps');
        const foot = isGoalMetric && goal && goal.target !== null
          ? `目标 ${displayMetric(goal.target)} ${metric.unit}${goal.gap && goal.gap > 0 ? ` · 距目标 ${displayMetric(goal.gap)}` : ''}`
          : judgement.tone === 'better' || judgement.tone === 'worse' || judgement.tone === 'flat'
            ? judgement.tone === 'flat' ? judgement.label : `${judgement.label} ${judgement.delta !== null && judgement.delta > 0 ? '+' : ''}${displayMetric(judgement.delta ?? 0)} ${deltaUnit(metric.key)}`
            : judgement.label;
        return <div key={`${metric.objectId}-${metric.key}`} className="ain-plan-kpi">
          <span className="ain-plan-kpi-label"><small>{metric.objectId}</small>{metric.metricLabel}</span>
          <strong className="ain-plan-kpi-value">
            <span>{metricText(metric.beforeValue, metric.before)}</span>
            <span className="ain-plan-kpi-arrow" aria-label="变为">→</span>
            <span>{metricText(metric.afterValue, metric.after)}</span>
            <small>{metric.unit}</small>
          </strong>
          <span className="ain-plan-kpi-foot" data-metric-tone={judgement.tone}>{foot}</span>
        </div>;
      })}
    </div>}
    {basisCount > 0 && <button type="button" className="ain-plan-link" onClick={onShowBasis}>查看 {basisCount} 项限制与代价</button>}
  </div>;
}

function HistoryParameters({ version, plan }: { version: EvaluationView | null; plan: PlanView }) {
  if (!version?.parameters.length) return <p className="ain-plan-note">{version ? '该版本未记录配置参数。' : '该方案没有评估版本，未记录配置参数。'}</p>;
  return <div className="ain-plan-table-wrap">
    <table className="ain-plan-table">
      <caption className="ain-plan-sr-only">{plan.name}的参数快照</caption>
      <thead><tr><th scope="col">参数</th><th scope="col">当前</th><th scope="col">方案</th><th scope="col">变化</th></tr></thead>
      <tbody>
        {version.parameters.map((parameter, index) => {
          const comparable = parameter.current !== '—' && parameter.value !== '—';
          const changed = comparable ? parameter.current !== parameter.value : null;
          return <tr key={`${parameter.label}-${index}`}>
            <th scope="row"><span>{parameter.name}</span>{parameter.objectId && <small>{parameter.objectId}</small>}</th>
            <td>{parameter.current}</td>
            <td className="is-plan-value">{parameter.value}</td>
            <td data-changed={changed === null ? undefined : changed}>{changed === null ? '—' : changed ? '调整' : '不变'}</td>
          </tr>;
        })}
      </tbody>
    </table>
  </div>;
}

function HistoryBasis({ effect, plan, recordScope }: { effect: EffectView | null; plan: PlanView; recordScope: QueryScope | null }) {
  const rows: { label: string; content: ReactNode }[] = [];
  const list = (values: string[]) => <ul>{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</ul>;
  if (effect?.scope && (!recordScope || !sameScope(effect.scope, recordScope))) {
    rows.push({ label: "评估窗口", content: scopeText(effect.scope) });
  }
  if (effect?.subject) {
    const subject = effect.subject;
    const owner = subject.type === 'user' ? `用户 ${subject.id}${subject.primaryAp ? `（执行 AP ${subject.primaryAp}）` : ''}` : subject.id;
    if (subject.note) rows.push({ label: "对象与图表范围", content: `${owner}：${subject.note}` });
  }
  if (effect?.method) rows.push({ label: "评估方法", content: effect.method });
  if (effect?.assumptions.length) rows.push({ label: "假设", content: list(effect.assumptions) });
  if (effect?.limitations.length) rows.push({ label: "限制", content: list(effect.limitations) });
  if (plan.conditions.length) rows.push({ label: "适用条件", content: list(plan.conditions) });
  if (plan.tradeoffs.length) rows.push({ label: "影响与代价", content: list(plan.tradeoffs) });
  return <>
    {rows.length > 0
      ? <dl className="ain-plan-basis-list">{rows.map(row => <div key={row.label}><dt>{row.label}</dt><dd>{row.content}</dd></div>)}</dl>
      : <p className="ain-plan-empty-inline">暂无额外依据与限制。</p>}
    {effect?.summary && <PlanOriginNote>{effect.summary}</PlanOriginNote>}
  </>;
}

function V1RecordDetails({ entry }: { entry: QuestionEntry }) {
  const { record } = entry, content = recordContent(entry), scope = object(record.scope), planBlock = content.plans.length > 0 || Boolean(content.suggestion);
  const recordScope = text(scope.scenario) && text(scope.start) && text(scope.end)
    ? { scenario: text(scope.scenario), start: text(scope.start), end: text(scope.end) } : null;
  const [planId, setPlanId] = useState(() => content.plans[0]?.id ?? '');
  const [versionId, setVersionId] = useState(() => defaultEvaluation(content.plans[0])?.id ?? '');
  const [basisOpen, setBasisOpen] = useState(false);
  const basisRef = useRef<HTMLElement>(null);
  const selectedPlan = content.plans.find(plan => plan.id === planId) ?? content.plans[0] ?? null;
  const selectedVersion = selectedPlan
    ? selectedPlan.evaluations.find(version => version.id === versionId) ?? defaultEvaluation(selectedPlan) : null;
  const effect = selectedVersion?.effect ?? null;
  const basisCount = (effect?.limitations.length ?? 0) + (selectedPlan?.tradeoffs.length ?? 0);
  const diagnosisFallback = content.reply
    ? <ReplyText text={content.reply} />
    : <p className="history-muted">{record.status === 'pending' ? '本条尚未保存分析结果；页面关闭或请求中断时也可能停留在此状态。'
      : content.malformed ? '这条旧记录缺少可读内容，请重新分析。' : '尚未保存分析文字。'}</p>;
  const analysisBlock = content.diagnosis
    ? <HistoryErrorBoundary fallback={diagnosisFallback}>
      <DiagnosisAnswer result={{ reply: content.reply, diagnosis: content.diagnosis } as ChatResult} showScope={false} />
    </HistoryErrorBoundary>
    : diagnosisFallback;
  const statusLabel = record.status === 'pending' ? '分析中' : record.status === 'failed' ? '未完成'
    : record.status === 'cancelled' ? '已中断' : '';
  const scopeSummary = [text(scope.scenario), text(scope.start) && text(scope.end) ? `${text(scope.start)} — ${text(scope.end)}（北京时间）` : text(scope.start) || '时间未记录']
    .filter(Boolean).join(' · ');
  const future = content.future as Record<string, unknown>;
  const selectPlan = (plan: PlanView) => {
    setPlanId(plan.id);
    setVersionId(defaultEvaluation(plan)?.id ?? '');
    setBasisOpen(false);
  };
  const selectVersion = (id: string) => {
    setVersionId(id);
    setBasisOpen(false);
  };
  const openBasis = () => {
    setBasisOpen(true);
    requestAnimationFrame(() => basisRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
  };

  return <>
    <header className="history-question-heading">
      <div className="history-question-tags">
        <span className="history-kind">{kindLabels[record.kind] ?? '分析记录'}</span>
        {statusLabel && <span className="history-status-chip">{statusLabel}</span>}
      </div>
      <h2>{text(record.question) || '未记录问题'}</h2>
      <dl className="history-record-meta">
        <div><dt>提问时间</dt><dd>{savedTime(record.createdAt)}</dd></div>
        <div><dt>分析范围</dt><dd>{scopeSummary || '未记录'}</dd></div>
        {Object.keys(future).length > 0 && <div><dt>预测关注</dt><dd>{text(future.start)} — {text(future.end)}（北京时间）</dd></div>}
      </dl>
    </header>
    <section className="history-block" aria-labelledby="history-analysis-title">
      <header className="history-block-head"><h3 id="history-analysis-title">问题研判</h3></header>
      <div className="history-diagnosis ain-ai-v3">
        {content.error && <p className="history-error" role="alert">{record.status === 'cancelled' ? '本次分析已中断：' : '本次分析未成功：'}{content.error}</p>}
        {analysisBlock}
      </div>
    </section>
    {planBlock && <section className="history-block" aria-labelledby="history-plan-title">
      <header className="history-block-head">
        <h3 id="history-plan-title">方案效果</h3>
        <span>{content.plans.length ? `${content.plans.length} 个方案` : '未生成方案'}</span>
      </header>
      {!content.plans.length
        ? <p className="history-plan-empty">{content.suggestion || '本次未生成处理方案或仿真效果。'}</p>
        : <>
          {selectedPlan && <div className="history-plan-controls">
            {content.plans.length > 1
              ? <div className="ain-plan-switch-block">
                <div className="ain-plan-switch-label"><span>切换方案</span><span>{content.plans.length} 个方案</span></div>
                <div className="ain-plan-switch" role="group" aria-label="选择方案">
                  {content.plans.map(plan => <button key={plan.id} type="button" className="ain-plan-switch-button"
                    aria-pressed={selectedPlan.id === plan.id} onClick={() => selectPlan(plan)}><strong>{plan.name}</strong></button>)}
                </div>
              </div>
              : <div className="history-plan-single"><strong>{selectedPlan.name}</strong><span>系统模板</span></div>}
            {selectedVersion && <div className="history-version-row">
              {selectedPlan.evaluations.length > 1
                ? <label className="history-version-select">评估版本
                  <select value={selectedVersion.id} onChange={event => selectVersion(event.target.value)}>
                    {selectedPlan.evaluations.map((version, index) => <option key={version.id} value={version.id} title={`记录 ID：${version.recordIds.join('；')}`}>
                      {versionOption(version, index, index === selectedPlan.evaluations.length - 1)}
                    </option>)}
                  </select>
                </label>
                : <span className="history-version-note" title={`记录 ID：${selectedVersion.recordIds.join('；')}`}>
                  {versionOption(selectedVersion, 0, true)}
                </span>}
            </div>}
          </div>}
          {selectedPlan && <div className="ain-plan-sections">
            <PlanSection id="history-plan-conclusion" index="01" title="方案结论" className="is-conclusion">
              <HistoryConclusion plan={selectedPlan} version={selectedVersion} basisCount={basisCount} onShowBasis={openBasis} />
            </PlanSection>
            <PlanSection id="history-plan-parameters" index="02" title="参数变更"
              aside={selectedVersion?.parameters.length ? <span>{selectedVersion.parameters.length} 项参数</span> : undefined}>
              <p className="ain-plan-action-summary">{selectedPlan.description || '未记录方案说明。'}</p>
              <p className="ain-plan-forecast-note">系统模板参数，非实测配置。</p>
              <HistoryParameters version={selectedVersion} plan={selectedPlan} />
              {selectedPlan.tasks.length > 0 && <div className="ain-plan-tasks">
                <strong>需要人工处理</strong>
                <p>下列内容无法通过参数编辑完成：</p>
                <ul>{selectedPlan.tasks.map((task, index) => <li key={index}>{task}</li>)}</ul>
              </div>}
            </PlanSection>
            <PlanSection id="history-plan-effects" index="03" title="效果对比"
              aside={effect && !effect.error && effect.metrics.length > 0 ? <span>{effect.metrics.length} 项指标</span> : undefined}>
              {effect?.error
                ? <div className="ain-plan-state" data-plan-tone="error" role="alert"><strong>本次评估未成功</strong><p>{effect.error}</p></div>
                : effect && effect.metrics.length > 0
                  ? <MetricTable effect={effect} />
                  : <div className="ain-plan-state" role="status"><strong>暂无可比效果</strong><p>{conclusionState(selectedVersion, effect)}</p></div>}
            </PlanSection>
            <PlanSection id="history-plan-basis" index="04" title="依据与限制" className="is-basis" sectionRef={basisRef}
              aside={<>
                <span>{basisCount > 0 ? `${basisCount} 项限制/代价` : '方法、假设与条件'}</span>
                <button type="button" className="ain-plan-toggle" aria-expanded={basisOpen} aria-controls="history-plan-basis-body"
                  onClick={() => setBasisOpen(open => !open)}>{basisOpen ? '收起' : '展开'}</button>
              </>}>
              <div id="history-plan-basis-body" hidden={!basisOpen}>
                <HistoryBasis effect={effect} plan={selectedPlan} recordScope={recordScope} />
              </div>
            </PlanSection>
          </div>}
          {content.plans.some(plan => plan.evaluations.some(version => version.effect)) &&
            <p className="history-sim-note">以上为保存时的历史窗口仿真估算，不代表真实网络配置或实测结果。</p>}
        </>}
    </section>}
  </>;
}

function V2RecordDetails({ entry }: { entry: QuestionEntry }) {
  const { record } = entry;
  const payload = object(record.payload);
  const response = v2RecordResponse(record);
  const data = response?.data ?? null;
  const forecast = isV2ForecastRecord(record);
  const forecastMeta = object(payload.forecast);
  const forecastWindow = object(forecastMeta.forecast);
  const targetWindow = object(forecastMeta.targetWindow);
  const scope = object(record.scope);
  const scopeValue = text(scope.scenario) && text(scope.start) && text(scope.end)
    ? { scenario: text(scope.scenario), start: text(scope.start), end: text(scope.end) }
    : null;
  const error = text(payload.error);
  const statusLabel = record.status === 'pending' ? '分析中' : record.status === 'failed' ? '未完成'
    : record.status === 'cancelled' ? '已中断' : '';
  const successful = Boolean(response && response.code === 0 && data?.status === 'success');
  const insufficient = data?.presentation?.verdict?.status === 'insufficient_data';
  const planCount = Array.isArray(data?.plans) ? uniquePlanCandidates(data.plans).length : 0;
  return <>
    <header className="history-question-heading">
      <div className="history-question-tags">
        <span className="history-kind">{kindLabels[record.kind] ?? '分析记录'}</span>
        <span className="history-kind">深度分析</span>
        {statusLabel && <span className="history-status-chip">{statusLabel}</span>}
      </div>
      <h2>{text(record.question) || '未记录问题'}</h2>
      <dl className="history-record-meta">
        <div><dt>提问时间</dt><dd>{savedTime(record.createdAt)}</dd></div>
        <div><dt>分析范围</dt><dd>{scopeSummaryText(record)}</dd></div>
        {forecast && text(forecastMeta.baseTime) && <div><dt>预测基准</dt><dd>{text(forecastMeta.baseTime)}</dd></div>}
        {forecast && text(forecastWindow.start) && text(forecastWindow.end) && (
          <div><dt>预测时段</dt><dd>{text(forecastWindow.start)} — {text(forecastWindow.end)}（北京时间）</dd></div>
        )}
        {forecast && text(targetWindow.start) && text(targetWindow.end) && (
          <div><dt>关注时段</dt><dd>{text(targetWindow.start)} — {text(targetWindow.end)}（北京时间）</dd></div>
        )}
      </dl>
    </header>
    <section className="history-block" aria-labelledby="history-v2-analysis-title">
      <header className="history-block-head"><h3 id="history-v2-analysis-title">问题研判</h3></header>
      <div className="history-diagnosis ain-ai-v3">
        {error && <p className="history-error" role="alert">{record.status === 'cancelled'
          ? `${forecast ? '本次预测研判' : '本次分析'}已中断：`
          : `${forecast ? '本次预测研判' : '本次分析'}未成功：`}{error}</p>}
        {response
          ? <HistoryErrorBoundary fallback={<p className="history-muted">这条{forecast ? '预测研判' : '深度分析'}记录无法显示。</p>}>
            <V2Result result={response} variant={forecast ? 'forecast' : 'analysis'} />
          </HistoryErrorBoundary>
          : !error && <p className="history-muted">{record.status === 'pending' ? '本条尚未保存分析结果；页面关闭或请求中断时也可能停留在此状态。'
            : payload.v2 ? `这条${forecast ? '预测研判' : '深度分析'}记录缺少可读结果，请重新分析。` : '尚未保存分析内容。'}</p>}
      </div>
      {response && data && <V2ForecastCharts charts={data.charts ?? []} />}
      {forecast && response && successful && !insufficient && !(data?.charts?.length) && (
        <p className="ain-v2-note" role="note">本次预测研判未返回预测图表；未用历史实测图替代。</p>
      )}
    </section>
    {successful && data && (
      <section className="history-block" aria-labelledby="history-v2-plan-title">
        <header className="history-block-head">
          <h3 id="history-v2-plan-title">方案效果</h3>
          {planCount > 0 && <span>{planCount} 个方案</span>}
        </header>
        <div className="history-diagnosis ain-ai-v3">
          <V2Plan
            view={{
              pending: false,
              error: '',
              result: response,
              question: text(record.question),
              window: scopeValue,
              requestId: 0,
            }}
            variant={forecast ? 'forecast' : 'analysis'}
            embedded
          />
        </div>
      </section>
    )}
  </>;
}

export function RecordDetails({ entry }: { entry: QuestionEntry }) {
  return isV2Record(entry.record) ? <V2RecordDetails entry={entry} /> : <V1RecordDetails entry={entry} />;
}

const historyExampleTitle = 'AP-02 弱覆盖复盘';

function HistoryExample() {
  return <article className="history-example" aria-labelledby="history-example-title">
    <header className="history-question-heading">
      <div className="history-question-tags"><span className="history-kind">示例案例 · 未计入记录</span></div>
      <h2 id="history-example-title" tabIndex={-1}>{historyExampleTitle}</h2>
      <p>示例提问：分析 AP-02 为什么出现弱覆盖，并比较候选方案的预计效果。</p>
    </header>
    <section className="history-block">
      <header className="history-block-head"><h3>问题研判</h3></header>
      <div className="history-example-card"><strong>研判结论</strong><p>结合 RSRP 趋势、覆盖热力图和受影响终端，核查弱覆盖发生的时段与范围。</p></div>
    </section>
    <section className="history-block">
      <header className="history-block-head"><h3>方案效果</h3></header>
      <div className="history-example-card"><strong>方案结论</strong><p>对比候选方案在同一历史数据窗口下的预计效果。实际研判和评估结果以工作台返回内容为准。</p></div>
    </section>
    <Link className="ain-button" to="/workbench">前往工作台提问 →</Link>
  </article>;
}

function HistoryContent() {
  const [items, setItems] = useState<HistoryRecord[]>([]);
  const [selected, setSelected] = useState(''), [q, setQ] = useState(''), [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [managing, setManaging] = useState(false), [checked, setChecked] = useState<Set<string>>(() => new Set());
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    let alive = true;
    const load = () => void listRecords().then(rows => {
      if (alive) { setItems(rows); setNotice(historyProblem()); setLoading(false); }
    }).catch(reason => { if (alive) { setNotice(`读取本地记录失败：${reason instanceof Error ? reason.message : '未知错误'}`); setLoading(false); } });
    load(); window.addEventListener('aintune-history', load);
    return () => { alive = false; window.removeEventListener('aintune-history', load); };
  }, []);
  const entries = questionEntries(items), shown = entries.filter(e => searchable(e).includes(q.trim().toLowerCase()));
  const showExample = !entries.length && !q.trim();
  const active = shown.find(e => e.record.id === selected) ?? shown[0];
  const picked = entries.filter(e => checked.has(e.record.id));
  const allShownChecked = shown.length > 0 && shown.every(e => checked.has(e.record.id));
  const groupRecords = (groups: QuestionEntry[]) => [...new Map(groups.flatMap(e => [e.record, ...e.members]).map(r => [r.id, r])).values()];
  const toggle = (id: string, value: boolean) => setChecked(prev => { const next = new Set(prev); if (value) next.add(id); else next.delete(id); return next; });
  const toggleShown = (value: boolean) => setChecked(prev => { const next = new Set(prev); for (const entry of shown) { if (value) next.add(entry.record.id); else next.delete(entry.record.id); } return next; });
  const exportGroups = (groups: QuestionEntry[]) => {
    if (!groups.length) return;
    try { downloadRecords(groupRecords(groups)); }
    catch { setNotice('导出失败，请重试。原记录仍保留在当前浏览器。'); }
  };
  const remove = async (groups: QuestionEntry[]) => {
    if (deleting || !groups.length || !window.confirm(`删除所选 ${groups.length} 个问题及其研判、方案和仿真记录？删除后无法恢复。`)) return;
    setDeleting(true);
    try {
      const ids = new Set(groupRecords(groups).map(r => r.id));
      await deleteRecords([...ids]);
      setItems(prev => prev.filter(r => !ids.has(r.id)));
      setChecked(prev => new Set([...prev].filter(id => !ids.has(id))));
      setSelected(prev => ids.has(prev) ? '' : prev);
      setNotice(historyProblem());
    }
    catch { setNotice('删除失败，请重试。'); }
    finally { setDeleting(false); }
  };
  return <main className="history-page">
    <header className="history-heading"><div><h1>分析记录</h1><p>复盘每次研判结论、方案参数与预计效果。</p></div><Link className="ain-button" to="/workbench">返回工作台</Link></header>
    <div className="history-toolbar"><input aria-label="搜索问题或时间" placeholder="搜索问题或时间" value={q} onChange={e => setQ(e.target.value)}/><span>{q.trim() ? `匹配 ${shown.length} 个 · ` : ''}已保存 {entries.length} / {MAX_HISTORY_QUESTIONS} 个问题</span><button type="button" disabled={loading || deleting} onClick={() => { setManaging(prev => !prev); setChecked(new Set()); }}>{managing ? '完成管理' : '批量管理'}</button></div>
    {managing && <div className="history-batch-actions" aria-label="批量管理记录">
      <label><input type="checkbox" aria-label="全选当前搜索结果" checked={allShownChecked} disabled={!shown.length || deleting} onChange={e => toggleShown(e.target.checked)}/>全选当前结果</label>
      <span role="status">已选 {picked.length} 个问题{q.trim() && picked.some(e => !shown.includes(e)) ? '（含搜索结果以外的选择）' : ''}</span>
      <button type="button" disabled={!picked.length || deleting} onClick={() => setChecked(new Set())}>取消选择</button>
      <button type="button" disabled={!picked.length || deleting} onClick={() => exportGroups(picked)}>导出所选</button>
      <button type="button" className="history-delete-button" disabled={!picked.length || deleting} onClick={() => remove(picked)}>{deleting ? '正在删除…' : '删除所选'}</button>
    </div>}
    {notice && <div className="history-error" role="alert">{notice}<button type="button" onClick={() => void retryRecords().then(() => setNotice(historyProblem())).catch(() => setNotice('重试保存失败，请稍后再试。'))}>重试保存</button></div>}
    {loading ? <p role="status">正在读取记录…</p> : <div className="history-layout">
      <aside aria-label="问题记录">{shown.map(({ record: r }) => <div key={r.id} className={`history-record-row${managing ? ' managing' : ''}`}>
        {managing && <input className="history-record-check" type="checkbox" aria-label={`选择记录：${text(r.question) || '未记录问题'}`} checked={checked.has(r.id)} disabled={deleting} onChange={e => toggle(r.id, e.target.checked)}/>}
        <button type="button" className={`history-card${active?.record.id === r.id ? ' selected' : ''}`} aria-pressed={active?.record.id === r.id} onClick={() => setSelected(r.id)}>
        <time>{savedTime(r.createdAt)}</time><strong>{text(r.question) || '未记录问题'}</strong><span>分析至 {text(r.analysisTime) || text(object(r.scope).end) || '时间未记录'}</span>
        </button></div>)}
        {showExample && <button type="button" className="history-card selected"
          onClick={() => document.getElementById('history-example-title')?.focus()}>
          <span>示例案例 · 未计入记录</span>
          <strong>{historyExampleTitle}</strong>
          <span>查看研判与方案效果示例 →</span>
        </button>}
        {!shown.length && <p className="history-muted">{entries.length ? '没有匹配的问题。' : '发送分析问题后，真实记录会自动保存。'}</p>}
      </aside>
      <section className="history-detail" aria-label="分析记录详情">{active ? <><div className="history-actions"><button type="button" disabled={deleting} onClick={() => exportGroups([active])}>导出本次记录</button><button type="button" disabled={deleting} onClick={() => remove([active])}>删除</button></div>
        <HistoryErrorBoundary key={active.record.id}><RecordDetails entry={active}/></HistoryErrorBoundary></> : showExample ? <HistoryExample/> : <p className="history-muted">选择一个问题，查看研判与方案效果。</p>}</section>
    </div>}
    <p className="history-storage-note">仅保存在当前浏览器的当前网站地址下，不会同步给其他电脑或浏览器；共用同一浏览器时可见。最多保存 {MAX_HISTORY_QUESTIONS} 个问题及其研判、方案和仿真效果，满额后请先导出或删除，不自动清理旧记录。清除网站数据后记录会丢失。</p>
  </main>;
}
export default function HistoryPage() { return <HistoryErrorBoundary><HistoryContent/></HistoryErrorBoundary>; }
