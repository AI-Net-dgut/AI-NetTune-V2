import type { Candidate, Diagnosis } from "../../types/backend";
import { displayMetric } from "../../services/metrics";

const METRICS: Record<string, { label: string; unit: string }> = {
  rsrp: { label: "RSRP", unit: "dBm" },
  sinr: { label: "SINR", unit: "dB" },
  throughput: { label: "吞吐量", unit: "Mbps" },
  prb_usage: { label: "PRB 占用率", unit: "%" },
  packet_loss: { label: "丢包率", unit: "%" },
  sample_count: { label: "有效采样数", unit: "条" },
  weak_coverage_ratio: { label: "弱覆盖采样占比", unit: "%" },
  congestion_ratio: { label: "拥塞采样占比", unit: "%" },
  sinr_low_share: { label: "低 SINR 采样占比", unit: "%" },
  spectrum_low_share: { label: "低 SINR 采样占比", unit: "%" },
  spectrum_power_bands: { label: "功率越阈频段数", unit: "个" },
  spectrum_occupancy_bands: { label: "占用率越阈频段数", unit: "个" },
};

export function evidenceLabel(metric: string) {
  return METRICS[metric]?.label || metric || "未命名指标";
}

export function evidenceUnit(metric: string) {
  return METRICS[metric]?.unit || "";
}

/** 后端占比证据以 0~1 的小数返回，展示时换算为百分数。 */
export function evidenceIsRatio(metric: string) {
  return ["weak_coverage_ratio", "congestion_ratio", "sinr_low_share", "spectrum_low_share"].includes(metric);
}

export function evidenceNumber(metric: string, value: number) {
  return evidenceIsRatio(metric) ? value * 100 : value;
}

export function evidenceText(item: Diagnosis["evidence"][number]) {
  const unit = evidenceUnit(item.metric);
  const suffix = unit ? ` ${unit}` : "";
  const value = evidenceNumber(item.metric, item.value);
  const threshold = evidenceNumber(item.metric, item.threshold);

  return `${evidenceLabel(item.metric)} ${displayMetric(value)}${suffix} · 阈值 ${displayMetric(threshold)}${suffix}`;
}

function sameCandidate(a: Candidate, b: Candidate) {
  const same = (x: string[], y: string[]) =>
    x.length === y.length &&
    x.every((value, index) => value === y[index]);

  return (
    a.rank === b.rank &&
    a.cause === b.cause &&
    Object.is(a.score, b.score) &&
    same(a.support, b.support) &&
    same(a.against, b.against) &&
    same(a.checks, b.checks)
  );
}

export function apCandidateGroups(result: Diagnosis) {
  const ids = [...new Set(result.affectedAps.filter(id => id.trim()))];

  const mainAp =
    result.state === "anomaly" && ids.length === 1 ? ids[0] : null;

  return result.apCandidates.map(group => {
    const remaining = group.candidates.filter(
      candidate =>
        !(
          group.id === mainAp &&
          result.candidates.some(main => sameCandidate(main, candidate))
        ),
    );

    return {
      id: group.id,
      candidates: remaining,
      shownInMain: group.candidates.length - remaining.length,
    };
  });
}
