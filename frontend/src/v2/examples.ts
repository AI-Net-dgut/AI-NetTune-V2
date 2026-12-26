export interface V2Example {
  label: string;
  hint: string;
  question: string;
}

/** 面向现场的提问示例：不写精度、引用编号等验收提示词，让模型自行选择分析路径。 */
export const V2_EXAMPLES: V2Example[] = [
  {
    label: "综合研判",
    hint: "信号指标与故障判断",
    question: "综合分析校园当前网络，说明关键信号指标，并判断是否存在故障。",
  },
  {
    label: "频谱使用",
    hint: "AP-01 频谱占用",
    question: "AP-01 现在的频谱占用和干扰情况怎么样？",
  },
  {
    label: "拓扑连接",
    hint: "AP-01 关联用户",
    question: "AP-01 当前关联了哪些用户？网络连接关系是否正常？",
  },
  {
    label: "信号分布",
    hint: "校园 RSRP 热力分布",
    question: "校园 RSRP 信号在空间上的分布情况如何？",
  },
  {
    label: "弱覆盖核查",
    hint: "AP-01 是否存在弱覆盖",
    question: "核查 AP-01 是否存在弱覆盖，并说明判断依据。",
  },
  {
    label: "时段对比",
    hint: "当前与上一时段吞吐",
    question: "当前整网吞吐量和上一时段相比有什么变化？",
  },
  {
    label: "未来风险",
    hint: "预测未来120分钟风险",
    question: "预测未来120分钟可能出现的网络风险，说明依据并给出预防方案。",
  },
  {
    label: "方案比较",
    hint: "同基线候选方案",
    question: "针对当前异常，比较可行处置方案的效果、风险和适用条件，并给出首选。",
  },
];
