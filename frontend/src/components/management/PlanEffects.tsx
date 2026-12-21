import { useState } from 'react';
import type { EChartsOption } from 'echarts';
import type { SimulationResult } from '../../types/plan';
import { METRIC_META } from '../../types/backend';
import ChartPanel from '../charts/ChartPanel';
import { useChartPalette } from '../../theme/chartPalette';
import SpatialChart, { createProjection, SceneAxes, SCENE_VIEWBOX } from '../charts/SpatialChart';
import { displayMetric } from '../../services/metrics';
import { deltaUnit, judgeMetric } from './planDetailModel';

const colors = ['#67768a', '#2e69d2', '#36b7f3', '#27d7d2', '#58edc6'];
const clock = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });

export default function PlanEffects({ result }: { result: SimulationResult }) {
  const palette = useChartPalette();
  const [preferredView, setView] = useState<'metrics' | 'trend' | 'coverage'>('metrics');
  // 切换方案后，不能停在新方案不存在的图表页签。
  const view = preferredView === 'coverage' && !result.coverage?.points.length
    || preferredView === 'trend' && !result.trend?.points.length ? 'metrics' : preferredView;
  const trend = result.trend;
  const trendMeta = trend ? METRIC_META[trend.metric] : null;
  const option: EChartsOption | null = trend && trendMeta ? {
    animation: false, backgroundColor: palette.canvas, grid: { left: 8, right: 12, top: 24, bottom: 8, outerBoundsMode: 'same', outerBoundsContain: 'all' },
    tooltip: { trigger: 'axis', renderMode: 'richText', ...palette.tooltip },
    xAxis: { ...palette.axis, type: 'time', axisLabel: { ...palette.axis.axisLabel, formatter: (n: number) => clock.format(n) } },
    yAxis: { ...palette.axis, type: 'value', name: trendMeta.unit, scale: true, nameTextStyle: { color: palette.axisName } },
    series: [
      { type: 'line', name: '原配置（仿真）', connectNulls: false, showSymbol: false, itemStyle: { color: '#8da4be' }, data: trend.points.map(point => [Date.parse(point.time), point.before]) },
      { type: 'line', name: '方案预计（仿真）', connectNulls: false, showSymbol: false, itemStyle: { color: '#238f90' }, lineStyle: { type: 'dashed' }, data: trend.points.map(point => [Date.parse(point.time), point.after]) },
    ],
  } : null;
  const coverage = result.coverage;
  const projection = coverage ? createProjection(coverage.area) : null;

  return <>
    <div className="ain-ai-chart-actions ain-effect-tabs" role="group" aria-label="效果对比视图">
      <button type="button" className="ain-button" aria-pressed={view === 'metrics'} onClick={() => setView('metrics')}>指标明细</button>
      {trend?.points.length && option ? <button type="button" className="ain-button" aria-pressed={view === 'trend'} onClick={() => setView('trend')}>趋势对比</button> : null}
      {coverage?.points.length && projection ? <button type="button" className="ain-button" aria-pressed={view === 'coverage'} onClick={() => setView('coverage')}>覆盖对比</button> : null}
    </div>
    {view === 'coverage' && coverage && projection
      ? <><div className="ain-effect-map-pair">{(['before', 'after'] as const).map(key =>
        <SpatialChart key={key} title={key === 'before' ? '原配置（仿真）' : '方案预计（仿真）'} description="RSRP / dBm · 相同坐标与色标" className="ain-effect-map" footer={null}>
          <svg className="ain-spatial-svg" viewBox={SCENE_VIEWBOX} role="img" aria-label={key === 'before' ? '原配置仿真覆盖图' : '新方案仿真覆盖图'}>
            {coverage.points.filter(point => projection.contains(point) && point[key] !== null).map(point => <rect key={`${point.x},${point.y}`} x={projection.x(point.x)} y={projection.y(point.y + coverage.cellSize.y)}
              width={projection.x(point.x + coverage.cellSize.x) - projection.x(point.x)} height={projection.y(point.y) - projection.y(point.y + coverage.cellSize.y)}
              fill={colors[point[key]! < -105 ? 0 : point[key]! < -95 ? 1 : point[key]! < -85 ? 2 : point[key]! < -75 ? 3 : 4]}><title>{displayMetric(point[key] ?? undefined)} dBm</title></rect>)}
            <SceneAxes area={coverage.area} projection={projection} /></svg>
        </SpatialChart>)}</div><p className="ain-plan-note">共同色标 / dBm：&lt; −105、−105～−95、−95～−85、−85～−75、≥ −75；空白为无数据。</p></>
      : view === 'trend' && trend && trendMeta && option
        ? <ChartPanel title={`${trend.objectId} · ${trendMeta.label}仿真趋势`} description="灰线：原配置；青色虚线：方案预计 · 北京时间" option={option} height={190} />
        : result.metrics.length > 0
          ? <div className="ain-plan-table-wrap">
            <table className="ain-plan-table">
              <caption className="ain-plan-sr-only">全部指标对比</caption>
              <thead><tr><th scope="col">指标</th><th scope="col">原配置</th><th scope="col">方案预计</th><th scope="col">变化</th><th scope="col">判定</th></tr></thead>
              <tbody>
                {result.metrics.map((metric, index) => {
                  const meta = METRIC_META[metric.key];
                  const judgement = judgeMetric(metric.key, metric.before, metric.after);
                  return <tr key={`${metric.objectId}-${metric.key}-${index}`}>
                    <th scope="row"><span>{meta.label}</span><small>{metric.objectId}</small></th>
                    <td>{displayMetric(metric.before ?? undefined)}<small>{meta.unit}</small></td>
                    <td className="is-plan-value">{displayMetric(metric.after ?? undefined)}<small>{meta.unit}</small></td>
                    <td>{judgement.delta === null ? '—' : `${judgement.delta > 0 ? '+' : ''}${displayMetric(judgement.delta)} ${deltaUnit(metric.key)}`}</td>
                    <td data-metric-tone={judgement.tone}>{judgement.label}</td>
                  </tr>;
                })}
              </tbody>
            </table>
          </div>
          : <p className="ain-plan-empty-inline">本次未返回可对比的指标。</p>}
  </>;
}
