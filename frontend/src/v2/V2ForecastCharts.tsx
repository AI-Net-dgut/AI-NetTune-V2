import { useMemo } from "react";
import ChartPanel from "../components/charts/ChartPanel";
import { useChartPalette } from "../theme/chartPalette";
import type { V2Chart } from "./contract";
import {
  forecastChartMeta,
  forecastChartOption,
  forecastSeries,
} from "./forecastCharts";
import "./V2ForecastCharts.css";

/**
 * 预测图表只消费本次 V2 预测响应里的 charts[].series。
 * 不使用 DiagnosisCharts 的当前窗口历史数据，序列缺失时宁可不画。
 */
export default function V2ForecastCharts({ charts }: { charts: V2Chart[] }) {
  const palette = useChartPalette();
  const items = useMemo(() => charts.flatMap((chart, index) => {
    const series = forecastSeries(chart);
    if (!series) return [];
    return [{
      key: `${chart.kind}|${chart.series_id ?? ""}|${chart.object_id}|${chart.metric}|${index}`,
      meta: forecastChartMeta(chart, series),
      option: forecastChartOption(chart, series, palette),
      hasInterval: series.predicted.some(point => point.lower != null && point.upper != null),
    }];
  }), [charts, palette]);

  if (!items.length) {
    return charts.length > 0
      ? (
        <p className="ain-v2-forecast-chart-empty ain-v2-note" role="note">
          本次返回的图表缺少可绘制的预测序列，未用历史实测图替代。
        </p>
      )
      : null;
  }

  const hasInterval = items.some(item => item.hasInterval);
  return (
    <section className="ain-v2-forecast-charts" aria-label="预测图表">
      <div className="ain-v2-forecast-charts-heading">
        <h4>预测图表</h4>
        <span>{items.length} 张</span>
      </div>
      <p className="ain-v2-note">
        实线为历史实测，虚线为未来预测；阴影为预测窗口
        {hasInterval ? "，淡色带为历史拟合残差经验区间" : ""}。预测数据不是未来实测。
      </p>
      <div className="ain-v2-forecast-chart-list">
        {items.map(item => (
          <ChartPanel
            key={item.key}
            title={item.meta.title}
            description={item.meta.description}
            option={item.option}
            height={190}
          />
        ))}
      </div>
    </section>
  );
}
