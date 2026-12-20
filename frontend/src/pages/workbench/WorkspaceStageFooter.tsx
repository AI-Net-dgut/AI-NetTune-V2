import type { WorkspaceTab } from './WorkspacePresentationContext';

interface WorkspaceStageFooterProps {
  tab: WorkspaceTab;
  guidance: string;
  onSelectTab: (tab: WorkspaceTab) => void;
  onAsk: () => void;
}

/** 三阶段共用底部操作栏：始终可打开目标页签，未就绪时只用文字引导。 */
export default function WorkspaceStageFooter({ tab, guidance, onSelectTab, onAsk }: WorkspaceStageFooterProps) {
  return <nav className="ain-workspace-stage-footer" aria-label="阶段操作">
    <span className="ain-workspace-stage-guidance" aria-live="polite">{guidance}</span>
    <div className="ain-workspace-stage-actions">
      {tab === 'data' && <button type="button" className="ain-button ain-primary" onClick={onAsk}>前往 AI 提问 →</button>}
      {tab === 'diagnosis' && <button type="button" className="ain-button ain-primary" onClick={() => onSelectTab('plans')}>查看方案效果 →</button>}
      {tab === 'plans' && <>
        <button type="button" className="ain-button" onClick={() => onSelectTab('diagnosis')}>← 返回问题研判</button>
        <button type="button" className="ain-button" onClick={() => onSelectTab('data')}>查看数据展示</button>
      </>}
    </div>
  </nav>;
}
