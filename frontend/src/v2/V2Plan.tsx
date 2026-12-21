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
