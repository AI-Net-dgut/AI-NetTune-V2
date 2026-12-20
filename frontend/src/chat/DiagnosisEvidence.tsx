import type { Candidate, Diagnosis } from "../types/backend";
import { apCandidateGroups, evidenceText } from "../components/analysis/diagnosisPresentation";
import { displayMetric } from "../services/metrics";
import type { EvidenceSelection } from "./DiagnosisCharts";
import { causeEvidenceSelection } from "./causeEvidence";

function causeText(object: string, cause: string) {
  let text = cause || "候选原因待补充";
  for (const id of object.split("、").map(item => item.trim()).filter(Boolean)) {
    if (!text.startsWith(id)) continue;
    const stripped = text.slice(id.length).replace(/^[\s·:：-]+/, "");
    if (stripped) text = stripped;
    break;
  }
  return text;
}

function CandidateCard({ candidate, object, index, onEvidence }:
  { candidate: Candidate; object: string; index: number; onEvidence?: (selection: Omit<EvidenceSelection, "id">) => void }) {
  const points = ([
    ["支持", candidate.support[0]], ["限制", candidate.against[0]], ["待核查", candidate.checks[0]],
  ] as const).filter(([, line]) => Boolean(line));
  return <article className="ain-proof-card">
    <div className="ain-proof-card-head">
      <span className="ain-proof-rank" aria-hidden="true">{index}</span>
      <div className="ain-proof-card-title">
        {object && object !== "整体网络" && <span className="ain-proof-object">{object}</span>}
        <strong>{causeText(object, candidate.cause)}</strong>
      </div>
      {onEvidence && <button type="button" className="ain-ai-text-button" aria-label={`查看${object}该原因的数据证据图`}
        onClick={() => onEvidence(causeEvidenceSelection(candidate, /^AP-\d+$/.test(object) ? object : undefined))}>数据图 →</button>}
    </div>
    {points.length > 0 && <dl className="ain-proof-points">
      {points.map(([label, line]) => <div key={label}><dt>{label}</dt><dd>{line}</dd></div>)}
    </dl>}
  </article>;
}

// 只保留候选原因和少量可核查的数据，指标明细、AP 对照、告警统一收进“更多数据”。
export default function DiagnosisEvidence({ diagnosis, onEvidence }: {
  diagnosis: Diagnosis;
  onEvidence?: (selection: Omit<EvidenceSelection, "id">) => void;
}) {
  const groups = apCandidateGroups(diagnosis).filter(group => group.candidates.length > 0);
  const mainObject = diagnosis.affectedAps.join("、") || "整体网络";
  const candidates = [
    ...diagnosis.candidates.map(candidate => ({ object: mainObject, candidate })),
    ...groups.flatMap(group => group.candidates.map(candidate => ({ object: group.id, candidate }))),
  ];
  const visibleCandidates = candidates.slice(0, 3);
  const remainingEvidence = diagnosis.evidence.slice(4);
  const moreCount = remainingEvidence.length + diagnosis.comparison.length + diagnosis.alarms.length;
  const hasContent = candidates.length || moreCount;
  if (!hasContent) return null;
  return <details className="ain-ai-details">
    <summary>候选原因与补充证据</summary>
    <div className="ain-proof">
      {visibleCandidates.length > 0 && <>
        <div className="ain-proof-heading">
          <span>候选原因</span>
          <small>按现有证据排序，尚未经过现场验证</small>
        </div>
        <div className="ain-proof-list">
          {visibleCandidates.map((item, index) => <CandidateCard key={`${item.object}-${index}`} candidate={item.candidate}
            object={item.object} index={index + 1} onEvidence={onEvidence} />)}
        </div>
        {candidates.length > visibleCandidates.length && <p className="ain-proof-more-note">
          另有 {candidates.length - visibleCandidates.length} 条候选原因，可结合完整研判或重新提问核查。
        </p>}
      </>}
      {moreCount > 0 && <details className="ain-proof-more">
        <summary>更多数据（{moreCount}）</summary>
        {remainingEvidence.length > 0 && <section>
          <h5>其他指标证据</h5>
          <ul>{remainingEvidence.map((item, index) => <li key={index}>{evidenceText(item)}{item.status && ` · ${item.status}`}</li>)}</ul>
        </section>}
        {diagnosis.comparison.length > 0 && <section>
          <h5>{diagnosis.answerFocus && diagnosis.answerFocus.kind !== "overview" ? "同窗 AP 主判定 · 背景对照" : diagnosis.comparison.length > 1 ? "AP 指标对照 · 时段均值" : "AP 指标 · 时段均值"}</h5>
          <div className="ain-proof-table"><table>
            <thead><tr><th scope="col">AP</th><th scope="col">判定</th><th scope="col">RSRP / dBm</th><th scope="col">SINR / dB</th><th scope="col">吞吐 / Mbps</th><th scope="col">PRB / %</th></tr></thead>
            <tbody>{diagnosis.comparison.map((item, index) => <tr key={`${item.id}-${index}`} data-affected={diagnosis.affectedAps.includes(item.id)}>
              <th scope="row">{item.id}</th><td>{item.type} · {item.level}</td><td>{displayMetric(item.rsrp)}</td><td>{displayMetric(item.sinr)}</td><td>{displayMetric(item.throughput)}</td><td>{displayMetric(item.prb)}</td>
            </tr>)}</tbody>
          </table></div>
        </section>}
        {diagnosis.alarms.length > 0 && <section>
          <h5>相关告警（{diagnosis.alarms.length} 条）</h5>
          <ul>{diagnosis.alarms.map((item, index) => <li key={index}>{item.time} · {item.ap} · {item.type} · {item.level}{item.cause && `：${item.cause}`}</li>)}</ul>
        </section>}
      </details>}
    </div>
  </details>;
}
