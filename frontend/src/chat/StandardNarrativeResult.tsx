import type { ChatResult } from "../types/backend";
import { analysisSections } from "./analysisText";
import { ReplyText } from "./AnalysisNarrative";
import { endStateLabels, windowAssessmentLabels } from "../services/userExperience";
import type { EvidenceSelection } from "./DiagnosisCharts";
import "./DiagnosisDetail.css";
import "../v2/V2Result.css";

const TYPE_LABELS: Record<string, string> = {
  query_kpi: "指标分析",
  get_heatmap: "信号分布",
  get_topology: "拓扑连接",
  forecast: "未来风险",
  worst_ap_forecast: "未来风险",
  retrieve_cases: "历史案例参考",
  chat: "综合研判",
};

function sectionKind(title: string) {
  if (/原因|限制|前提|风险|不确定/.test(title)) return "reason";
  if (/处理|方案|建议|预计|效果/.test(title)) return "action";
  return "other";
}

/**
 * 标准链路回退时，把自由文本回答按 V2 结果卡的结构展示：
 * 研判结论、范围与判断状态、分段说明。深度结果与回退结果共用同一套视觉层级。
 */
export default function StandardNarrativeResult({
  result,
  onEvidence,
}: {
  result: ChatResult;
  onEvidence?: (selection: Omit<EvidenceSelection, "id">) => void;
}) {
  const hasAiAnswer = Boolean(result.answerLlm && result.answerCheck?.ok);
  const answer = hasAiAnswer ? result.answerLlm!.trim() : result.reply.trim();
  // 标准链路的模型回答可能使用“预计效果/前提与风险”标题；归并到现有卡片标题体系。
  const prepared = answer
    .replace(/【预计效果】/g, "【处理与预估】")
    .replace(/【前提与风险】/g, "【原因与限制】")
    .replace(/^[ \t]*(?:#{1,6}\s*)?(?:\*\*)?预计效果(?:\*\*)?[：:]\s*/gm, "【处理与预估】")
    .replace(/^[ \t]*(?:#{1,6}\s*)?(?:\*\*)?前提与风险(?:\*\*)?[：:]\s*/gm, "【原因与限制】");
  const sections = analysisSections(prepared);
  const conclusion = sections.find(section => section.title === "研判结论");
  const bodySections = conclusion ? sections.filter(section => section !== conclusion) : sections;
  const assessment = result.userAssessment;
  const goal = result.plans?.find(plan => plan.goal)?.goal;
  const typeLabel = goal
    ? "目标评估"
    : assessment || result.intent === "user_experience"
      ? "用户体验评估"
      : TYPE_LABELS[result.intent] ?? "综合研判";
  const target = result.subject?.id ?? result.worstAp ?? "";
  const title = [target, typeLabel].filter(Boolean).join(" · ") || "指标规则研判";
  const assessmentSummary = assessment
    ? `${windowAssessmentLabels[assessment.windowAssessment]}；${endStateLabels[assessment.endState]}。`
    : "";
  const summary = conclusion?.text.trim() || "";
  const tone = assessment
    ? assessment.windowAssessment === "exceeded"
      || assessment.endState === "persistent_anomaly"
      || assessment.endState === "warning"
      ? "warning"
      : assessment.windowAssessment === "insufficient_data" || assessment.dataStatus === "insufficient_data"
        ? "info"
        : "normal"
    : goal?.status === "estimated_unmet"
      ? "warning"
      : "info";

  return (
    <section className="ain-v2-result ain-standard-result" aria-label="指标规则研判结果">
      <article className={`ain-verdict is-${tone}`}>
        <div className="ain-verdict-top">
          <div className="ain-verdict-kicker-line">
            <span className="ain-verdict-kicker">研判结论</span>
            <span className="ain-verdict-source">
              {hasAiAnswer ? "指标规则研判 · 数字已核对" : "指标规则研判"}
            </span>
          </div>
        </div>
        <div className="ain-v2-verdict-head">
          <h3 className="ain-v2-verdict-label">{title}</h3>
        </div>
        {(summary || assessmentSummary) && (
          <p className="ain-verdict-summary ain-v2-answer">{summary || assessmentSummary}</p>
        )}
        {summary && assessmentSummary && <p className="ain-v2-note">{assessmentSummary}</p>}
        {assessment?.policy.source && <p className="ain-v2-note">{assessment.policy.source}</p>}
        {result.subject && (
          <p className="ain-v2-note">
            分析对象：用户 {result.subject.id}（{result.subject.samples} 条采样；接入过
            {result.subject.servingAps.join("、") || "未知 AP"}；主服务 AP：
            {result.subject.primaryAp ?? "未判定"}）
            {result.plans?.length ? "；下方方案以该 AP 为落点" : ""}
          </p>
        )}
        {onEvidence && result.subject && (
          <div className="ain-answer-evidence-links ain-verdict-links" aria-label="判断依据的数据图入口">
            <span className="ain-verdict-links-label">数据证据</span>
            <button type="button" className="ain-ai-text-button"
              onClick={() => onEvidence({ view: "trend", objectId: result.subject!.id, metric: "rsrpDbm" })}>
              查看信号证据图
            </button>
            <button type="button" className="ain-ai-text-button"
              onClick={() => onEvidence({ view: "trend", objectId: result.subject!.id, metric: "throughputMbps" })}>
              查看体验证据图
            </button>
            <button type="button" className="ain-ai-text-button"
              onClick={() => onEvidence({ view: "connections", objectId: result.subject!.id })}>
              查看连接关系
            </button>
          </div>
        )}
      </article>
      {bodySections.length > 0 && (
        <div className="ain-diagnosis-sections">
          {bodySections.map((section, index) => (
            <section
              className={`ain-diagnosis-section is-${sectionKind(section.title)}`}
              key={`${section.title}-${index}`}
            >
              <h4>{section.title}</h4>
              <ReplyText text={section.text} />
            </section>
          ))}
        </div>
      )}
    </section>
  );
}
