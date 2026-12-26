import "./ReplayControls.css";

/* 提问说明：历史、现存问题、预测三条要点；详细方法与适用边界以「预测预警」弹窗为准。 */
export default function TimeSelectionGuide({ historical }: { historical: boolean }) {
  return <div className="ain-time-guide" aria-label="分析时间选择说明">
    <div className="ain-time-guide-methods">
      <div><strong>历史</strong><p>写“分析 01-01 14:00 到 15:00”，或拖双滑块。</p></div>
      <div><strong>现存问题</strong><p>直接描述当前异常，不触发预测。</p></div>
      <div><strong>预测</strong><p>{historical ? "历史回顾期间不可用。" : "写“预测未来 120 分钟风险”。"}</p></div>
    </div>
  </div>;
}
