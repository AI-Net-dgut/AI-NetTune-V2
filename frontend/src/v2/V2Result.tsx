import type { V2Hypothesis, V2Response } from "./contract";
import {
  activeHypotheses,
  digestAnswer,
  hypothesisStatusLabel,
  hypothesisStatusTone,
  metricFacts,
  resultStatus,
  selectKeyFacts,
  type MetricFact,
} from "./presentation";
import { ReplyText } from "../chat/AnalysisNarrative";
import "./V2Result.css";

function FactCards({ facts, label }: { facts: MetricFact[]; label: string }) {
  return (
    <ul className="ain-key-facts-grid" aria-label={label}>
      {facts.map(fact => (
        <li key={fact.key} className="ain-key-fact">
          <div className="ain-key-fact-label">
            {fact.object && <span className="ain-key-fact-object">{fact.object}</span>}
            <span>{fact.metric}</span>
          </div>
          <div className="ain-key-fact-value">
            {fact.value}
            {fact.unit && <small>{fact.unit}</small>}
          </div>
          <div className="ain-key-fact-foot">
            <span>{fact.detail}</span>
            <span className="ain-key-fact-status">数值已核对</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** 关键数据卡复用 V1 的结论卡样式；首屏只突出少量数据，其余按需展开。 */
function KeyFacts({ primary, rest, total }: { primary: MetricFact[]; rest: MetricFact[]; total: number }) {
  if (primary.length === 0) return null;
  return (
    <div className="ain-key-facts">
      <div className="ain-key-facts-heading">
        <h4>关键数据</h4>
        <span>
          {rest.length > 0 ? `重点 ${primary.length} 项 · 共 ${total} 项已核对` : `${primary.length} 项 · 数值已核对`}
        </span>
      </div>
      <FactCards facts={primary} label="重点关键数据" />
      {rest.length > 0 && (
        <details className="ain-v2-more-facts">
          <summary>其余 {rest.length} 项已核对数据</summary>
          <FactCards facts={rest} label="其余已核对数据" />
        </details>
      )}
    </div>
  );
}

function HypothesisList({ hypotheses }: { hypotheses: V2Hypothesis[] }) {
  const active = activeHypotheses(hypotheses);
  if (active.length === 0) return null;
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-reason" aria-labelledby="ain-v2-hypotheses-title">
        <h4 id="ain-v2-hypotheses-title">原因判断与限制</h4>
        <ul className="ain-v2-hypotheses">
          {active.map(hypothesis => (
            <li key={hypothesis.hypothesis_id} className="ain-v2-hypothesis">
              <div className="ain-v2-hypothesis-head">
                <p className="ain-v2-hypothesis-statement">
                  {hypothesis.statement || "未提供具体判断"}
                </p>
                <span className="ain-v2-badge" data-tone={hypothesisStatusTone(hypothesis.status)}>
                  {hypothesisStatusLabel(hypothesis.status)}
                </span>
                {hypothesis.verifiable === false && (
                  <span className="ain-v2-badge" data-tone="warning">需补充外部数据</span>
                )}
              </div>
            </li>
          ))}
        </ul>
        <p className="ain-v2-note">以上为基于当前窗口证据的判断，不等同于确认根因。</p>
      </section>
    </div>
  );
}

function ExtraSections({ sections }: { sections: { title: string; text: string }[] }) {
  if (sections.length === 0) return null;
  return (
    <details className="ain-ai-details ain-v2-extra">
      <summary>查看补充说明</summary>
      {sections.map((section, index) => (
        <section className="ain-v2-extra-section" key={`${section.title}-${index}`}>
          <h5>{section.title || "补充说明"}</h5>
          <ReplyText text={section.text} />
        </section>
      ))}
    </details>
  );
}

function FailurePanel({
  result,
  onSwitchToV1,
}: {
  result: V2Response;
  onSwitchToV1: () => void;
}) {
  const status = resultStatus(result);
  const statusName = result.data?.status;
  const message = statusName === "validation_failed" || result.code === 40901
    ? "本次回答中的数值或引用未通过核对，已隐藏回答。"
    : statusName === "max_steps_reached" || result.code === 40902
      ? "分析步骤达到上限，未生成可用结论。请简化问题后重试。"
      : result.message || "深度分析未完成，请稍后重试。";
  return (
    <div className="ain-v2-failure" role="alert">
      <div>
        <strong>{status.label}</strong>
        <p>{message}</p>
      </div>
      <div className="ain-v2-failure-actions">
        <span>本次不会自动切换分析方式。</span>
        <button type="button" className="ain-button" onClick={onSwitchToV1}>切换到标准分析</button>
      </div>
    </div>
  );
}

export default function V2Result({
  result,
  onSwitchToV1,
}: {
  result: V2Response;
  onSwitchToV1: () => void;
}) {
  const data = result.data;
  if (!data) {
    return (
      <section className="ain-v2-result" aria-label="深度分析未完成">
        <FailurePanel result={result} onSwitchToV1={onSwitchToV1} />
      </section>
    );
  }

  const success = result.code === 0 && data.status === "success";
  if (!success) {
    return (
      <section className="ain-v2-result" aria-label="深度分析未完成">
        <FailurePanel result={result} onSwitchToV1={onSwitchToV1} />
      </section>
    );
  }

  const validation = data.answer_validation;
  const digest = digestAnswer(data.answer);
  const allFacts = metricFacts(validation);
  const active = activeHypotheses(data.hypotheses ?? []);
  const selected = selectKeyFacts(allFacts, data.hypotheses, digest.conclusion);
  const answer = digest.conclusion || "本次分析未返回可展示的结论。";
  const hasCheckedNumbers = allFacts.length > 0;
  const checkLabel = data.retry_count > 0
    ? "自动修订后核对"
    : hasCheckedNumbers ? "数字已核对" : "已核对";
  const sourceLabel = validation?.ok ? `AI 深度研判 · ${checkLabel}` : "AI 深度研判";
  const extras = [
    ...(hasCheckedNumbers ? [] : digest.basis ? [{ title: "判断依据", text: digest.basis }] : []),
    ...(active.length === 0 && digest.hypotheses ? [{ title: "假设说明", text: digest.hypotheses }] : []),
    ...digest.extras.map(section => ({
      title: section.title || "补充说明",
      text: section.text,
    })),
  ];

  return (
    <section className="ain-v2-result" aria-label="深度分析结果">
      <article className="ain-verdict">
        <div className="ain-verdict-top">
          <div className="ain-verdict-kicker-line">
            <span className="ain-verdict-kicker">研判结论</span>
            <span className="ain-verdict-source">{sourceLabel}</span>
          </div>
        </div>
        <p className="ain-verdict-summary ain-v2-answer">{answer}</p>
        <KeyFacts primary={selected.primary} rest={selected.rest} total={allFacts.length} />
      </article>
      <HypothesisList hypotheses={data.hypotheses ?? []} />
      <ExtraSections sections={extras} />
    </section>
  );
}
