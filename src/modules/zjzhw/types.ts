export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
};

/** 内容视图：sentiment=市场情绪；intraday=上证分时；kline=上证日K；outlook=后市结构/风险 */
export type ViewName = 'sentiment' | 'intraday' | 'kline' | 'outlook';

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

/* ============ 视图数据（views.json） ============ */

/** 情绪指标一行 */
export type SentimentMetric = {
  key: string;
  label: string;
  today: string;
  yesterday: string;
  delta: string;
  eval: string;
  tone: 'good' | 'bad' | 'warn' | 'neutral';
  reveal?: number;
};

export type SentimentData = {
  headline: string;
  metrics: SentimentMetric[];
  summary: string;
  reveals?: number[];
  summaryReveal?: number;
  reveal?: number;
};

export type IntradayPoint = { time: string; price: number };
export type KlineRow = {
  date: string;
  open: number;
  close: number;
  high: number;
  low: number;
  volume: number;
};

export type IndexData = {
  name: string;
  code: string;
  open: number;
  high: number;
  low: number;
  close: number;
  prevClose: number;
  change: number;
  changePct: number;
  bodyLen: number;
  upperLen: number;
  shape: string;
  support: string;
  resistance: string;
  chartIntraday: string;
  chartKline: string;
  intradayReveals?: number[];
  klineReveals?: number[];
  reveal?: number;
};

export type Direction = {
  name: string;
  stocks: string[];
  note: string;
  reveal?: number;
};

export type Risk = {
  title: string;
  desc: string;
  level: 'high' | 'mid' | 'low';
  reveal?: number;
};

export type StrategyItem = {
  label: string;
  text: string;
};

export type Strategy = {
  kind: 'short' | 'mid';
  title: string;
  tagline: string;
  items: StrategyItem[];
  risk: string;
  reveal?: number;
};

export type OutlookData = {
  structure: string;
  /** 收尾「综合总结」横幅文案（按当日结构判断动态生成） */
  summary?: string;
  directions: Direction[];
  strategies?: Strategy[];
  risks: Risk[];
  support: string;
  resistance: string;
  structureReveal?: number;
  shortReveal?: number;
  midReveal?: number;
  riskSummaryReveal?: number;
  reveal?: number;
};

export type ZjData = {
  date: string;
  dateText: string;
  title: string;
  sentiment: SentimentData;
  index: IndexData;
  outlook: OutlookData;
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
  views: ZjData;
  segments: Segment[];
  transitions: Transition[];
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」 */
  showEnding?: boolean;
};
