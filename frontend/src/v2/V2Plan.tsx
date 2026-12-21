import type { V2Recommendation } from "./contract";
import type { V2AnalysisView } from "./useV2Analysis";
import { digestAnswer } from "./presentation";
import { ReplyText } from "../chat/AnalysisNarrative";
import "./V2Result.css";

function SwitchToStandard({ onSwitchToV1 }: { onSwitchToV1: () => void }) {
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

function LimitationList({ limitations }: { limitations: string[] }) {
  if (limitations.length === 0) return null;
  return (
    <div className="ain-diagnosis-sections">
      <section className="ain-diagnosis-section is-reason">
        <h4>分析限制</h4>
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
}: {
  view: V2AnalysisView;
  onSwitchToV1: () => void;
}) {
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
        <h3>本次深度分析未生成处理方案</h3>
        <p className="ain-v2-note">需要候选方案、参数调整和仿真对比时，请切换到标准分析。</p>
        <SwitchToStandard onSwitchToV1={onSwitchToV1} />
      </section>
    );
  }

  const presentation = data.presentation;
  const hasStructuredRecommendations = Boolean(
    presentation
    && (presentation.recommendations !== undefined || presentation.plan_absent_reason !== undefined),
  );
  if (hasStructuredRecommendations && presentation) {
    const recommendations = presentation.recommendations ?? [];
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果">
        {recommendations.length > 0 ? (
          <>
            <RecommendationList recommendations={recommendations} />
            <p className="ain-v2-note">
              以上为深度分析的结构化建议；需要候选方案参数对比和仿真交互时，请切换到标准分析。
            </p>
          </>
        ) : (
          <div className="ain-diagnosis-sections">
            <section className="ain-diagnosis-section is-action">
              <h4>处理建议与效果</h4>
              <p className="ain-v2-note">
                {presentation.plan_absent_reason || "本次深度分析未生成处理方案。"}
              </p>
            </section>
          </div>
        )}
        <LimitationList limitations={presentation.limitations ?? []} />
        <SwitchToStandard onSwitchToV1={onSwitchToV1} />
      </section>
    );
  }

  const digest = digestAnswer(data.answer);
  if (!digest.plan && !digest.limitations) {
    return (
      <section className="ain-v2-plan" aria-label="处理建议与效果">
        <h3>本次深度分析未生成处理方案</h3>
        <p className="ain-v2-note">需要候选方案、参数调整和仿真对比时，请切换到标准分析。</p>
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
            <p className="ain-v2-note">以上为深度分析的文字方案；需要结构化候选方案、参数调整和仿真对比时，请切换到标准分析。</p>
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
