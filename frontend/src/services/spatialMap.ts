import type {
  DashboardData,
  QueryScope,
  SpatialFallbackReason,
  SpatialGrid,
  SpatialMapData,
  SpatialPoint,
  SpatialSummary,
} from "../types/backend";

function finite(value: unknown, label: string): number {
  if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) {
    throw new Error(`空间接口 ${label} 无效`);
  }
  const number = Number(value);
  if (!Number.isFinite(number)) throw new Error(`空间接口 ${label} 无效`);
  return number;
}
function count(value: unknown, label: string) {
  const number = finite(value, label);
  if (!Number.isInteger(number) || number < 0) throw new Error(`空间接口 ${label} 无效`);
  return number;
}
const key = (x: number, y: number) => `${x},${y}`;

// Kriging 点位按规则格点中心绘制；从返回坐标推断格距。
// 单一坐标轴无法推断格距时沿用本接口20m默认值，需与空间模型确认。
function spacing(values: number[]) {
  const sorted = [...new Set(values)].sort((a, b) => a - b);
  let step = Infinity;
  for (let i = 1; i < sorted.length; i++) {
    const difference = sorted[i] - sorted[i - 1];
    if (difference > 1e-6) step = Math.min(step, difference);
  }
  return Number.isFinite(step) ? step : 20;
}

function gridFromPoints(points: SpatialPoint[], cellSize: { x: number; y: number }): SpatialGrid | null {
  if (!points.length) return null;
  const xs = points.map(point => point.x), ys = points.map(point => point.y);
  return {
    xMin: Math.min(...xs) - cellSize.x / 2,
    xMax: Math.max(...xs) + cellSize.x / 2,
    yMin: Math.min(...ys) - cellSize.y / 2,
    yMax: Math.max(...ys) + cellSize.y / 2,
    cellSize: { ...cellSize },
  };
}

// 新接口给出 grid；旧接口没有时仍按点距推断，保持对历史记录的兼容。
function parseGrid(raw: unknown, points: SpatialPoint[], method: "kriging" | "grid_mean"): {
  grid: SpatialGrid | null;
  cellSize: { x: number; y: number };
} {
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    const value = raw as Record<string, unknown>;
    try {
      const xMin = finite(value.x_min, "grid.x_min"), xMax = finite(value.x_max, "grid.x_max");
      const yMin = finite(value.y_min, "grid.y_min"), yMax = finite(value.y_max, "grid.y_max");
      const cell = finite(value.cell_size, "grid.cell_size");
      if (xMax > xMin && yMax > yMin && cell > 0) {
        return {
          grid: { xMin, xMax, yMin, yMax, cellSize: { x: cell, y: cell } },
          cellSize: { x: cell, y: cell },
        };
      }
    } catch {
      // 继续按点位推断，避免一处坏元数据拖垮整个图层。
    }
  }
  const cellSize = method === "grid_mean"
    ? { x: 20, y: 20 }
    : { x: spacing(points.map(point => point.x)), y: spacing(points.map(point => point.y)) };
  return { grid: gridFromPoints(points, cellSize), cellSize };
}

function parseFallbackReason(value: unknown, method: "kriging" | "grid_mean"): SpatialFallbackReason | null {
  if (method === "kriging") return null;
  return value === "kriging_unavailable" || value === "insufficient_samples" || value === "fit_failed"
    ? value
    : null;
}

function parseSummary(raw: unknown): SpatialSummary | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const value = raw as Record<string, unknown>;
  if (value.sampled_grid_count == null) return null;
  try {
    const sampledGridCount = count(value.sampled_grid_count, "summary.sampled_grid_count");
    const weakGridCount = value.weak_grid_count == null ? null : count(value.weak_grid_count, "summary.weak_grid_count");
    const weakThresholdDbm = value.weak_threshold_dbm == null
      ? null
      : finite(value.weak_threshold_dbm, "summary.weak_threshold_dbm");
    let weakGridRatio: number | null = null;
    if (value.weak_grid_ratio != null) {
      weakGridRatio = finite(value.weak_grid_ratio, "summary.weak_grid_ratio");
      if (weakGridRatio < 0 || weakGridRatio > 1) throw new Error("summary.weak_grid_ratio 越界");
    }
    return { weakThresholdDbm, weakGridCount, weakGridRatio, sampledGridCount };
  } catch {
    return null;
  }
}

export function parseSpatialMap(value: unknown, scope: QueryScope): SpatialMapData {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("空间接口数据结构无效");
  const data = value as Record<string, unknown>;
  if (data.metric !== "rsrp") throw new Error("空间接口返回指标与请求的 RSRP 不一致");
  if (data.method !== "kriging" && data.method !== "grid_mean") throw new Error("空间接口缺少有效的 method（kriging / grid_mean）");
  if (!Array.isArray(data.values)) throw new Error("空间接口缺少 values 数组");
  const seen = new Set<string>();
  const points: SpatialPoint[] = data.values.map((point: unknown) => {
    if (!Array.isArray(point) || point.length !== 3) throw new Error("空间 values 应为 [x, y, 值] 数组");
    const x = finite(point[0], "x"), y = finite(point[1], "y"), signal = finite(point[2], "RSRP");
    if (seen.has(key(x, y))) throw new Error("空间接口存在重复坐标");
    seen.add(key(x, y));
    return { x, y, value: signal, variance: null };
  });
  const gridCount = count(data.grid_count, "grid_count");
  if (gridCount !== points.length) throw new Error("空间接口 grid_count 与 values 点数不一致");
  const samplePoints = count(data.sample_points, "sample_points");
  const method = data.method;
  const { grid, cellSize } = parseGrid(data.grid, points, method);
  const varianceUnit = typeof data.variance_unit === "string" && data.variance_unit.trim()
    ? data.variance_unit.trim()
    : null;
  const minSamples = data.min_samples == null ? 30 : count(data.min_samples, "min_samples");
  const fallbackReason = parseFallbackReason(data.fallback_reason, method);
  const summary = parseSummary(data.summary);
  let varianceNotice = method === "grid_mean" ? "" : "当前结果未返回估计方差。";

  // 支持与values同序的一维方差，或带坐标的[x,y,方差]数组。
  // 二维矩阵的轴顺序未在上传代码中定义，不能猜测后将方差配错位置。
  if (method === "kriging" && data.variance != null && points.length) {
    try {
      const raw = data.variance;
      if (!Array.isArray(raw) || raw.length !== points.length) throw new Error("variance 点数不匹配");
      const variance = (v: unknown): number | null => {
        if (v == null) return null;
        const n = finite(v, "variance");
        if (n < 0) throw new Error("variance 含负值");
        return n;
      };
      let numbers: (number | null)[];
      if (raw.every(v => !Array.isArray(v))) {
        numbers = raw.map(variance);
      } else if (raw.every(v => Array.isArray(v) && v.length === 3)) {
        const indexed = new Map<string, number | null>();
        for (const item of raw as unknown[][]) {
          const coordinate = key(finite(item[0], "variance.x"), finite(item[1], "variance.y"));
          if (indexed.has(coordinate) || !seen.has(coordinate)) throw new Error("variance 坐标与 values 不匹配");
          indexed.set(coordinate, variance(item[2]));
        }
        numbers = points.map(point => indexed.get(key(point.x, point.y)) ?? null);
      } else throw new Error("variance 应为一维数组或 [x,y,方差] 数组");
      points.forEach((point, i) => { point.variance = numbers[i]; });
      varianceNotice = numbers.some(n => n === null) ? "部分点位缺少估计方差，可信度图中留白。" : "";
    } catch (reason) {
      varianceNotice = `方差数据无法匹配：${reason instanceof Error ? reason.message : "格式无效"}。估计值仍可查看。`;
    }
  }
  return {
    scope: { ...scope }, metric: "rsrp", method, gridCount, samplePoints, points, cellSize,
    grid, fallbackReason, varianceUnit, minSamples, summary,
    varianceNotice,
  };
}

export function getSpatialArea(spatial: SpatialMapData, base: DashboardData["area"]): DashboardData["area"] {
  const area = { ...base };
  for (const point of spatial.points) {
    area.xMin = Math.min(area.xMin, point.x - spatial.cellSize.x / 2);
    area.yMin = Math.min(area.yMin, point.y - spatial.cellSize.y / 2);
    area.xMax = Math.max(area.xMax, point.x + spatial.cellSize.x / 2);
    area.yMax = Math.max(area.yMax, point.y + spatial.cellSize.y / 2);
  }
  return area;
}
