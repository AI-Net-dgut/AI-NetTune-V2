import { useId } from "react";
import type { ChatResult } from "../types/backend";
import { scopeLabel } from "../services/backend";
import { diagnosisKeyFacts, diagnosisParagraphs, diagnosisVerdict, performanceHintText } from "./diagnosisModel";
import { ReplyText } from "./AnalysisNarrative";
import DiagnosisEvidence from "./DiagnosisEvidence";
import { analysisSections, withoutPlanEffectSections } from "./analysisText";
import type { EvidenceSelection } from "./DiagnosisCharts";
import "./DiagnosisDetail.css";

// 保持分析记录等现有调用的导出路径兼容。
export { ReplyText } from "./AnalysisNarrative";

function sectionKind(title: string) {
  if (/原因|限制|不确定/.test(title)) return "reason";
  if (/处理|方案|建议/.test(title)) return "action";
  return "other";
}

export default function DiagnosisAnswer({ result, onEvidence, showScope = true }: { result: ChatResult; onEvidence?: (selection: Omit<EvidenceSelection, "id">) => void; showScope?: boolean }) {
  const diagnosis = result.diagnosis;
  const verdictId = useId();
  if (!diagnosis) return <ReplyText text={result.reply} />;
  const targetAps = diagnosis.answerFocus?.targetAps.length ? diagnosis.answerFocus.targetAps
    : diagnosis.answerFocus?.observedAps ?? diagnosis.affectedAps;
  const objectId = targetAps.length === 1 ? targetAps[0] : undefined;
  // 模型写的整段回答：只有**通过校验**才展示（ok=true 且文本非空），否则退回规则文案
  const answerText = diagnosis.answerCheck?.ok ? (diagnosis.answerLlm ?? "").trim() : "";
  // 用户要求：研判正文不再展示【预计效果】段（仿真对比在「方案效果」页看），其余段落原样保留。
  const sections = answerText ? withoutPlanEffectSections(analysisSections(answerText)) : diagnosisParagraphs(diagnosis);
  const source = answerText ? "AI 研判 · 数字已核对" : "规则研判";
  const verdict = diagnosisVerdict(diagnosis);
  const facts = diagnosisKeyFacts(diagnosis);
  const dangerCount = facts.filter(fact => fact.tone === "danger").length;
  // 结论卡已经回答“是什么、现在怎样、依据是什么”，正文只保留原因与动作；
  // 被结论卡和指标卡合并掉的结论/依据不再重复展示，原文仍保留在接口与分析记录中。
  const foldedTitles = new Set(["研判结论"]);
  if (facts.length) foldedTitles.add("判断依据");
  const mainSections = sections.filter(section => !foldedTitles.has(section.title));
  return <>
    {showScope && <>
      <p className="ain-ai-result-scope">研判范围：{scopeLabel(diagnosis.scope)}</p>
      {diagnosis.anomalySpans.length > 0 && <details className="ain-ai-details"><summary>异常发生区间（{diagnosis.anomalySpans.length} 段）</summary><ul>
        {diagnosis.anomalySpans.map((span, i) => <li key={i}>{span.apId} · {span.start} — {span.end}（{span.minutes} 分钟）</li>)}
      </ul></details>}
    </>}
    <article className={`ain-verdict is-${verdict.tone}`} aria-labelledby={verdictId}>
      <div className="ain-verdict-top">
        <div className="ain-verdict-kicker-line">
          <span className="ain-verdict-kicker">研判结论</span>
          <span className="ain-verdict-source">{source}</span>
        </div>
        <span className="ain-verdict-state" data-verdict-tone={verdict.tone}>{verdict.stateLabel}</span>
      </div>
      <h3 className="ain-verdict-heading" id={verdictId}>
        {verdict.target && <span className="ain-verdict-target">{verdict.target}</span>}
        {verdict.target && verdict.type && <span className="ain-verdict-separator" aria-hidden="true">·</span>}
        <span className="ain-verdict-type">{verdict.type}</span>
      </h3>
      {verdict.summary && <p className="ain-verdict-summary">{verdict.summary}</p>}
      {facts.length > 0 && <div className="ain-key-facts">
        <div className="ain-key-facts-heading">
          <h4>关键依据</h4>
          <span>{dangerCount ? `${dangerCount} 项指标越阈` : "指标提示"}</span>
        </div>
        <ul className="ain-key-facts-grid" aria-label="关键指标依据">
          {facts.map(fact => <li key={fact.key} className="ain-key-fact" data-fact-tone={fact.tone}>
            <div className="ain-key-fact-label">
              {fact.object && <span className="ain-key-fact-object">{fact.object}</span>}
              <span>{fact.label}</span>
            </div>
            <div className="ain-key-fact-value">{fact.value}{fact.unit && <small>{fact.unit}</small>}</div>
            <div className="ain-key-fact-foot">
              <span>{fact.threshold || "未提供参考阈值"}</span>
              <span className="ain-key-fact-status">{fact.status}</span>
            </div>
          </li>)}
        </ul>
      </div>}
      {onEvidence && <div className="ain-answer-evidence-links ain-verdict-links">
        <span className="ain-verdict-links-label">数据证据</span>
        <button type="button" className="ain-ai-text-button" onClick={() => onEvidence({ view: "trend", objectId })}>查看指标证据</button>
        {/覆盖/.test(diagnosis.anomalyType) && <button type="button" className="ain-ai-text-button" onClick={() => onEvidence({ view: "coverage", objectId, metric: "rsrpDbm" })}>查看覆盖证据</button>}
        <button type="button" className="ain-ai-text-button" onClick={() => onEvidence({ view: "connections", objectId })}>查看连接关系</button>
      </div>}
    </article>
    {mainSections.length > 0 && <div className="ain-diagnosis-sections">
      {mainSections.map((section, index) => <section className={`ain-diagnosis-section is-${sectionKind(section.title)}`} key={`${section.title}-${index}`}>
        <h4>{section.title}</h4>
        <ReplyText text={section.text} />
      </section>)}
    </div>}
    {diagnosis.state === "anomaly" && Boolean(diagnosis.performanceHints?.length) && <details className="ain-ai-details">
      <summary>同时存在的性能提示（未确诊故障）</summary>
      <ul>{diagnosis.performanceHints.map((hint, i) => <li key={`${hint.apId}-${hint.metric}-${i}`}>
        <strong>{performanceHintText(hint)}</strong><p>{hint.cause || "未提供具体原因"}</p><p>建议：{hint.suggestion || "持续观察相关指标"}</p>
        </li>)}</ul>
    </details>}
    <DiagnosisEvidence diagnosis={diagnosis} onEvidence={onEvidence} />
    {/* 用户要求：不再展示「回答生成与校验状态」折叠块；校验结果仍决定上面显示 AI 文本还是规则文案。 */}
  </>;
}
