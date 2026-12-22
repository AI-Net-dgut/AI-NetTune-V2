import { useState } from "react";
import type { V2PlanCandidate, V2Recommendation } from "./contract";
import type { V2AnalysisView } from "./useV2Analysis";
import { digestAnswer } from "./presentation";
import { ReplyText } from "../chat/AnalysisNarrative";
import "./V2Result.css";

function SwitchToStandard({ onSwitchToV1 }: { onSwitchToV1?: () => void }) {
  if (!onSwitchToV1) return null;
  return (
    <button type="button" className="ain-button ain-v2-plan-action" onClick={onSwitchToV1}>
      切换到标准分析
    </button>
  );
}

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

function PlanCandidates({ plans, forecast }: { plans: V2PlanCandidate[]; forecast: boolean }) {
  const [selectedId, setSelectedId] = useState(plans[0]?.id ?? "");
  const selected = plans.find(plan => plan.id === selectedId) ?? plans[0];
  if (!selected) return null;
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-action" aria-labelledby="ain-v2-plan-candidates-title">
        <h4 id="ain-v2-plan-candidates-title">候选方案</h4>
        {plans.length > 1 && (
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
        )}
        <ul className="ain-v2-recommendations">
          <li key={selected.id} className="ain-v2-recommendation">
              <h5>
                {selected.name || selected.id}
                {selected.target_ap && (
                  <span className="ain-v2-badge" data-tone="info">{selected.target_ap}</span>
                )}
              </h5>
              {selected.parameters.length > 0 && (
                <ul className="ain-v2-plan-list">
                  {selected.parameters.map((parameter, index) => (
                    <li key={index}>
                      {parameter.name}：{parameter.current || "—"}{parameter.unit ? ` ${parameter.unit}` : ""}
                      {" → "}
                      {parameter.suggested || "—"}{parameter.unit ? ` ${parameter.unit}` : ""}
                    </li>
                  ))}
                </ul>
              )}
              {selected.effects.length > 0 && (
                <ul className="ain-v2-plan-list">
                  {selected.effects.map((effect, index) => (
                    <li key={index}>
                      {effect.metric}：{effect.before || "—"}{effect.unit ? ` ${effect.unit}` : ""}
                      {" → "}
                      {effect.after || "—"}{effect.unit ? ` ${effect.unit}` : ""}
                      {effect.delta ? `（变化 ${effect.delta}${effect.unit ? ` ${effect.unit}` : ""}）` : ""}
                    </li>
                  ))}
                </ul>
              )}
              {selected.rationale && <p>{selected.rationale}</p>}
              {selected.prerequisites.length > 0 && (
                <p className="ain-v2-note"><strong>前提：</strong>{selected.prerequisites.join("；")}</p>
              )}
              {selected.risks.length > 0 && (
                <p className="ain-v2-note"><strong>风险：</strong>{selected.risks.join("；")}</p>
              )}
          </li>
        </ul>
        <p className="ain-v2-note">
          {forecast
            ? "以上为预测候选方案；效果按历史基线仿真估算，不是未来实测。参数调整与仿真交互请在标准分析中查看。"
            : "以上为后端返回的结构化候选方案；参数调整与仿真交互仍请使用标准分析。"}
        </p>
      </section>
    </div>
  );
}

function LimitationList({ limitations, forecast }: { limitations: string[]; forecast: boolean }) {
  if (limitations.length === 0) return null;
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-reason">
        <h4>{forecast ? "预测口径与限制" : "分析限制"}</h4>
        <ul className="ain-v2-limitations">
          {limitations.map((limitation, index) => (
            <li key={index}>{limitation}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export default function V2Plan({
  view,
  onSwitchToV1,
  variant = "analysis",
}: {
  view: V2AnalysisView;
  onSwitchToV1?: () => void;
  /** 预测研判的方案来自预测响应，文案需说明预测口径与历史基线仿真。 */
  variant?: "analysis" | "forecast";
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
            ? "可切换到标准分析查看可调参与仿真交互的预测方案。"
            : "需要候选方案、参数调整和仿真对比时，请切换到标准分析。"}
        </p>
        <SwitchToStandard onSwitchToV1={onSwitchToV1} />
      </section>
    );
  }

  const presentation = data.presentation;
  const absentReason = data.plan_absent_reason || presentation?.plan_absent_reason || "";
  const structuredPlans = data.plans ?? [];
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
        {structuredPlans.length > 0 && <PlanCandidates plans={structuredPlans} forecast={forecast} />}
        {recommendations.length > 0 && (
          <>
            <RecommendationList recommendations={recommendations} />
            <p className="ain-v2-note">
              {forecast
                ? "以上为预测研判建议；需要候选方案参数对比和仿真交互时，请切换到标准分析。"
                : "以上为深度分析的结构化建议；需要候选方案参数对比和仿真交互时，请切换到标准分析。"}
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
        <LimitationList limitations={presentation?.limitations ?? []} forecast={forecast} />
        <SwitchToStandard onSwitchToV1={onSwitchToV1} />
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
            ? "可切换到标准分析查看可调参与仿真交互的预测方案。"
            : "需要候选方案、参数调整和仿真对比时，请切换到标准分析。"}
        </p>
        <SwitchToStandard onSwitchToV1={onSwitchToV1} />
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
                ? "以上为预测研判的文字方案；需要结构化候选方案、参数调整和仿真对比时，请切换到标准分析。"
                : "以上为深度分析的文字方案；需要结构化候选方案、参数调整和仿真对比时，请切换到标准分析。"}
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
      <SwitchToStandard onSwitchToV1={onSwitchToV1} />
    </section>
  );
}
