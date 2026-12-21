import "./ReplayControls.css";

/* 提问说明：历史、现存问题、预测三条要点；详细方法与适用边界以「预测预警」弹窗为准。 */
export default function TimeSelectionGuide({ historical }: { historical: boolean }) {
  return <div className="ain-time-guide" aria-label="分析时间选择说明">
    <div className="ain-time-guide-methods">
      <div><strong>历史</strong><p>直接写“分析01-01 14:00到15:00”，或在数据区拖双滑块。</p></div>
      <div><strong>现存问题</strong><p>直接写“分析当前网络异常”或“哪个 AP 最需要处理”，会按当前参考范围分析，不打开预测预警。</p></div>
      <div><strong>预测</strong><p>{historical ? "历史回顾期间不提供预测，请先返回当前。" : "直接写“预测未来120分钟风险”，会打开“预测预警”，以当前时刻为基准。"}</p></div>
    </div>
  </div>;
}
