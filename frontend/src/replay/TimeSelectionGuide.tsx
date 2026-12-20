import "./ReplayControls.css";

/* 提问说明：保留当前、历史、未来三条要点；详细方法与适用边界以「预测预警」弹窗为准。 */
export default function TimeSelectionGuide({ historical }: { historical: boolean }) {
  return <div className="ain-time-guide" aria-label="分析时间选择说明">
    <div className="ain-time-guide-methods">
      <div><strong>分析当前</strong><p>先点“固定当前时刻”再提问，参考范围决定往前看多久。</p></div>
      <div><strong>历史</strong><p>直接写“分析01-01 14:00到15:00”，或在数据区拖双滑块。</p></div>
      <div><strong>未来</strong><p>{historical ? "历史回顾期间不提供预测，请先返回当前。" : "提问未来会打开“预测预警”，以当前时刻为基准。"}</p></div>
    </div>
  </div>;
}
