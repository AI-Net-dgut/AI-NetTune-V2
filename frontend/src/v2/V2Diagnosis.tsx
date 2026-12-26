import type { V2AnalysisView } from "./useV2Analysis";
import V2Result from "./V2Result";

export default function V2Diagnosis({
  view,
}: {
  view: V2AnalysisView;
}) {
  if (!view.pending && !view.error && !view.result) return null;

  if (view.result) {
    return <V2Result result={view.result} />;
  }

  if (view.pending) {
    return (
      <section className="ain-v2-result" aria-label="深度分析中" aria-busy="true">
        <p className="ain-ai-pending" role="status">
          正在深入核查关键数据与证据，完成后展示结论。
        </p>
      </section>
    );
  }

  return (
    <section className="ain-v2-result" aria-label="深度分析未完成">
      <div className="ain-v2-failure" role="alert">
        <div>
          <strong>深度分析未完成</strong>
          <p>{view.error || "请求失败，请稍后重试。"}</p>
        </div>
      </div>
    </section>
  );
}
