import type { UserAssessment } from '../../types/plan';
import { record } from "../../history/store";
import { useCallback, useImperativeHandle, useMemo, useRef, useState } from 'react';
import type { Ref } from 'react';
import type { DashboardData, Diagnosis } from '../../types/backend';
import type { SimulationResult, TreatmentPlan } from '../../types/plan';
import type { DiagnosisPreparation, ManagementHandle } from './preparePlan';
import { fallbackPlan, initialParameterValues, isSimulationCurrent, usesSuggestedValues, validateParameter } from './planWorkspace';
import { sameQueryScope } from '../../chat/diagnosisModel';
import { buildBaseline } from './managementDraft';
import { fetchSimConfig, simulatePlan } from '../../services/backend';
import { capturePlanExport, downloadPlanFile, planExportFilename, renderPlanReport } from './planReport';
import type { ConfigurationSnapshot } from './planReport';
import SimConfigBar from './SimConfigBar';
import PlanEffects from './PlanEffects';
import {
  EvaluationBasis, PlanConclusion, PlanOriginNote, PlanParameterEditor, PlanParameterTable, PlanSection, PlanSwitcher,
} from './PlanDetail';
import './ManagementModule.css';

export default function ManagementModule({ data, diagnosis, chatDiagnosis, focusedApId, disabled = false, plans: providedPlans = [], ref, sourceQuestion = '', pending = false, archiveParentId, subject, userAssessment }: {
  ref?: Ref<ManagementHandle>; data: DashboardData; diagnosis: Diagnosis | null; chatDiagnosis: Diagnosis | null;
  focusedApId: string | null; disabled?: boolean; plans?: TreatmentPlan[];
  sourceQuestion?: string; pending?: boolean; archiveParentId?: string;
  /** 用户级分析主体：方案落在其主服务 AP，界面必须写明这层关系 */
  userAssessment?: UserAssessment;
  subject?: { type: "user"; id: string; servingAps: string[]; primaryAp?: string; samples: number; apConstraint?: string };
}) {
  const panelRef = useRef<HTMLElement>(null);
  const basisRef = useRef<HTMLElement>(null);
  const active = chatDiagnosis || diagnosis;
  const mismatch = Boolean(active && !sameQueryScope(active.scope, data.scope));
  const locked = disabled || mismatch || pending;
  const plans = useMemo(() => {
    if (active?.answerFocus?.planEligible === false) return [];
    const valid = providedPlans.filter(plan => sameQueryScope(plan.scope, data.scope));
    if (valid.length) return valid;
    const fallback = active ? fallbackPlan(active) : null; return fallback ? [fallback] : [];
  }, [providedPlans, data.scope, active]);
  const [selectedId, setSelectedId] = useState(plans[0]?.id ?? '');
  const selected = plans.find(plan => plan.id === selectedId) ?? plans[0] ?? null;
  const [values, setValues] = useState<Record<string, string>>(() => selected ? initialParameterValues(selected) : {});
  const [editorOpen, setEditorOpen] = useState(false);
  const [basisOpen, setBasisOpen] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [effectError, setEffectError] = useState('');
  // "改参数后重算"的结果：按方案 id 存放，避免不同方案的仿真串台
  const [rerun, setRerun] = useState<{ planId: string; result: SimulationResult } | null>(null);
  const [simPending, setSimPending] = useState(false);
  const [exportPending, setExportPending] = useState(false);
  const exportingRef = useRef(false);
  const errors = selected ? selected.parameters.map(param => validateParameter(param, values[param.id] ?? '')) : [];
  const baselineAp = selected?.objectIds.length === 1 ? selected.objectIds[0] : focusedApId;
  const baseline = !mismatch && baselineAp ? buildBaseline(data, baselineAp) : null;
  // 只采用与当前参数、当前窗口都一致的结果；参数改动后旧结果自动退出。
  const rerunEffect = selected && rerun?.planId === selected.id ? rerun.result : null;
  const rerunMatches = Boolean(selected && rerunEffect && isSimulationCurrent({ ...selected, simulation: rerunEffect }, values, data.scope));
  const defaultMatches = Boolean(selected && isSimulationCurrent(selected, values, data.scope));
  const currentEffect = !mismatch && selected
    ? rerunMatches ? rerunEffect : defaultMatches ? selected.simulation : null
    : null;
  const effectivePlan: TreatmentPlan | null = selected ? { ...selected, simulation: currentEffect } : null;
  const shownEffect = effectError ? null : currentEffect;
  const editable = selected?.parameters.some(param => param.editable) ?? false;
  const usesSuggested = Boolean(selected && usesSuggestedValues(selected, values));
  const resultLabel = shownEffect ? (usesSuggested ? "建议参数" : "本次参数") : undefined;
  const basisCount = (shownEffect?.limitations.length ?? 0) + (selected?.tradeoffs.length ?? 0);
  const hasParameters = Boolean(selected?.parameters.length);
  const noPlanReason = pending
    ? "等待本次研判返回处理建议。"
    : active?.answerFocus?.planEligible === false
      ? active.answerFocus.sections.find(section => section.title === '处理与预估')?.text || '本次尚无对应问题的配置与仿真方案，请先核查专项证据。'
      : active?.planAbsentReason
        || (active?.state === 'normal' ? '未发现明显异常，暂不建议调整配置。'
          : active?.state === 'empty' ? '此范围没有可用研判。'
            : '本次研判未生成处理方案。');
  const conclusionText = shownEffect
    ? undefined
    : simPending
      ? "正在评估当前参数…"
      : effectError
        ? "本次评估未成功，暂无结论。"
        : selected?.simulation?.status === 'failed'
          ? "本次评估未成功，暂无结论。"
          : selected?.simulation?.status === 'unsupported'
            ? "该方案暂不支持效果评估。"
            : selected?.simulation?.status === 'completed'
              ? "参数或范围已变化，评估后生成结论。"
              : hasParameters
                ? "尚无评估结果，完成参数评估后生成结论。"
                : "该方案未提供可评估的配置参数。";
  const effectState = shownEffect
    ? null
    : simPending
      ? { tone: "info", title: "正在评估当前参数…", detail: "结果返回后，这里会显示指标、趋势或覆盖对比。" }
      : effectError
        ? { tone: "error", title: "本次评估未成功", detail: effectError }
        : selected?.simulation?.status === 'failed'
          ? { tone: "error", title: "本次评估未成功", detail: selected.simulation.summary || "请调整参数后重试。" }
          : selected?.simulation?.status === 'unsupported'
            ? { tone: "info", title: "该方案暂不支持效果评估", detail: selected.simulation.summary || "当前仅展示方案说明与适用条件。" }
            : selected?.simulation?.status === 'completed'
              ? { tone: "info", title: "参数或范围已变化，需重新评估", detail: "原结果保留在分析记录中，但不作为当前参数的效果展示。" }
              : { tone: "info", title: "尚无评估结果", detail: hasParameters ? "点击参数区的「评估当前参数」后生成指标对比。" : "该方案未提供可重新评估的配置参数。" };
  const objectText = subject
    ? `分析对象：用户 ${subject.id}${subject.primaryAp ? ` · 主服务 AP ${subject.primaryAp}` : ''}`
    : selected?.objectIds.length ? `对象：${selected.objectIds.join('、')}` : '';
  const scopeNote = shownEffect?.subject?.type === 'user'
    ? `指标对象为 ${shownEffect.subject.id}；配置执行 AP 为 ${shownEffect.subject.primaryAp ?? selected?.objectIds[0] ?? '未判定'}。覆盖图与趋势图展示执行 AP 范围，不能视为该用户的移动轨迹或个人趋势。`
    : undefined;
  const chartNote = shownEffect && !shownEffect.coverage?.points.length
    ? `本方案未返回空间覆盖对比数据，仅展示已返回的指标${shownEffect.trend?.points.length ? "与趋势" : ""}。容量类方案通常不生成空间覆盖图。`
    : undefined;
  const legacyChecks = selected?.id === 'legacy-suggestion' && active
    ? [...new Set(active.candidates.flatMap(candidate => candidate.checks))] : [];

  function clearFeedback() {
    setNotice('');
    setError('');
    setEffectError('');
  }
  function archivePlan(kind: 'parameters' | 'simulation', plan: TreatmentPlan, result?: SimulationResult, error?: string,
    captured?: { values: Record<string, string>; scope: DashboardData['scope']; parentId?: string; question: string; inputAt: string }) {
    const scope = captured?.scope ?? data.scope;
    record({kind,parentId:captured ? captured.parentId : archiveParentId,question:`${plan.name} · ${captured?.question || sourceQuestion || '方案配置'}`,
      scope,analysisTime:scope.end,status:error?'failed':'completed',
      payload:{plan,values:captured?.values ?? {...values},result,error,inputAt:captured?.inputAt,completedAt:kind === 'simulation' ? new Date().toISOString() : undefined}});
  }
  function choose(plan: TreatmentPlan) {
    if (locked) return;
    record({kind:'parameters',parentId:archiveParentId,question:`${plan.name} · ${sourceQuestion||'方案配置'}`,scope:data.scope,analysisTime:data.scope.end,status:'completed',payload:{plan,values:initialParameterValues(plan),action:'选择方案'}});
    setSelectedId(plan.id); setValues(initialParameterValues(plan)); setEditorOpen(false); setBasisOpen(false);
    setNotice(''); setError(''); setEffectError(''); setRerun(null);
  }
  async function runSimulation() {
    if (!selected || locked || simPending) return;
    const first = errors.find(Boolean);
    if (first) { setError(first); setEditorOpen(true); return; }   // 参数非法时不要拿脏值去算
    const captured = { values: { ...values }, scope: { ...data.scope }, parentId: archiveParentId, question: sourceQuestion, inputAt: new Date().toISOString() };
    const capturedPlan = selected;
    setSimPending(true); setError(''); setEffectError(''); setNotice('');
    try {
      const result = await simulatePlan(captured.scope, capturedPlan, captured.values, capturedPlan.objectIds[0] ?? baselineAp ?? '');
      if (!result) throw new Error('后端未返回有效的仿真结果');
      setRerun({ planId: selected.id, result });
      archivePlan("simulation",capturedPlan,result,undefined,captured);
      setNotice('已按当前参数完成评估。');
    } catch (e) {
      archivePlan('simulation',capturedPlan,undefined,e instanceof Error?e.message:'仿真失败',captured);
      setEffectError(e instanceof Error ? e.message : '方案仿真失败，请稍后重试');
    } finally {
      setSimPending(false);
    }
  }
  const prepare = useCallback((input: DiagnosisPreparation) => {
    if (locked || !sameQueryScope(input.result.scope, data.scope)) return;
    const next = plans[0]; if (!next) return;
    setSelectedId(next.id); setValues(initialParameterValues(next)); setEditorOpen(false); setBasisOpen(false);
    setNotice('已定位此研判的处理方案。'); setError(''); setEffectError(''); setRerun(null);
    panelRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
    panelRef.current?.querySelector<HTMLElement>('h3')?.focus({ preventScroll: true });
  }, [locked, data.scope, plans]);
  useImperativeHandle(ref, () => ({ prepare }), [prepare]);
  function changeParameter(id: string, value: string) {
    setValues(previous => ({ ...previous, [id]: value }));
    setRerun(null);
    clearFeedback();
  }
  function restoreSuggested() {
    if (!selected || locked || simPending) return;
    setValues(initialParameterValues(selected)); setRerun(null); setError(''); setEffectError(''); setNotice('已恢复方案建议值。');
  }
  function openBasis() {
    setBasisOpen(true);
    requestAnimationFrame(() => basisRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
  }
  async function exportPlan(format: 'html' | 'json' = 'html') {
    if (!effectivePlan || locked || exportingRef.current) return;
    const first = errors.find(Boolean); if (first) { setError(first); setEditorOpen(true); return; }
    exportingRef.current = true;
    setExportPending(true); setError(''); setNotice('正在整理方案报告…');
    try {
      // 在任何异步操作之前冻结，期间切换方案/修改参数也不会串入报告。
      const snapshot = capturePlanExport({ scope: data.scope, question: sourceQuestion, plan: effectivePlan,
        parameterValues: values, diagnosis: active, userSubject: subject, userAssessment, historicalBaseline: baseline, exportedAt: new Date().toISOString() });
      let configuration: ConfigurationSnapshot = { status: null, checkedAt: new Date().toISOString() };
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 3000);
      try {
        configuration = { status: await fetchSimConfig(controller.signal), checkedAt: new Date().toISOString() };
      } catch { /* 只读状态查询失败不阻止导出；报告明确写“未核实”。 */ }
      finally { window.clearTimeout(timeout); }
      const content = format === 'html' ? renderPlanReport(snapshot, configuration)
        : JSON.stringify({ ...snapshot, configuration }, null, 2);
      downloadPlanFile(content, planExportFilename(snapshot, format), format === 'html' ? 'text/html' : 'application/json');
      setNotice(format === 'html' ? '方案报告下载已发起。用浏览器打开可阅读或打印为 PDF。' : 'JSON 数据下载已发起。');
    } catch { setNotice(''); setError('方案导出失败，请检查浏览器下载设置后重试。'); }
    finally { exportingRef.current = false; setExportPending(false); }
  }

  return <section ref={panelRef} className="ain-management-integrated" id="ain-management-panel" aria-labelledby="ain-management-title">
    <header className="ain-plan-detail-head">
      <div className="ain-plan-detail-title">
        <h3 id="ain-management-title" tabIndex={-1}>
          {selected?.name ?? "暂无方案"}
          {selected && <span className="ain-plan-estimate" title="基于历史数据窗口的仿真估算，不代表实网实测；不会执行网络配置。">历史窗口估算</span>}
        </h3>
        {objectText && <p className="ain-plan-object-note">{objectText}</p>}
      </div>
      {selected && <div className="ain-plan-detail-actions">
        <button type="button" className="ain-button" disabled={locked || exportPending} onClick={() => void exportPlan()}>
          {exportPending ? "正在整理…" : "导出方案报告"}
        </button>
        <button type="button" className="ain-button" disabled={locked || exportPending} onClick={() => void exportPlan('json')}>导出 JSON</button>
      </div>}
    </header>
    {pending && <p className="ain-plan-note" role="status">{active ? '辅助图查询中，以下方案来自关联研判，暂不可操作。' : '等待本次研判返回处理建议。'}</p>}
    {mismatch && <p className="ain-plan-warning">研判范围与当前数据不同，请重新分析；此建议暂不可选择。</p>}
    {plans.length > 1 && <div className="ain-plan-switch-block">
      <div className="ain-plan-switch-label"><span>切换方案</span><span>{plans.length} 个方案</span></div>
      <PlanSwitcher plans={plans} selectedId={selected?.id ?? ''} onSelect={choose} disabled={locked} />
    </div>}
    {!selected && <div className="ain-plan-state" role="status">
      <strong>{pending ? "等待处理建议" : "暂无处理方案"}</strong>
      <p>{noPlanReason}</p>
    </div>}
    {selected && <>
      <SimConfigBar
        scenario={data.scope?.scenario ?? ""}
        apIds={(() => {
          const ids = (selected as unknown as { objectIds?: unknown })?.objectIds;
          const list = Array.isArray(ids) ? ids.map(String) : [];
          if (list.length) return list;
          const fromParams = (selected?.parameters ?? []).map(param => String((param as unknown as { objectId?: string }).objectId ?? "")).filter(Boolean);
          return [...new Set(fromParams)];
        })()}
        params={(() => {
          // 支持生效的参数：数值（tilt / tx_power / beam_gain / offload_pct）+ 枚举（capacity）。
          // 枚举必须原样传字符串（"none"/"one_carrier"），统一 Number() 会变成 NaN 被丢弃，
          // 结果就是"载波方案按钮永远不可用"（复查 P1-7）。
          const out: Record<string, number | string> = {};
          for (const param of selected?.parameters ?? []) {
            if (param.id === "capacity") {
              const text = String(values[param.id] ?? param.currentValue ?? "");
              if (text === "none" || text === "one_carrier") out[param.id] = text;
              continue;
            }
            if (!["tilt", "tx_power", "power", "beam_gain", "offload_pct"].includes(param.id)) continue;
            const value = Number(values[param.id]);
            if (Number.isFinite(value)) out[param.id] = value;
          }
          return out;
        })()}
        baseline={(() => {
          const out: Record<string, number | string> = {};
          for (const param of selected?.parameters ?? []) {
            if (param.id === "capacity") {
              const text = String(param.currentValue ?? "none");
              if (text === "none" || text === "one_carrier") out[param.id] = text;
              continue;
            }
            if (!["tilt", "tx_power", "power", "beam_gain", "offload_pct"].includes(param.id)) continue;
            const value = Number(param.currentValue ?? param.suggestedValue);
            if (Number.isFinite(value)) out[param.id] = value;
          }
          return out;
        })()}
        effectiveFrom={String(active?.scope?.end ?? data.scope?.end ?? "")}
        note={`${sourceQuestion || "研判方案"} · ${selected?.name ?? ""}`.trim()}
        planId={selected?.id}
        disabled={locked}
      />
      <div className="ain-plan-sections">
        <PlanSection id="ain-plan-conclusion" index="01" title="方案结论" className="is-conclusion">
          <PlanConclusion plan={selected} result={shownEffect} resultLabel={resultLabel} stateText={conclusionText}
            basisCount={basisCount} onShowBasis={openBasis} />
        </PlanSection>
        <PlanSection id="ain-plan-parameters" index="02" title="参数变更"
          aside={selected.parameters.length > 0 ? <>
            <span>{selected.parameters.length} 项参数</span>
            <span className="ain-plan-result-tag">{usesSuggested ? "建议值" : "已调整"}</span>
          </> : undefined}>
          <p className="ain-plan-action-summary">{selected.description || "后端未提供方案说明"}</p>
          {hasParameters
            ? (editorOpen
              ? <PlanParameterEditor plan={selected} values={values} errors={errors} disabled={locked || simPending} onChange={changeParameter} />
              : <PlanParameterTable plan={selected} values={values} />)
            : <p className="ain-plan-note">{selected.tasks.length ? "该方案没有可编辑参数；执行内容见下方人工操作。" : "后端未提供具体配置参数。"}</p>}
          {selected.tasks.length > 0 && <div className="ain-plan-tasks">
            <strong>需要人工处理</strong>
            <p>下列内容无法通过参数编辑完成：</p>
            <ul>{selected.tasks.map((task, index) => <li key={index}>{task}</li>)}</ul>
          </div>}
          {legacyChecks.length > 0 && <details className="ain-plan-param-notes">
            <summary>需先核查的事项</summary>
            <p>检查天线、现场遮挡等需人工核查；配置调整需后端提供明确参数。</p>
            <ul>{legacyChecks.map(item => <li key={item}>{item}</li>)}</ul>
          </details>}
          <div className="ain-plan-actions">
            {editable && <button type="button" className="ain-button" disabled={locked || simPending}
              aria-expanded={editorOpen} aria-controls={editorOpen ? "ain-plan-parameter-editor" : undefined} onClick={() => setEditorOpen(open => !open)}>
              {editorOpen ? "收起参数" : "调整参数"}
            </button>}
            {editorOpen && <button type="button" className="ain-button" disabled={locked || simPending} onClick={restoreSuggested}>恢复建议值</button>}
            {hasParameters && <button type="button" className="ain-button ain-primary" disabled={locked || simPending} onClick={() => void runSimulation()}>
              {simPending ? "正在评估…" : shownEffect ? "重新评估" : "评估当前参数"}
            </button>}
          </div>
          {error && <p className="ain-plan-error" role="alert">{error}</p>}
          {notice && <p className="ain-plan-note" role="status">{notice}</p>}
        </PlanSection>
        <PlanSection id="ain-plan-effects" index="03" title="效果对比"
          aside={shownEffect ? <span>{shownEffect.metrics.length} 项指标</span> : undefined}>
          {shownEffect
            ? <>
              {simPending && <p className="ain-plan-note" role="status">正在重新评估，以下暂为上次结果。</p>}
              <PlanEffects key={shownEffect.id} result={shownEffect} />
            </>
            : effectState && <div className="ain-plan-state" data-plan-tone={effectState.tone} role={effectState.tone === 'error' ? 'alert' : 'status'}>
              <strong>{effectState.title}</strong><p>{effectState.detail}</p>
            </div>}
        </PlanSection>
        <PlanSection id="ain-plan-basis" index="04" title="依据与限制" className="is-basis" sectionRef={basisRef}
          aside={<>
            <span>{basisCount > 0 ? `${basisCount} 项限制/代价` : "方法、假设与条件"}</span>
            <button type="button" className="ain-plan-toggle" aria-expanded={basisOpen} aria-controls="ain-plan-basis-body"
              onClick={() => setBasisOpen(open => !open)}>{basisOpen ? "收起" : "展开"}</button>
          </>}>
          <div id="ain-plan-basis-body" hidden={!basisOpen}>
            <EvaluationBasis result={shownEffect} plan={selected} scope={shownEffect?.scope} baseline={baseline}
              scopeNote={scopeNote} chartNote={chartNote} />
            {shownEffect?.summary && <PlanOriginNote>{shownEffect.summary}</PlanOriginNote>}
          </div>
        </PlanSection>
      </div>
    </>}
  </section>;
}
