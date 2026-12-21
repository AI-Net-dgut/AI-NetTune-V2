import { useEffect, useRef, useState } from "react";
import { fetchForecastPlans, simulatePlan } from "../services/backend";
import { record } from "../history/store";
import type { SimulationResult, TreatmentPlan } from "../types/plan";
import { ReplyText } from "../chat/DiagnosisAnswer";
import type { ForecastHandoff } from "./types";
import PlanEffects from "../components/management/PlanEffects";
import {
  EvaluationBasis, PlanConclusion, PlanOriginNote, PlanParameterEditor, PlanParameterTable, PlanSection, PlanSwitcher,
} from "../components/management/PlanDetail";
import { initialParameterValues, usesSuggestedValues } from "../components/management/planWorkspace";

/**
 * 预测风险 → 处置方案（审计第 6 条 / 10-29 审计第 1、2、6 项）。
 *
 * 三条硬约束（对应审计验收标准）：
 *  1. **版本隔离**：结果必须绑定"发起时的方案 + 参数"；期间改参数或换方案，
 *     旧响应直接丢弃（不是"清空界面再被旧响应覆盖"）。
 *  2. **必须归档**：生成方案、每次仿真都写入分析记录，挂在预测研判记录下，
 *     刷新/导出后仍能对上"问题—方案—参数—效果"。
 *  3. **不许含糊**：工参基线标"默认模板（非实测）"，指标用 METRIC_META 的中文与单位，
 *     枚举参数用下拉框，方法/假设/限制原样展示。
 */
const sameValues = (a: Record<string, string>, b: Record<string, string>) =>
  Object.keys({ ...a, ...b }).every(k => String(a[k] ?? "") === String(b[k] ?? ""));

type SimState = {
  pending: boolean;
  // 结果连同"发起时"的输入一起存，用于判断是否仍对应当前方案/参数
  result: SimulationResult | null;
  forPlanId: string;
  inputValues: Record<string, string>;
  error: string;
};

const EMPTY_SIM: SimState = { pending: false, result: null, forPlanId: "", inputValues: {}, error: "" };

export default function ForecastPlans({ handoff, parentId }: { handoff: ForecastHandoff; parentId?: string }) {
  const { result, alertId, targetWindow } = handoff;
  const [state, setState] = useState<{
    pending: boolean;
    payload: Awaited<ReturnType<typeof fetchForecastPlans>> | null;
    error: string;
  }>({ pending: false, payload: null, error: "" });
  const [selectedId, setSelectedId] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [sim, setSim] = useState<SimState>(EMPTY_SIM);
  const [editing, setEditing] = useState(false);
  const [basisOpen, setBasisOpen] = useState(false);
  const basisRef = useRef<HTMLElement>(null);
  // 每次发起评估或修改输入都自增；响应回来时代号不一致即丢弃
  const simSeq = useRef(0);

  // 改动输入即作废在途请求与已有结果（审计第 1 项的核心）
  const invalidate = () => {
    simSeq.current += 1;
    setSim(EMPTY_SIM);
  };

  useEffect(() => () => { simSeq.current += 1; }, []);

  /** 归档：生成方案 / 每次仿真都写记录，挂在预测研判记录下（审计第 2 项）。
   *  必须在 load 之前定义：load 会自动调用它（自动接续后也要归档）。 */
  const archivePlan = (plan: TreatmentPlan, payload: NonNullable<typeof state.payload>,
    extra?: { values: Record<string, string>; sim?: SimulationResult; action: string; error?: string }) => {
    if (!parentId) return;                       // 没有父记录就不写，避免出现孤立条目
    const scope = payload.basisWindow ?? { start: result.history.start, end: result.history.end };
    record({
      kind: "parameters", parentId,
      question: `预测方案 · ${payload.risk?.ap ?? ""} ${payload.risk?.type ?? ""}`.trim(),
      scope: { scenario: result.scenario, start: scope.start, end: scope.end },
      analysisTime: result.baseTime, status: "completed",
      payload: { plan, action: extra?.action ?? "生成预测处置方案", values: extra?.values, forecast: payload.basis ?? payload.risk },
    });
    if (extra?.sim || extra?.error) {
      record({
        kind: "simulation", parentId,
        question: `预测方案效果 · ${plan.name}`,
        scope: { scenario: result.scenario, start: scope.start, end: scope.end },
        analysisTime: result.baseTime, status: extra.error ? "failed" : "completed",
        payload: { plan, values: extra.values, result: extra.sim, error: extra.error, inputAt: new Date().toISOString() },
      });
    }
  };

  const loadSeq = useRef(0);
  // parentId 用 ref 跟踪：它可能在请求**飞行途中**才到达，闭包里读到的仍是旧值
  // （独立审计 P2：这时方案既没归档、也不会补，因为 effect 已经跑过了）。
  const parentIdRef = useRef(parentId);
  const load = async () => {
    // 请求序号（独立审计 P2）：换风险时旧请求后返回会覆盖新方案，
    // 还会按**当前** parentId 把旧方案归档到新风险下。
    const seq = ++loadSeq.current;
    pendingArchive.current = null;               // 换轮次/换风险：丢弃旧的待归档项
    setState({ pending: true, payload: null, error: "" });
    setEditing(false);
    setBasisOpen(false);
    invalidate();
    try {
      const payload = await fetchForecastPlans({
        forecastId: result.id, scenario: result.scenario, baseTime: result.baseTime,
        history: result.history, forecast: result.forecast,
        alertId: alertId ?? undefined, targetWindow: targetWindow ?? undefined,
      });
      if (seq !== loadSeq.current) return;      // 已被更新的请求取代 → 丢弃
      setState({ pending: false, payload, error: "" });
      const first = payload.plans[0];
      if (first) {
        setSelectedId(first.id);
        setValues(initialParameterValues(first));
        // 用 ref 读 parentId：请求飞行途中到达也能归档；
        // 仍为空才暂存，等 effect 补。
        const pid = parentIdRef.current;
        if (pid) archivePlan(first, payload);
        else pendingArchive.current = { plan: first, payload };
      }
    } catch (reason) {
      if (seq !== loadSeq.current) return;
      setState({ pending: false, payload: null, error: reason instanceof Error ? reason.message : "方案生成失败" });
    }
  };

  // parentId 晚到要补归档（独立审计 P3）：自动加载在挂载时发生，
  // 那时研判记录 id 可能还没回来 → 归档被跳过，且此后不会补。
  const archivedFor = useRef("");
  const pendingArchive = useRef<{ plan: TreatmentPlan; payload: NonNullable<typeof state.payload> } | null>(null);
  useEffect(() => {
    parentIdRef.current = parentId;              // 供在途请求读取最新值
    if (!parentId || !pendingArchive.current) return;
    // key 带上轮次与风险：同一挂载内换了 handoff 时，旧的待归档项不能被算作已归档
    const key = `${parentId}|${result.id}|${alertId ?? ""}|${pendingArchive.current.plan.id}`;
    if (archivedFor.current === key) return;
    archivedFor.current = key;
    const { plan, payload } = pendingArchive.current;
    pendingArchive.current = null;
    archivePlan(plan, payload);
    // archivePlan 依赖 parentId/result，均由本次移交固定
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [parentId, result.id, alertId]);

  // 自动接续（10-30 清单第 4 点）：研判完成后直接加载方案，
  // 不再要求用户再点一次"生成处置方案"才知道有没有方案。
  // 守卫必须覆盖**全部**影响请求的输入：同一轮预测（id 由上下文确定性生成）
  // 换一条风险再进研判时，alertId/targetWindow 变了也必须重新加载
  // （独立审计 P2：只认 result.id 会把上一次风险的方案留在页面上）。
  const autoKey = `${result.id}|${alertId ?? ""}|${targetWindow?.start ?? ""}|${targetWindow?.end ?? ""}`;
  const autoLoaded = useRef("");
  useEffect(() => {
    if (autoLoaded.current === autoKey) return;
    autoLoaded.current = autoKey;
    void load();
    // load 只用本次移交的固定上下文（result/alertId/targetWindow），无需进依赖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoKey]);

  const choose = (plan: TreatmentPlan) => {
    setSelectedId(plan.id);
    setValues(initialParameterValues(plan));
    setEditing(false);
    setBasisOpen(false);
    invalidate();
    if (state.payload) archivePlan(plan, state.payload, { values: initialParameterValues(plan), action: "选择预测方案" });
  };

  const selected: TreatmentPlan | undefined = state.payload?.plans.find(plan => plan.id === selectedId) ?? state.payload?.plans[0];
  const runSim = async () => {
    if (!selected || !state.payload?.basisWindow) return;
    const seq = ++simSeq.current;
    // 闭包里的 values/selectedId 就是"点击这一下时的输入"，正是要绑定的版本
    const inputValues = { ...values };
    const planId = selected.id;
    setSim({ pending: true, result: null, forPlanId: planId, inputValues, error: "" });
    try {
      const scope = { scenario: result.scenario, start: state.payload.basisWindow.start, end: state.payload.basisWindow.end };
      const simulated = await simulatePlan(scope, selected, inputValues, selected.objectIds[0] ?? "");
      if (seq !== simSeq.current) return;       // 期间改过参数/换过方案 → 丢弃旧响应
      setSim({ pending: false, result: simulated, forPlanId: planId, inputValues, error: "" });
      if (simulated) archivePlan(selected, state.payload, { values: inputValues, sim: simulated, action: "预测方案仿真" });
    } catch (reason) {
      if (seq !== simSeq.current) return;
      const text = reason instanceof Error ? reason.message : "仿真失败";
      setSim({ pending: false, result: null, forPlanId: planId, inputValues, error: text });
      archivePlan(selected, state.payload, { values: inputValues, action: "预测方案仿真", error: text });
    }
  };

  // 只有"结果对应的方案与参数仍是当前值"才展示（旧结果明确标注作废）
  const resultIsCurrent = Boolean(sim.result) && sim.forPlanId === selectedId && sameValues(sim.inputValues, values);
  // 后端为**建议参数**已经算过一份默认效果：参数没改时直接显示它，
  // 不必等用户点"评估"（清单第 4 点：已有的默认结果不该被藏起来）。
  const suggestedValues = selected ? initialParameterValues(selected) : {};
  const defaultEffect = selected?.simulation && sameValues(suggestedValues, values) ? selected.simulation : null;
  const shown = resultIsCurrent ? sim.result : defaultEffect;
  const displayed = sim.error ? null : shown?.status === "completed" ? shown : null;
  const baseline = state.payload?.basisWindow;
  const usesSuggested = Boolean(selected && usesSuggestedValues(selected, values));
  const resultLabel = displayed ? (usesSuggested ? "建议参数" : "本次参数") : undefined;
  const basisCount = (displayed?.limitations.length ?? 0) + (selected?.tradeoffs.length ?? 0);
  const hasParameters = Boolean(selected?.parameters.length);
  const editable = selected?.parameters.some(parameter => parameter.editable) ?? false;
  const basisScope = baseline ? { scenario: result.scenario, ...baseline } : null;
  const conclusionText = displayed
    ? undefined
    : sim.pending
      ? "正在评估当前参数…"
      : sim.error
        ? "本次评估未成功，暂无结论。"
        : shown?.status === "failed"
          ? "本次评估未成功，暂无结论。"
          : shown?.status === "unsupported"
            ? "该方案暂不支持效果评估。"
            : hasParameters
              ? usesSuggested ? "尚无评估结果，完成参数评估后生成结论。" : "参数已调整，评估后生成结论。"
              : "该方案未提供可评估的配置参数。";
  const effectState = displayed
    ? null
    : sim.pending
      ? { tone: "info", title: "正在评估当前参数…", detail: "结果返回后，这里会显示指标、趋势或覆盖对比。" }
      : sim.error
        ? { tone: "error", title: "本次评估未成功", detail: sim.error }
        : shown?.status === "failed"
          ? { tone: "error", title: "本次评估未成功", detail: shown.summary || "请调整参数后重试。" }
          : shown?.status === "unsupported"
            ? { tone: "info", title: "该方案暂不支持效果评估", detail: shown.summary || "当前仅展示方案说明与适用条件。" }
            : sim.result && !resultIsCurrent
              ? { tone: "info", title: "参数已变更，需重新评估", detail: "请按当前参数重新评估，以刷新效果对比。" }
              : !usesSuggested && hasParameters
                ? { tone: "info", title: "参数已调整，待重新评估", detail: "请按当前参数评估；评估前不展示其他参数的效果。" }
                : { tone: "info", title: "尚无评估结果", detail: hasParameters ? "点击参数区的「评估当前参数」后生成指标对比。" : "该方案未提供可重新评估的配置参数。" };
  const planSubject = selected?.subject ?? displayed?.subject;
  const objectText = planSubject?.type === "user"
    ? `分析对象：用户 ${planSubject.id}${planSubject.primaryAp ? ` · 主服务 AP ${planSubject.primaryAp}` : ""}`
    : selected?.objectIds.length ? `对象：${selected.objectIds.join("、")}` : "";
  const changeParameter = (id: string, value: string) => {
    setValues(previous => ({ ...previous, [id]: value }));
    invalidate();
  };
  const restoreSuggested = () => {
    if (!selected) return;
    setValues(initialParameterValues(selected));
    invalidate();
  };
  const openBasis = () => {
    setBasisOpen(true);
    requestAnimationFrame(() => basisRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  };

  return <section className="ain-forecast-plans" aria-label="预测风险处置方案">
    {!state.payload && !state.pending && !state.error &&
      <button type="button" className="ain-button" onClick={() => void load()}>加载建议方案</button>}
    {state.pending && <p role="status" className="ain-plan-note">正在加载本次风险的建议方案…</p>}
    {state.error && <div role="alert" className="ain-plan-error"><p>{state.error}</p>
      <button type="button" className="ain-button" onClick={() => void load()}>重试加载方案</button></div>}
    {state.payload && <>
      {state.payload.message && <p className="ain-forecast-brief-note" role="status">{state.payload.message}</p>}
      {state.payload.plans.length === 0 && <>
        <div className="ain-plan-state" role="status">
          <strong>本次未生成建议方案</strong>
          <p>{state.payload.disclaimer ? "方案说明见下方。" : "系统没有返回可执行的预防方案。"}</p>
        </div>
        {state.payload.disclaimer && <PlanOriginNote title="方案说明"><ReplyText text={state.payload.disclaimer} /></PlanOriginNote>}
      </>}
      {state.payload.plans.length > 0 && <>
        {selected && <>
          <header className="ain-plan-detail-head">
            <div className="ain-plan-detail-title">
              <h3>{selected.name}<span className="ain-plan-estimate" title="基于历史窗口的仿真估算，不代表未来实测；不会执行网络配置。">历史窗口估算</span></h3>
              {objectText && <p className="ain-plan-object-note">{objectText}</p>}
            </div>
          </header>
          {state.payload.plans.length > 1 && <div className="ain-plan-switch-block">
            <div className="ain-plan-switch-label"><span>切换方案</span><span>{state.payload.plans.length} 个方案</span></div>
            <PlanSwitcher plans={state.payload.plans} selectedId={selected.id} onSelect={choose} />
          </div>}
          <div className="ain-plan-sections">
            <PlanSection id="ain-forecast-conclusion" index="01" title="方案结论" className="is-conclusion">
              <PlanConclusion plan={selected} result={displayed} resultLabel={resultLabel} stateText={conclusionText}
                basisCount={basisCount} onShowBasis={openBasis} />
            </PlanSection>
            <PlanSection id="ain-forecast-parameters" index="02" title="参数变更"
              aside={hasParameters ? <>
                <span>{selected.parameters.length} 项参数</span>
                <span className="ain-plan-result-tag">{usesSuggested ? "建议值" : "已调整"}</span>
              </> : undefined}>
              <p className="ain-plan-action-summary">{selected.description || "后端未提供方案说明"}</p>
              <p className="ain-plan-forecast-note">系统模板参数，非实测配置。</p>
              {hasParameters
                ? (editing
                  ? <PlanParameterEditor plan={selected} values={values} disabled={sim.pending} onChange={changeParameter} />
                  : <PlanParameterTable plan={selected} values={values} />)
                : <p className="ain-plan-note">{selected.tasks.length ? "该方案没有可编辑参数；执行内容见下方人工操作。" : "后端未提供具体配置参数。"}</p>}
              {selected.tasks.length > 0 && <div className="ain-plan-tasks">
                <strong>需要人工处理</strong>
                <p>下列内容无法通过参数编辑完成：</p>
                <ul>{selected.tasks.map((task, index) => <li key={index}>{task}</li>)}</ul>
              </div>}
              <div className="ain-plan-actions">
                {editable && <button type="button" className="ain-button" disabled={sim.pending}
                  aria-expanded={editing} aria-controls={editing ? "ain-plan-parameter-editor" : undefined} onClick={() => setEditing(open => !open)}>
                  {editing ? "收起参数" : "调整参数"}
                </button>}
                {editing && <button type="button" className="ain-button" disabled={sim.pending} onClick={restoreSuggested}>恢复建议值</button>}
                {hasParameters && <button type="button" className="ain-button ain-primary" disabled={sim.pending || !baseline}
                  title={!baseline ? "缺少评估基准窗口" : "基于历史窗口估算，不执行网络配置"} onClick={() => void runSim()}>
                  {sim.pending ? "正在评估…" : displayed ? "重新评估" : "评估当前参数"}
                </button>}
              </div>
              {!baseline && <p className="ain-plan-warning" role="alert">缺少评估基准窗口，暂不能重新评估。</p>}
            </PlanSection>
            <PlanSection id="ain-forecast-effects" index="03" title="效果对比"
              aside={displayed ? <span>{displayed.metrics.length} 项指标</span> : undefined}>
              {displayed
                ? <>
                  {sim.pending && <p className="ain-plan-note" role="status">正在重新评估，以下暂为上次结果。</p>}
                  <PlanEffects key={displayed.id} result={displayed} />
                </>
                : effectState && <div className="ain-plan-state" data-plan-tone={effectState.tone} role={effectState.tone === "error" ? "alert" : "status"}>
                  <strong>{effectState.title}</strong><p>{effectState.detail}</p>
                </div>}
            </PlanSection>
            <PlanSection id="ain-forecast-basis" index="04" title="依据与限制" className="is-basis" sectionRef={basisRef}
              aside={<>
                <span>{basisCount > 0 ? `${basisCount} 项限制/代价` : "方法、假设与条件"}</span>
                <button type="button" className="ain-plan-toggle" aria-expanded={basisOpen} aria-controls="ain-forecast-basis-body"
                  onClick={() => setBasisOpen(open => !open)}>{basisOpen ? "收起" : "展开"}</button>
              </>}>
              <div id="ain-forecast-basis-body" hidden={!basisOpen}>
                <EvaluationBasis result={displayed} plan={selected} scope={displayed?.scope ?? basisScope} />
                {(state.payload.disclaimer || displayed?.summary) && <PlanOriginNote title="方案说明与评估依据原文">
                  {state.payload.disclaimer && <ReplyText text={state.payload.disclaimer} />}
                  {displayed?.summary && <p>{displayed.summary}</p>}
                </PlanOriginNote>}
              </div>
            </PlanSection>
          </div>
        </>}
      </>}
    </>}
  </section>;
}
