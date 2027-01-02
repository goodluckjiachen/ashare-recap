export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
};

/** 内容视图：overview=龙虎榜总览；rank=净买卖排行；org=机构动向；seat=游资席位；trend=三日趋势 */
export type ViewName = 'overview' | 'rank' | 'org' | 'seat' | 'trend';

/** 段内交互 focus */
export type Focus = {
  mode: string;
  [key: string]: string | undefined;
};

export type Segment = {
  index: number;
  kind: string;
  chapter: string;
  title: string;
  part: string;
  narration: string;
  view: ViewName;
  focus: Focus;
  audioFile: string;
  audioSrc: string;
  voiceStart: number;
  audioFrames: number;
  durationFrames: number;
  cues: Cue[];
};

export type Transition = {
  fromIndex: number;
  toIndex: number;
  holdStart: number;
  scrollStart: number;
  scrollEnd: number;
  settleEnd: number;
  nextStart: number;
};

/* ============ 龙虎榜视图数据（views.json） ============ */

/** 榜单行（净买入/净卖出/机构净买入/机构净卖出共用） */
export type LhbRankRow = {
  rank: number;
  name: string;
  /** 金额文字，如 3.15亿元 / 9922.99万元 */
  net: string;
  /** 金额绝对值（亿元），用于条形宽度归一 */
  netYi: number;
  /** 涨跌幅文字，如 +9.98% */
  change: string;
  /** 涨跌幅数值（%） */
  changePct: number;
  /** 异动原因 / 备注 */
  reason: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

/** 机构动向：机构席位净买入/净卖出行（多一列「备注」） */
export type LhbOrgRow = LhbRankRow;

/** 游资席位：一个活跃营业部及其当日的净买入个股 */
export type LhbSeat = {
  /** 营业部全名 */
  name: string;
  /** 简称（用于卡片标题），如 开源·西安西大街 */
  short: string;
  /** 当日的买入标的（股名 + 净买入额） */
  buys: { stock: string; net: string }[];
  /** 揭示时机（段内进度 0-1） */
  reveal?: number;
};

/** 游资协同作战 / 共振方向：一只标的 + 协同席位列表 */
export type LhbCoop = {
  /** 标的或方向名，如 东方嘉盛 / 网络安全 */
  target: string;
  /** 协同席位（已精简），如 开源证券西安西大街 */
  seats: string[];
  /** 一句说明（可溯源原文提炼） */
  note: string;
  /** 揭示时机（段内进度 0-1） */
  reveal?: number;
};

/** 资金共振方向：方向名 + 代表个股 + 共振表现 */
export type LhbResonance = {
  direction: string;
  stocks: string[];
  note: string;
  reveal?: number;
};

/** 三日趋势对比行（维度 × 三日） */
export type LhbTrendRow = {
  dim: string;
  /** 第一日（前两日） */
  d1: string;
  /** 第二日（前一日） */
  d2: string;
  /** 第三日（当日） */
  d3: string;
  /** 揭示时机（段内进度 0-1） */
  reveal?: number;
};

/** 异动原因统计分类项 */
export type LhbReason = {
  /** 类别名，如 日跌幅偏离值达7%的证券 */
  name: string;
  /** 出现次数 */
  count: number;
  /** 说明 */
  note: string;
  /** 揭示时机（段内进度 0-1） */
  reveal?: number;
};

/** 龙虎榜总览：整体概况四卡 */
export type LhbOverview = {
  /** 市场情绪 */
  sentiment: string;
  /** 资金结构 */
  structure: string;
  /** 主要战场 */
  battlefield: string;
  /** 龙头个股（资金追捧） */
  leaders: string[];
  /** 出逃个股（资金剧烈出逃） */
  exits: string[];
  /** 各块揭示时机（段内进度 0-1）：sentiment/structure/battlefield/leaders/exits */
  reveals?: number[];
  /** 兜底揭示时机 */
  reveal?: number;
};

export type LhbData = {
  date: string;
  dateText: string;
  title: string;
  overview: LhbOverview;
  /** 净买入前十 */
  netBuy: LhbRankRow[];
  /** 净卖出前十 */
  netSell: LhbRankRow[];
  /** 机构净买入前十 */
  orgBuy: LhbOrgRow[];
  /** 机构净卖出前十 */
  orgSell: LhbOrgRow[];
  /** 活跃游资席位 */
  seats: LhbSeat[];
  /** 协同作战 */
  coop: LhbCoop[];
  /** 资金共振方向 */
  resonance: LhbResonance[];
  /** 三日趋势对比 */
  trend: LhbTrendRow[];
  /** 三日趋势表头日期（如 ["12月29日","12月30日","12月31日"]，按源文表格动态） */
  trendDates?: string[];
  /** 异动原因统计分类 */
  reasons: LhbReason[];
};

export type VideoProps = {
  date: string;
  title: string;
  durationInFrames: number;
  fps: number;
  width: number;
  height: number;
  scale: number;
  softwareTop: number;
  views: LhbData;
  segments: Segment[];
  transitions: Transition[];
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」 */
  showEnding?: boolean;
};
