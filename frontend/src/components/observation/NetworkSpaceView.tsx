import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { DashboardData, NetworkLink, SpatialMapData } from '../../types/backend';
import type { ObservationTarget } from '../../services/dataObservation';
import { isRelatedLink, latestObservationLinks } from '../../services/dataObservation';
import { topologyNodes } from '../../services/topology';
import { displayMetric } from '../../services/metrics';
import SpatialChart, { createProjection, SceneAxes, SceneNode, SCENE_VIEWBOX } from '../charts/SpatialChart';

const BANDS = [
  { label: '< −105', color: '#67768a' }, { label: '−105～−95', color: '#2e69d2' },
  { label: '−95～−85', color: '#36b7f3' }, { label: '−85～−75', color: '#27d7d2' },
  { label: '≥ −75', color: '#58edc6' },
];
// 可信度使用黄→红，和 RSRP 的蓝→绿色板明确分开，避免把方差读成信号强度。
const VARIANCE_COLORS = ['#f6e7a6', '#f2c66a', '#eb9b5b', '#dd6f52', '#c94a4d'];
const WEAK_RSRP_DBM = -105;
type Surface = 'topology' | 'signal';
type SignalLayer = 'sampled' | 'estimated' | 'variance';
interface MapCell {
  key: string;
  kind: SignalLayer;
  x: number;
  y: number;
  width: number;
  height: number;
  value: number;
  count?: number;
  variance?: number | null;
  estimate?: number;
}
const formatNumber = (value: number, digits = 1) => String(Number(value.toFixed(digits)));
const prettyUnit = (unit: string | null | undefined) => unit ? unit.replace(/\^2/g, "²") : "";
const percentText = (ratio: number) => `${Number((ratio * 100).toFixed(1))}%`;
function fallbackReasonText(spatial: SpatialMapData) {
  if (spatial.fallbackReason === "kriging_unavailable") return "当前未启用空间估计能力";
  if (spatial.fallbackReason === "insufficient_samples") {
    return `有效采样点 ${spatial.samplePoints} 个，少于所需的 ${spatial.minSamples} 个`;
  }
  if (spatial.fallbackReason === "fit_failed") return "空间估计计算失败";
  return "当前窗口未生成空间估计";
}
interface Props {
  data: DashboardData; target: ObservationTarget; spatial: SpatialMapData | null;
  pending: boolean; error: string; onRetry: () => void;
  onSelect: (target: ObservationTarget) => void;
  selectedLink: NetworkLink | null; onSelectLink: (link: NetworkLink) => void;
  spatialNotice?: string;
}
export default function NetworkSpaceView({ data, target, spatial, pending, error, onRetry, onSelect,
  selectedLink, onSelectLink, spatialNotice = '' }: Props) {
  const [surface, setSurface] = useState<Surface>('signal');
  const [signalLayer, setSignalLayer] = useState<SignalLayer>('sampled');
  const [connections, setConnections] = useState(true);
  const [connectionPeriod, setConnectionPeriod] = useState<'latest' | 'window'>('window');
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const latestLinks = useMemo(() => latestObservationLinks(data.metrics), [data.metrics]);
  const links = connectionPeriod === 'latest' ? latestLinks : data.links;
  // 场景固定边界；异步估计结果和 UE 移动都不再改变画布比例。
  const area = data.area;
  const nodes = useMemo(() => topologyNodes(data, connectionPeriod), [data, connectionPeriod]);
  const projection = createProjection(area);
  const estimateAvailable = spatial?.method === 'kriging';
  const varianceAvailable = Boolean(estimateAvailable && spatial?.points.some(point => point.variance !== null));
  const effectiveSignalLayer: SignalLayer = signalLayer === 'estimated' && !estimateAvailable ? 'sampled'
    : signalLayer === 'variance' && !varianceAvailable ? 'sampled' : signalLayer;
  const layer: 'topology' | SignalLayer = surface === 'topology' ? 'topology' : effectiveSignalLayer;
  const varianceUnit = prettyUnit(spatial?.varianceUnit);
  const unitSuffix = varianceUnit ? ` ${varianceUnit}` : "";
  let cells: MapCell[] = [];
  if (surface === 'signal' && effectiveSignalLayer === 'sampled') {
    cells = data.cells.map(cell => ({ key: `s:${cell.x},${cell.y}`, kind: 'sampled', x: cell.x, y: cell.y,
      width: data.gridSize, height: data.gridSize, value: cell.value, count: cell.count }));
  } else if (surface === 'signal' && effectiveSignalLayer === 'estimated' && spatial) {
    cells = spatial.points.map(point => ({ key: `e:${point.x},${point.y}`, kind: 'estimated',
      x: point.x - spatial.cellSize.x / 2, y: point.y - spatial.cellSize.y / 2,
      width: spatial.cellSize.x, height: spatial.cellSize.y, value: point.value, variance: point.variance }));
  } else if (surface === 'signal' && effectiveSignalLayer === 'variance' && spatial) {
    cells = spatial.points.flatMap(point => point.variance === null ? [] : [{ key: `v:${point.x},${point.y}`,
      kind: 'variance' as const, x: point.x - spatial.cellSize.x / 2, y: point.y - spatial.cellSize.y / 2,
      width: spatial.cellSize.x, height: spatial.cellSize.y, value: point.variance, variance: point.variance,
      estimate: point.value }]);
  }
  const selectedCell = cells.find(cell => cell.key === selectedKey) ?? null;
  const varianceValues = effectiveSignalLayer === 'variance' ? cells.map(cell => cell.value) : [];
  const varianceMin = varianceValues.length ? Math.min(...varianceValues) : 0;
  const varianceMax = varianceValues.length ? Math.max(...varianceValues) : 0;
  const varianceColor = (value: number) => VARIANCE_COLORS[varianceMax === varianceMin ? 0
    : Math.min(4, Math.floor((value - varianceMin) / (varianceMax - varianceMin) * 5))];
  const color = (value: number) => effectiveSignalLayer === 'variance' ? varianceColor(value)
    : BANDS[value < -105 ? 0 : value < -95 ? 1 : value < -85 ? 2 : value < -75 ? 3 : 4].color;
  const byId = new Map(nodes.map(node => [node.id, node]));
  const missingNodes = nodes.filter(node => node.missingSample).length;
  const outsideNodes = nodes.filter(node => !projection?.contains(node)).length;
  const outsideCells = cells.filter(cell => cell.x < area.xMin || cell.y < area.yMin || cell.x + cell.width > area.xMax || cell.y + cell.height > area.yMax).length;
  const related = new Set(links.filter(link => isRelatedLink(link, target)).flatMap(link => [link.source, link.target]));
  const apCount = nodes.filter(node => node.type === 'ap').length;
  const ueCount = nodes.filter(node => node.type === 'ue').length;
  const weakThreshold = spatial?.summary?.weakThresholdDbm ?? WEAK_RSRP_DBM;
  const sampledWeakCount = data.cells.filter(cell => cell.value < weakThreshold).length;
  const returnedVarianceCount = spatial?.points.filter(point => point.variance !== null).length ?? 0;
  const summary = spatial?.summary;
  const description = layer === 'topology' ? 'AP / UE 位置与服务关系'
    : layer === 'variance' ? `估计可信度 · 方差越小越可信${varianceUnit ? ` · ${varianceUnit}` : ''}`
      : layer === 'estimated' ? '覆盖估算 · 历史窗口 RSRP'
        : data.sampledFrameTime !== undefined ? `最新帧实测采样 · ${data.sampledFrameTime ?? '暂无采样'} · RSRP`
          : '实测采样 · 历史窗口 RSRP 均值';
  function center(cell: MapCell) {
    return { x: cell.x + cell.width / 2, y: cell.y + cell.height / 2 };
  }
  function cellTitle(cell: MapCell) {
    const { x, y } = center(cell);
    if (cell.kind === 'sampled') {
      return `实测网格 中心 (${formatNumber(x)}, ${formatNumber(y)}) m：RSRP ${displayMetric(cell.value)} dBm；${cell.count ?? 0} 条采样`;
    }
    if (cell.kind === 'estimated') {
      return `估算网格 中心 (${formatNumber(x)}, ${formatNumber(y)}) m：预测 RSRP ${displayMetric(cell.value)} dBm`
        + (cell.variance != null ? `；估计方差 ${formatNumber(cell.variance)}${unitSuffix}` : '；未返回估计方差');
    }
    return `可信度网格 中心 (${formatNumber(x)}, ${formatNumber(y)}) m：估计方差 ${formatNumber(cell.value)}${unitSuffix}`
      + (cell.estimate != null ? `；对应 RSRP 预测 ${displayMetric(cell.estimate)} dBm` : '') + '；越小越可信';
  }
  function selectSurface(next: Surface) {
    setSurface(next); setSelectedKey(null);
  }
  function selectSignalLayer(next: SignalLayer) {
    setSignalLayer(next); setSelectedKey(null);
  }
  const estimateTitle = estimateAvailable ? undefined
    : pending && !spatial ? '空间结果加载中' : spatial?.method === 'grid_mean'
      ? fallbackReasonText(spatial) : '当前窗口未提供覆盖估算';
  const varianceTitle = varianceAvailable ? undefined
    : pending && !spatial ? '空间结果加载中' : spatial?.method === 'kriging'
      ? (spatial.varianceNotice || '当前结果未提供估计方差') : spatial?.method === 'grid_mean'
        ? fallbackReasonText(spatial) : '当前窗口未提供估计可信度';
  let signalNotice: ReactNode = null;
  if (surface === 'signal') {
    if (error) {
      signalNotice = <div className="ain-observation-map-notice" role="alert">空间结果加载失败：{error}。覆盖估算和估计可信度暂不可用。
        <button className="ain-button" type="button" onClick={onRetry}>重试空间结果</button></div>;
    } else if (pending && !spatial) {
      signalNotice = <p className="ain-observation-map-notice" role="status">空间结果加载中，覆盖估算和估计可信度稍后可用…</p>;
    } else if (!spatial) {
      signalNotice = <p className="ain-observation-map-notice" role="status">{spatialNotice || '当前没有可用的空间结果，仅展示实测采样。'}</p>;
    } else if (spatial.method === 'grid_mean') {
      signalNotice = <p className="ain-observation-map-notice" role="status">当前窗口返回采样网格均值，未生成覆盖估算；估计可信度也不可用（{fallbackReasonText(spatial)}）。</p>;
    } else if (!varianceAvailable) {
      signalNotice = <p className="ain-observation-map-notice" role="status">{spatial.varianceNotice || '当前结果未提供估计方差，估计可信度不可用。'}</p>;
    } else if (spatial.varianceNotice && effectiveSignalLayer === 'variance') {
      signalNotice = <p className="ain-observation-map-notice" role="status">{spatial.varianceNotice}</p>;
    } else if (spatialNotice) {
      signalNotice = <p className="ain-observation-map-notice" role="status">{spatialNotice}</p>;
    }
  }
  return <SpatialChart title="网络空间主图" description={description} className="ain-observation-map" footer={<>
    <div className="ain-map-summary" aria-live="polite">
      {selectedCell ? <>
        <span><strong>选中网格</strong> 中心 ({formatNumber(center(selectedCell).x)}, {formatNumber(center(selectedCell).y)}) m</span>
        {selectedCell.kind === 'sampled'
          ? <span>RSRP <strong>{displayMetric(selectedCell.value)} dBm</strong> · 采样 <strong>{selectedCell.count ?? 0}</strong> 条</span>
          : selectedCell.kind === 'estimated' ? <>
            <span>预测 RSRP <strong>{displayMetric(selectedCell.value)} dBm</strong></span>
            <span>估计方差 <strong>{selectedCell.variance != null ? `${formatNumber(selectedCell.variance)}${unitSuffix}` : '—'}</strong></span>
          </> : <>
            <span>估计方差 <strong>{formatNumber(selectedCell.value)}{unitSuffix}</strong></span>
            {selectedCell.estimate != null && <span>对应 RSRP <strong>{displayMetric(selectedCell.estimate)} dBm</strong></span>}
          </>}
        <button type="button" className="ain-map-clear" onClick={() => setSelectedKey(null)}>清除</button>
      </> : surface === 'topology' ? <>
        <span>AP <strong>{apCount}</strong></span><span>UE <strong>{ueCount}</strong></span><span>连接 <strong>{links.length}</strong></span>
      </> : layer === 'sampled' ? <>
        <span>实测网格 <strong>{data.cells.length}</strong></span>
        {data.cells.length > 0 && <span title={`按 RSRP < ${weakThreshold} dBm 统计`}>弱覆盖采样格 <strong>{sampledWeakCount}/{data.cells.length}</strong></span>}
      </> : layer === 'estimated' ? <>
        <span>采样点 <strong>{spatial?.samplePoints ?? 0}</strong></span>
        <span>网格 <strong>{spatial?.gridCount ?? 0}</strong></span>
        {summary?.weakGridCount != null && summary.weakThresholdDbm != null && <span title={`按 RSRP < ${summary.weakThresholdDbm} dBm 统计`}>弱覆盖 <strong>{summary.weakGridCount} 格</strong>{summary.weakGridRatio != null ? ` · ${percentText(summary.weakGridRatio)}` : ''}</span>}
      </> : <>
        <span>采样点 <strong>{spatial?.samplePoints ?? 0}</strong></span>
        <span>网格 <strong>{spatial?.gridCount ?? 0}</strong></span>
        {returnedVarianceCount < (spatial?.gridCount ?? 0) && <span>已返回方差 <strong>{returnedVarianceCount}/{spatial?.gridCount ?? 0}</strong></span>}
      </>}
    </div>
    {(layer === 'sampled' || layer === 'estimated') && <div className="ain-spatial-key">{BANDS.map(band => <span key={band.label}><i style={{ background: band.color }} />{band.label} dBm</span>)}</div>}
    {layer === 'variance' && varianceAvailable && <div className="ain-variance-legend" aria-label={`估计方差范围 ${formatNumber(varianceMin)} 至 ${formatNumber(varianceMax)}${unitSuffix}`}>
      <span>估计方差</span><span>{formatNumber(varianceMin)}</span>
      <i className="ain-variance-scale" style={{ background: `linear-gradient(90deg, ${VARIANCE_COLORS.join(', ')})` }} />
      <span>{formatNumber(varianceMax)}{unitSuffix}</span><span>越小越可信</span>
    </div>}
    <div className="ain-map-footer-line"><span>▲ AP · ● UE · 金色圈为选中对象</span>
      <details className="ain-map-explanation"><summary>图表说明</summary>
        <p>{layer === 'topology' ? '当前只展示网络结构：AP / UE 位置与服务关系，不叠加信号网格。'
          : layer === 'sampled' ? '实测采样只显示有采样的网格；空白表示该位置在本次统计范围内没有采样，不代表没有信号。'
            : layer === 'estimated' ? '覆盖估算由后端空间插值对未采样位置给出预测值，它表示估算，不是实测；空白表示该位置没有返回估算值。'
              : '估计可信度用黄到红表示估计方差，数值越大表示估计越不确定；方差不是信号强度，空白表示该网格未返回方差。'}</p>
        <p>亮线为关联连接。{connectionPeriod === 'window' ? '节点采用窗口平均位置，连线为窗口主服务关系；这是窗口汇总，非某一时刻拓扑。'
          : '节点采用最新帧实际采样位置，连线为同一帧服务关系。'}灰色虚线圈表示缺少当前口径的采样，仅保留最近已知位置，不代表设备离线。背景始终为场景固定范围。</p>
        {surface === 'signal' && spatial && <p>{spatial.method === 'grid_mean'
          ? '当前窗口只返回采样网格均值，因此不提供覆盖估算和估计可信度。'
          : '覆盖估算和估计可信度由同一次后端空间估计生成；未返回有效方差时不会展示可信度图层。'}</p>}
      </details></div>
  </>}>
    <div className="ain-observation-map-controls">
      <div className="ain-layer-nav">
        <div className="ain-observation-tabs ain-layer-primary" role="group" aria-label="主视图">
          <button type="button" aria-pressed={surface === 'topology'} onClick={() => selectSurface('topology')}>网络结构</button>
          <button type="button" aria-pressed={surface === 'signal'} onClick={() => selectSurface('signal')}>信号覆盖</button>
        </div>
        {surface === 'signal' && <div className="ain-observation-tabs ain-layer-secondary" role="group" aria-label="信号图层">
          <button type="button" aria-pressed={effectiveSignalLayer === 'sampled'} onClick={() => selectSignalLayer('sampled')}>实测采样</button>
          <button type="button" aria-pressed={effectiveSignalLayer === 'estimated'} disabled={!estimateAvailable}
            title={estimateTitle} aria-label={`覆盖估算${estimateAvailable ? '' : '（当前窗口不可用）'}`}
            onClick={() => { selectSignalLayer('estimated'); }}>覆盖估算</button>
          <button type="button" aria-pressed={effectiveSignalLayer === 'variance'} disabled={!varianceAvailable}
            title={varianceTitle} aria-label={`估计可信度${varianceAvailable ? '' : '（当前窗口不可用）'}`}
            onClick={() => { selectSignalLayer('variance'); }}>估计可信度</button>
        </div>}
      </div>
      <div className="ain-observation-map-options">
        <label><input type="checkbox" checked={connections} onChange={event => setConnections(event.target.checked)} />显示连接</label>
        <label>连接口径<select value={connectionPeriod} onChange={event => setConnectionPeriod(event.target.value as 'latest' | 'window')}>
          <option value="window">窗口主连接（稳定概览）</option><option value="latest">最新帧连接（实际切换）</option>
        </select></label>
      </div>
    </div>
    {missingNodes > 0 && <p className="ain-observation-map-notice" role="status">{missingNodes} 个 UE 在{connectionPeriod === 'window' ? '本窗口' : '最新帧'}无采样，灰色标记保留最近已知位置；未补造指标或服务连接。</p>}
    {(outsideNodes > 0 || outsideCells > 0) && <p className="ain-observation-map-notice" role="status">{outsideNodes > 0 && `${outsideNodes} 个节点超出场景边界；`}{outsideCells > 0 && `${outsideCells} 个信号网格超出边界并裁剪；`}请核对场景坐标配置，画布不随异常坐标缩放。</p>}
    {signalNotice}
    {projection ? <svg className="ain-spatial-svg" viewBox={SCENE_VIEWBOX} role="group" aria-label="融合位置、连接与信号图层的网络空间图">
      <defs><clipPath id="ain-observation-plot-clip"><rect x={projection.left} y={projection.top} width={projection.width} height={projection.height} /></clipPath></defs>
      <g clipPath="url(#ain-observation-plot-clip)">{cells.map(cell => <rect key={cell.key} className="ain-observation-cell"
        x={projection.x(cell.x)} y={projection.y(cell.y + cell.height)}
        width={projection.x(cell.x + cell.width) - projection.x(cell.x)} height={projection.y(cell.y) - projection.y(cell.y + cell.height)}
        fill={color(cell.value)} opacity={layer === 'sampled' ? 0.68 : layer === 'estimated' ? 0.82 : 0.74}
        stroke={layer === 'sampled' ? '#22364c' : color(cell.value)} strokeWidth={layer === 'sampled' ? 0.4 : 0.55}
        onClick={() => setSelectedKey(cell.key)}><title>{cellTitle(cell)}</title></rect>)}
        {selectedCell && <rect x={projection.x(selectedCell.x)} y={projection.y(selectedCell.y + selectedCell.height)}
          width={projection.x(selectedCell.x + selectedCell.width) - projection.x(selectedCell.x)}
          height={projection.y(selectedCell.y) - projection.y(selectedCell.y + selectedCell.height)}
          fill="none" stroke="#ffbb4a" strokeWidth={1.6} pointerEvents="none" />}
      </g>
      <SceneAxes area={area} projection={projection} />
      {connections && links.map(link => {
        const source = byId.get(link.source), end = byId.get(link.target);
        if (!source || !end || !projection.contains(source) || !projection.contains(end)) return null;
        const active = isRelatedLink(link, target);
        const title = `${link.source} → ${link.target}：RSRP ${displayMetric(link.rsrp)} dBm / SINR ${displayMetric(link.sinr)} dB / 吞吐量 ${displayMetric(link.throughput)} Mbps（${connectionPeriod === 'latest' ? '最新帧' : '窗口均值'}）`;
        return <g key={link.id} className={`ain-observation-link${active ? ' is-related' : ''}`} role="button" tabIndex={0}
          aria-label={`查看连接 ${link.source} → ${link.target}`} aria-pressed={selectedLink?.id === link.id}
          onClick={() => onSelectLink(link)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelectLink(link); } }}>
          <title>{title}</title>
          <line x1={projection.x(source.x)} y1={projection.y(source.y)} x2={projection.x(end.x)} y2={projection.y(end.y)}
            stroke={selectedLink?.id === link.id ? '#ffbb4a' : active ? '#a9eeff' : '#6c8aac'} strokeWidth={active ? 2.4 : 1.2} opacity={active ? 0.95 : 0.3} />
          <line className="ain-observation-link-hit" x1={projection.x(source.x)} y1={projection.y(source.y)} x2={projection.x(end.x)} y2={projection.y(end.y)} />
        </g>;
      })}
      {nodes.filter(node => projection.contains(node)).map(node => <SceneNode key={node.id} node={node} projection={projection}
        selected={target.kind !== 'all' && node.id === target.id} highlighted={target.kind !== 'all' && related.has(node.id)}
        onSelect={item => onSelect({ kind: item.type, id: item.id })} />)}
    </svg> : <p className="ain-spatial-empty">坐标范围无效，无法绘制。</p>}
  </SpatialChart>;
}
