import type { EChartsOption } from "echarts";
import { toEpoch } from "../services/backend";
import type { ChartPalette } from "../theme/chartPalette";
import type { V2Chart, V2WindowRange } from "./contract";

/**
 * 预测图表数据只来自 V2 预测快照的 charts[].series。
 * 预测序列缺失或没有可用预测点时返回 null，绝不拿当前窗口的历史实测数据补齐。
 */
export interface ForecastChartPoint {
  time: string;
  epoch: number;
  value: number | null;
  breach_ratio?: number | null;
  lower?: number | null;
  upper?: number | null;
}

export interface ForecastChartSeries {
  history: ForecastChartPoint[];
  predicted: ForecastChartPoint[];
  forecastWindow: V2WindowRange | null;
}

const FORECAST_CHART_KINDS = new Set(["forecast_coverage", "forecast_trend"]);

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function epoch(value: unknown): number | null {
  if (typeof value !== "string" || !value) return null;
  try {
    return toEpoch(value);
  } catch {
    return null;
  }
}

function windowRange(value: unknown): V2WindowRange | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const source = value as Record<string, unknown>;
  const start = typeof source.start === "string" ? source.start : "";
  const end = typeof source.end === "string" ? source.end : "";
  return start && end ? { start, end } : null;
}

function parsePoints(value: unknown, forecast: boolean): ForecastChartPoint[] {
  if (!Array.isArray(value)) return [];
  const points: ForecastChartPoint[] = [];
  for (const raw of value) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) continue;
    const source = raw as Record<string, unknown>;
    const time = typeof source.time === "string" ? source.time : "";
    const at = epoch(time);
    if (at === null) continue;
    const point: ForecastChartPoint = {
      time,
      epoch: at,
      value: numberOrNull(source.value),
    };
    const breach = numberOrNull(source.breach_ratio);
    if (breach !== null) point.breach_ratio = breach;
    if (forecast) {
      const lower = numberOrNull(source.lower);
      const upper = numberOrNull(source.upper);
      if (lower !== null) point.lower = lower;
      if (upper !== null) point.upper = upper;
    }
    points.push(point);
  }
  return points.sort((a, b) => a.epoch - b.epoch);
}

/** 校验并提取预测序列；只有历史点、没有可用预测点的图表不会作为预测图展示。 */
export function forecastSeries(chart: V2Chart): ForecastChartSeries | null {
  if (!FORECAST_CHART_KINDS.has(chart.kind)) return null;
  if (!chart.series || typeof chart.series !== "object" || Array.isArray(chart.series)) return null;
  const source = chart.series as Record<string, unknown>;
  const history = parsePoints(source.history, false);
  const predicted = parsePoints(source.predicted, true);
  const hasForecast = predicted.some(point =>
    point.value !== null || point.lower !== null || point.upper !== null);
  if (!predicted.length || !hasForecast) return null;
  return {
    history,
    predicted,
    forecastWindow: chart.forecast_window
      ?? windowRange(source.forecast_window)
      ?? chart.window
      ?? null,
  };
}

export interface ForecastChartMeta {
  title: string;
  description: string;
}

export function forecastChartMeta(chart: V2Chart, series: ForecastChartSeries): ForecastChartMeta {
  const title = `${chart.object_id || "网络"} · ${chart.metric || "预测指标"}`;
  const parts = [
    chart.unit || "",
    series.forecastWindow
      ? `预测窗口 ${series.forecastWindow.start} — ${series.forecastWindow.end}`
      : "预测窗口未标注",
    chart.threshold?.value != null
      ? `${chart.threshold.label || "阈值"} ${chart.threshold.value}${chart.unit ? ` ${chart.unit}` : ""}`
      : "",
    chart.related_alert_ids?.length
      ? `关联 ${chart.related_alert_ids.length} 项预测风险`
      : "",
  ].filter(Boolean);
  return { title, description: parts.join(" · ") };
}

/**
 * 生成历史实测（实线）与未来预测（虚线）同图的 ECharts 配置。
 * 预测区间用上下界之差绘制淡色带；没有上下界时不绘制区间。
 */
export function forecastChartOption(
  chart: V2Chart,
  series: ForecastChartSeries,
  palette: ChartPalette,
): EChartsOption {
  const unit = chart.unit || "";
  const metric = chart.metric || "预测指标";
  const threshold = chart.threshold?.value ?? null;
  const historyColor = palette.dark ? "#4cc9b9" : "#279c91";
  const forecastColor = palette.dark ? "#6aaefb" : "#2779e9";
  const points = new Map<number, { point: ForecastChartPoint; label: string }>();
  for (const point of series.history) points.set(point.epoch, { point, label: "历史实测" });
  for (const point of series.predicted) points.set(point.epoch, { point, label: "未来预测" });

  const historyData = series.history.map(point => [point.epoch, point.value]);
  const predictedData = series.predicted.map(point => [point.epoch, point.value]);
  // 预测线从最后一个历史点起画，避免预测边界处出现视觉断点；该点仍按历史点解释。
  const lastHistory = series.history.at(-1);
  const firstPredicted = series.predicted[0];
  if (lastHistory && lastHistory.value !== null && firstPredicted
    && lastHistory.epoch < firstPredicted.epoch) {
    predictedData.unshift([lastHistory.epoch, lastHistory.value]);
  }

  const hasBand = series.predicted.some(point => point.lower != null && point.upper != null);
  const lowerData = series.predicted.map(point => [point.epoch, point.lower ?? null]);
  const bandData = series.predicted.map(point =>
    [point.epoch, point.lower != null && point.upper != null ? point.upper - point.lower : null]);
  const values = [...series.history, ...series.predicted]
    .flatMap(point => [point.value, point.lower, point.upper])
    .filter((value): value is number => typeof value === "number");
  if (threshold !== null) values.push(threshold);
  const low = values.length ? Math.min(...values) : 0;
  const high = values.length ? Math.max(...values) : 1;
  const pad = Math.max((high - low) * 0.12, 1);
  const base = series.forecastWindow ? epoch(series.forecastWindow.start) : null;
  const forecastEnd = series.forecastWindow ? epoch(series.forecastWindow.end) : null;
  const times = [...series.history, ...series.predicted].map(point => point.epoch);
  const earliest = times.length ? Math.min(...times) : null;
  const latest = times.length ? Math.max(...times) : null;
  // 横轴必须覆盖历史实测段；预测起点只用竖线标记，不能把历史线裁掉。
  const begin = earliest;
  const end = forecastEnd !== null ? Math.max(forecastEnd, latest ?? forecastEnd) : latest;
  const validEnd = end !== null && begin !== null && end > begin;
  const axis = {
    axisLabel: { ...palette.axis.axisLabel, fontSize: 10 },
    axisLine: palette.axis.axisLine,
    axisTick: { show: false },
    splitLine: palette.axis.splitLine,
  };

  return {
    animation: false,
    backgroundColor: palette.canvas,
    textStyle: { fontFamily: "Arial, Microsoft YaHei, sans-serif", color: palette.axis.axisLabel.color },
    grid: { left: 8, right: 14, top: 26, bottom: 8, outerBoundsMode: "same", outerBoundsContain: "all" },
    tooltip: {
      trigger: "axis",
      renderMode: "richText",
      ...palette.tooltip,
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params];
        const hit = list.find(item => {
          if (!item || typeof item !== "object") return false;
          const name = (item as { seriesName?: unknown }).seriesName;
          return name === "历史实测" || name === "未来预测";
        }) as { value?: unknown } | undefined;
        const raw = hit?.value;
        const stamp = Array.isArray(raw) ? Number(raw[0]) : Number.NaN;
        const found = points.get(stamp);
        if (!found) return "暂无有效预测数据";
        const { point, label } = found;
        const lines = [
          `${point.time}（北京时间）`,
          `${label} · ${metric}：${point.value === null ? "暂无数据" : `${point.value}${unit ? ` ${unit}` : ""}`}`,
        ];
        if (point.breach_ratio != null) {
          lines.push(`越阈频段比例：${Math.round(point.breach_ratio * 100)}%`);
        }
        if (point.lower != null && point.upper != null) {
          lines.push(`预测区间：${point.lower}—${point.upper}${unit ? ` ${unit}` : ""}（历史拟合残差经验区间）`);
        }
        if (threshold !== null) {
          lines.push(`${chart.threshold?.label || "阈值"}：${threshold}${unit ? ` ${unit}` : ""}`);
        }
        return lines.join("\n");
      },
    },
    xAxis: {
      ...axis,
      type: "time",
      ...(validEnd ? { min: begin as number, max: end as number } : {}),
      splitNumber: 5,
      axisLabel: {
        ...axis.axisLabel,
        hideOverlap: true,
        formatter: (value: number) => new Date(value + 8 * 3600_000).toISOString().slice(11, 16),
      },
    },
    yAxis: {
      ...axis,
      type: "value",
      name: unit,
      nameTextStyle: { color: palette.axisName, fontSize: 10 },
      min: Math.floor((low - pad) * 10) / 10,
      max: Math.ceil((high + pad) * 10) / 10,
      splitNumber: 3,
      axisLabel: {
        ...axis.axisLabel,
        formatter: (value: number) => Number(value.toFixed(2)).toString(),
      },
    },
    series: [
      ...(hasBand ? [
        {
          name: "预测下界",
          type: "line" as const,
          stack: "interval",
          stackStrategy: "all" as const,
          symbol: "none",
          silent: true,
          lineStyle: { opacity: 0 },
          areaStyle: { opacity: 0 },
          data: lowerData,
          connectNulls: false,
          tooltip: { show: false },
        },
        {
          name: "预测区间",
          type: "line" as const,
          stack: "interval",
          stackStrategy: "all" as const,
          symbol: "none",
          silent: true,
          lineStyle: { opacity: 0 },
          areaStyle: { color: palette.bandFill, opacity: palette.dark ? 0.5 : 0.7 },
          data: bandData,
          connectNulls: false,
          tooltip: { show: false },
        },
      ] : []),
      {
        name: "历史实测",
        type: "line",
        showSymbol: false,
        connectNulls: false,
        data: historyData,
        lineStyle: { color: historyColor, width: 2 },
        itemStyle: { color: historyColor },
        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: palette.dark ? "#5b7590" : "#8a9eb6", type: "dashed" },
          label: { color: palette.markLineLabel, fontSize: 10 },
          data: [
            ...(base !== null ? [{
              xAxis: base,
              label: { formatter: "预测起点", position: "insideEndTop" as const },
            }] : []),
            ...(threshold !== null ? [{
              yAxis: threshold,
              lineStyle: { color: "#e6a23c", type: "dashed" as const },
              label: {
                formatter: `${chart.threshold?.label || "阈值"} ${threshold}`,
                position: "insideEndTop" as const,
              },
            }] : []),
          ],
        },
        markArea: {
          silent: true,
          itemStyle: { color: palette.dark ? "rgba(255,185,120,0.08)" : "rgba(255,185,120,0.1)" },
          data: base !== null && validEnd ? [[{ xAxis: base }, { xAxis: end as number }]] : [],
        },
      },
      {
        name: "未来预测",
        type: "line",
        showSymbol: false,
        connectNulls: false,
        data: predictedData,
        lineStyle: { color: forecastColor, width: 2, type: "dashed" },
        itemStyle: { color: forecastColor },
      },
    ],
  };
}
