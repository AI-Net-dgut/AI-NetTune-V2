import type {
  V2Cause,
  V2Coverage,
  V2DataQuality,
  V2Evidence,
  V2Hypothesis,
  V2Response,
} from "./contract";
import {
  activeHypotheses,
  assessmentLabel,
  assessmentTone,
  causeStatusLabel,
  causeStatusTone,
  currentStateLabel,
  dataQualityLabel,
  digestAnswer,
  hypothesisStatusLabel,
  hypothesisStatusTone,
  metricFacts,
  presentationFacts,
  resultStatus,
  selectKeyFacts,
  severityLabel,
  stripEvidenceRefs,
  verdictStatusLabel,
  verdictTone,
  type MetricFact,
} from "./presentation";
import { ReplyText } from "../chat/AnalysisNarrative";
import "./V2Result.css";

function factTone(assessment: string | undefined): "danger" | "warning" | undefined {
  if (assessment === "critical") return "danger";
  if (assessment === "warning") return "warning";
  return undefined;
}

function FactCards({ facts, label, forecast }: {
  facts: MetricFact[];
  label: string;
  forecast: boolean;
}) {
  return (
    <ul className="ain-key-facts-grid" aria-label={label}>
      {facts.map(fact => (
        <li key={fact.key} className="ain-key-fact" data-fact-tone={factTone(fact.assessment)}>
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
            {fact.assessment ? (
              <span className="ain-key-fact-status" data-tone={assessmentTone(fact.assessment)}>
                {assessmentLabel(fact.assessment)}
              </span>
            ) : (
              <span className="ain-key-fact-status">{forecast ? "预测值" : "数值已核对"}</span>
            )}
          </div>
          {fact.threshold && <p className="ain-v2-fact-threshold">{fact.threshold}</p>}
        </li>
      ))}
    </ul>
  );
}

/** 关键数据卡复用 V1 的结论卡样式；首屏只突出少量数据，其余按需展开。 */
function KeyFacts({ primary, rest, total, forecast }: {
  primary: MetricFact[];
  rest: MetricFact[];
  total: number;
  forecast: boolean;
}) {
  if (primary.length === 0) return null;
  return (
    <div className="ain-key-facts">
      <div className="ain-key-facts-heading">
        <h4>关键数据</h4>
        <span>
          {forecast
            ? (rest.length > 0 ? `重点 ${primary.length} 项 · 共 ${total} 项预测数据` : `${primary.length} 项预测数据`)
            : (rest.length > 0 ? `重点 ${primary.length} 项 · 共 ${total} 项已核对` : `${primary.length} 项 · 数值已核对`)}
        </span>
      </div>
      <FactCards facts={primary} label="重点关键数据" forecast={forecast} />
      {rest.length > 0 && (
        <details className="ain-v2-more-facts">
          <summary>其余 {rest.length} 项已核对数据</summary>
          <FactCards facts={rest} label="其余已核对数据" forecast={forecast} />
        </details>
      )}
    </div>
  );
}

function HypothesisList({ hypotheses, forecast }: { hypotheses: V2Hypothesis[]; forecast: boolean }) {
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
        <p className="ain-v2-note">
          {forecast ? "以上为预测口径下的判断，不代表未来实测结果。" : "以上为基于当前窗口证据的判断，不等同于确认根因。"}
        </p>
      </section>
    </div>
  );
}

function CauseList({ causes, limitations, forecast }: {
  causes: V2Cause[];
  limitations: string[];
  forecast: boolean;
}) {
  if (causes.length === 0 && limitations.length === 0) return null;
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-reason" aria-labelledby="ain-v2-causes-title">
        <h4 id="ain-v2-causes-title">{forecast ? "预测口径与限制" : "原因判断与限制"}</h4>
        {causes.length > 0 && (
          <ul className="ain-v2-hypotheses">
            {causes.map((cause, index) => (
              <li key={`${cause.statement}-${index}`} className="ain-v2-hypothesis">
                <div className="ain-v2-hypothesis-head">
                  <p className="ain-v2-hypothesis-statement">
                    {cause.statement || "未提供具体判断"}
                  </p>
                  <span className="ain-v2-badge" data-tone={causeStatusTone(cause.status)}>
                    {causeStatusLabel(cause.status)}
                  </span>
                </div>
                {cause.rationale && <p className="ain-v2-cause-rationale">{cause.rationale}</p>}
                {cause.limitations.length > 0 && (
                  <ul className="ain-v2-cause-limits">
                    {cause.limitations.map((limitation, limitIndex) => (
                      <li key={limitIndex}>{limitation}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        )}
        {limitations.length > 0 && (
          <ul className="ain-v2-limitations">
            {limitations.map((limitation, index) => (
              <li key={index}>{limitation}</li>
            ))}
          </ul>
        )}
        <p className="ain-v2-note">
          {forecast ? "以上为预测口径与限制说明，不代表未来实测结果。" : "以上为基于当前窗口证据的判断，不等同于确认根因。"}
        </p>
      </section>
    </div>
  );
}

function DataQualityNotice({ quality }: { quality?: V2DataQuality }) {
  if (!quality) return null;
  const hasIssue = Boolean(quality.range_notice) || (Boolean(quality.data_status) && quality.data_status !== "ok");
  if (!hasIssue) return null;
  const label = quality.data_status && quality.data_status !== "ok" ? dataQualityLabel(quality.data_status) : "";
  return (
    <p className="ain-v2-note ain-v2-data-quality" role="note">
      {label}
      {quality.range_notice && (
        <>
          {label ? "：" : ""}
          {quality.range_notice}
        </>
      )}
    </p>
  );
}

function CoverageDetails({ coverage }: { coverage?: V2Coverage }) {
  if (!coverage) return null;
  const checked = coverage.checked.map(item => item.label || item.key).filter(Boolean);
  const notChecked = coverage.not_checked.map(item => item.label || item.key).filter(Boolean);
  if (checked.length === 0 && notChecked.length === 0) return null;
  return (
    <details className="ain-ai-details ain-v2-coverage">
      <summary>本次核查范围</summary>
      {checked.length > 0 && (
        <p><strong>已核查</strong>：{checked.join("、")}</p>
      )}
      {notChecked.length > 0 && (
        <p><strong>未核查</strong>：{notChecked.join("、")}</p>
      )}
    </details>
  );
}

function EvidenceSources({ evidence }: { evidence: V2Evidence[] }) {
  const readable = evidence.filter(item => item.cited && (item.title || item.summary));
  if (readable.length === 0) return null;
  return (
    <details className="ain-ai-details ain-v2-evidence">
      <summary>查看证据来源（{readable.length}）</summary>
      <ul className="ain-v2-evidence-list">
        {readable.map(item => (
          <li key={item.id} className="ain-v2-evidence-item">
            <strong>{item.title || item.tool}</strong>
            {item.summary && <p>{item.summary}</p>}
            {item.targets && item.targets.length > 0 && (
              <p className="ain-v2-note">
                对象：{item.targets
                  .map(target => [target.object_id, target.metric].filter(Boolean).join(" "))
                  .filter(Boolean)
                  .join("、")}
              </p>
            )}
          </li>
        ))}
      </ul>
    </details>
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
  forecast,
}: {
  result: V2Response;
  onSwitchToV1?: () => void;
  forecast: boolean;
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
        <strong>{forecast ? "预测研判未完成" : status.label}</strong>
        <p>{message}</p>
      </div>
      {onSwitchToV1 && (
        <div className="ain-v2-failure-actions">
          <span>{forecast ? "本次不会自动切换到标准预测研判。" : "本次不会自动切换分析方式。"}</span>
          <button type="button" className="ain-button" onClick={onSwitchToV1}>切换到标准分析</button>
        </div>
      )}
    </div>
  );
}

export default function V2Result({
  result,
  onSwitchToV1,
  variant = "analysis",
}: {
  result: V2Response;
  onSwitchToV1?: () => void;
  /** 预测研判使用预测口径的标题与来源标注；普通深度分析保持原样。 */
  variant?: "analysis" | "forecast";
}) {
  const data = result.data;
  const forecast = variant === "forecast";
  if (!data) {
    return (
      <section className="ain-v2-result" aria-label={forecast ? "预测研判未完成" : "深度分析未完成"}>
        <FailurePanel result={result} onSwitchToV1={onSwitchToV1} forecast={forecast} />
      </section>
    );
  }

  const success = result.code === 0 && data.status === "success";
  if (!success) {
    return (
      <section className="ain-v2-result" aria-label={forecast ? "预测研判未完成" : "深度分析未完成"}>
        <FailurePanel result={result} onSwitchToV1={onSwitchToV1} forecast={forecast} />
      </section>
    );
  }

  const validation = data.answer_validation;
  const presentation = data.presentation;
  const verdict = presentation?.verdict;
  const digest = digestAnswer(data.answer);
  const answerText = stripEvidenceRefs(data.answer ?? "");
  const structuredFacts = presentationFacts(presentation);
  const legacyFacts = metricFacts(validation);
  const allFacts = structuredFacts.length > 0 ? structuredFacts : legacyFacts;
  const structuredCauses = presentation?.causes ?? [];
  const structuredLimitations = presentation?.limitations ?? [];
  const useStructuredCauses = structuredCauses.length > 0 || structuredLimitations.length > 0;
  const active = activeHypotheses(data.hypotheses ?? []);
  const hasVerdict = Boolean(verdict && (verdict.label || verdict.summary || verdict.status));
  const verdictTitle = verdict?.label
    || (verdict?.status ? verdictStatusLabel(verdict.status) : "深度分析结论");
  const selected = structuredFacts.length > 0
    ? { primary: structuredFacts.slice(0, 6), rest: structuredFacts.slice(6) }
    : selectKeyFacts(legacyFacts, data.hypotheses, digest.conclusion);
  const answer = digest.conclusion || "本次分析未返回可展示的结论。";
  const hasCheckedNumbers = allFacts.length > 0;
  const insufficientData = presentation?.verdict?.status === "insufficient_data"
    || presentation?.data_quality?.data_status === "no_data"
    || presentation?.data_quality?.data_status === "insufficient_data";
  const checkLabel = data.retry_count > 0
    ? "自动修订后核对"
    : hasCheckedNumbers
      ? "数字已核对"
      : validation?.metrics?.status === "not_checked" || insufficientData ? "未核对" : "已核对";
  const forecastCheckLabel = data.retry_count > 0
    ? "自动修订后核对"
    : insufficientData
      ? "未核对"
      : "预测依据已核对";
  const sourceLabel = validation?.ok
    ? `${forecast ? "AI 预测研判" : "AI 深度研判"} · ${forecast ? forecastCheckLabel : checkLabel}`
    : forecast ? "AI 预测研判" : "AI 深度研判";
  const extras = hasVerdict ? [] : [
    ...(hasCheckedNumbers ? [] : digest.basis ? [{ title: "判断依据", text: digest.basis }] : []),
    ...(active.length === 0 && digest.hypotheses ? [{ title: "假设说明", text: digest.hypotheses }] : []),
    ...digest.extras.map(section => ({
      title: section.title || "补充说明",
      text: section.text,
    })),
  ];
  const showAnswerDetails = hasVerdict
    && Boolean(answerText)
    && answerText !== (verdict?.summary ?? "")
    && answerText !== (verdict?.label ?? "");

  return (
    <section className="ain-v2-result" aria-label={forecast ? "预测研判结果" : "深度分析结果"}>
      <article className="ain-verdict">
        <div className="ain-verdict-top">
          <div className="ain-verdict-kicker-line">
            <span className="ain-verdict-kicker">{forecast ? "预测研判结论" : "研判结论"}</span>
            <span className="ain-verdict-source">{sourceLabel}</span>
          </div>
        </div>
        {hasVerdict ? (
          <>
            <div className="ain-v2-verdict-head">
              <h3 className="ain-v2-verdict-label">{verdictTitle}</h3>
              {verdict?.label && verdict.status && (
                <span className="ain-v2-badge" data-tone={verdictTone(verdict.status, verdict.severity)}>
                  {verdictStatusLabel(verdict.status)}
                </span>
              )}
            </div>
            {(verdict?.severity || verdict?.current_state) && (
              <div className="ain-v2-verdict-meta">
                {verdict?.severity && (
                  <span className="ain-v2-badge" data-tone="neutral">
                    严重程度：{severityLabel(verdict.severity)}
                  </span>
                )}
                {verdict?.current_state && (
                  <span className="ain-v2-badge" data-tone="neutral">
                    {currentStateLabel(verdict.current_state)}
                  </span>
                )}
              </div>
            )}
            {verdict?.summary && verdict.summary !== verdict.label && (
              <p className="ain-verdict-summary ain-v2-answer">{verdict.summary}</p>
            )}
            {verdict?.confidence_note && <p className="ain-v2-note">{verdict.confidence_note}</p>}
          </>
        ) : (
          <p className="ain-verdict-summary ain-v2-answer">{answer}</p>
        )}
        <KeyFacts primary={selected.primary} rest={selected.rest} total={allFacts.length} forecast={forecast} />
        <DataQualityNotice quality={presentation?.data_quality} />
      </article>
      {useStructuredCauses ? (
        <CauseList causes={structuredCauses} limitations={structuredLimitations} forecast={forecast} />
      ) : (
        <HypothesisList hypotheses={data.hypotheses ?? []} forecast={forecast} />
      )}
      <CoverageDetails coverage={presentation?.coverage} />
      <EvidenceSources evidence={data.evidence} />
      <ExtraSections sections={extras} />
      {showAnswerDetails && (
        <details className="ain-ai-details ain-v2-extra">
          <summary>查看模型详细说明</summary>
          <ReplyText text={answerText} />
        </details>
      )}
    </section>
  );
}
