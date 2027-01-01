export type Cue = {
  text: string;
  raw: string;
  startFrame: number;
  endFrame: number;
};

/** 内容视图：timeaxis=盯盘时间轴；yidong=异动股票；jinji=涨停晋级 */
export type ViewName = 'timeaxis' | 'yidong' | 'jinji';

/** 段内交互 focus：mode=full/zoom/news/close | stats/legend/sort | sector/ladder */
export type Focus = {
  mode: string;
  /** timeaxis: 缩放目标波段 no（如 wave4） */
  zoom?: string;
  /** yidong: 图例筛选（如 concept） */
  legend?: string;
  /** yidong: 排序字段（如 board/percent/amount/turnover） */
  sort?: string;
  [key: string]: string | undefined;
};

export type Segment = {
  index: number;
  kind: string;
  chapter: string;
  title: string;
  part: string;
  narration: string;
  /** 该段展示的视图 */
  view: ViewName;
  /** 该段的交互 focus */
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

/** panmian.json 解析产物（视图数据源） */
export type Panmian = {
  date: string;
  overview: {
    stats: { label: string; today: string; yesterday: string; change: string; eval: string }[];
  };
  indexTech: {
    kline: Record<string, string>;
    points: { pos: string; level: string; meaning: string }[];
    waves: { no: string; time: string; direction: string; range: string; volume: string }[];
    overview: Record<string, string>;
  };
  news: { time: string; title: string; impact: string }[];
  resonance: {
    strong: { name: string; link: string; logic: string; strength: string }[];
    weak: { name: string; link: string; logic: string; strength: string }[];
  };
  sectors: { rank: string; name: string; limitUpCount: string; height: string; rating: string }[];
  ladder: { height: string; count: string; stocks: string; direction: string }[];
  movers: {
    lianban: { name: string; board: string; theme: string; feature: string }[];
    dieting: { name: string; time: string; theme: string; feature: string }[];
    zhaban: { name: string; theme: string; time: string }[];
  };
  cm20: string[];
  risk: { item: string; status: string; level: string }[];
  summary: { chain: string; key: string[] };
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
  panmian: Panmian;
  views: Views;
  segments: Segment[];
  transitions: Transition[];
  lead: number;
  tail: number;
  /** 仅全片最后一个模块为 true：结束后显示「复盘完毕」 */
  showEnding?: boolean;
};

/* ============ 真实界面 1:1 复刻视图数据（views.json） ============ */

export type MonitorEvent = {
  x: number;
  time: string;
  stockName: string;
  clue: string;
  plateName: string;
  code: string;
};

export type MonitorLegend = {
  id: string;
  name: string;
  code: string;
  color: string;
  type: 'line' | 'stock' | 'event';
  eventType: string;
  visible: boolean;
  plate: string | null;
};

/** 盘中消息（panzh.txt「四、盘中新闻」，与 events 异动事件是两套数据） */
export type MonitorNews = {
  time: string;
  title: string;
  /** 精简到约 10 字的卡片标题 */
  short: string;
  impact: string;
  /** 折叠秒：锚定在分时图对应时间位置 */
  x: number;
  inWindow: boolean;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

/** 全天核心逻辑链节点（panzh.txt「五、全天总结 · 核心逻辑链条」按 → 拆分） */
export type MonitorChainNode = {
  /** 提炼标题，如「冲高诱多」 */
  title: string;
  /** 关键数据/内容，如「09:39 摸全天高点 3598.28 点」 */
  detail: string;
  /** 节点原文（可溯源） */
  text: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

/** 消息逻辑复盘段：核心逻辑链链路图 */
export type MonitorLogicData = {
  chain: MonitorChainNode[];
  /** 画面1（盘中新闻）→画面2（链路图）切换点（段内进度 0-1） */
  chainSplit: number;
};

/** 缩放/拖动交互序列关键帧（seg2 指数复盘） */
export type InteractStep = {
  at: number;
  minX: number;
  maxX: number;
  hint: string;
};

/** 指数复盘段：日内波段（panzh.txt「一、上证指数」六段式） */
export type MonitorIndexWave = {
  no: string;
  x0: number;
  x1: number;
  /** 时段文字，如 09:30-09:39 */
  time: string;
  direction: string;
  range: string;
  volume: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退旧硬编码值 */
  reveal?: number;
};

/** 关键点位量能（最高/最低点：该分钟成交额 / 前5分钟均额 / 日内量比） */
export type MonitorIndexKeyPoint = {
  kind: 'high' | 'low';
  x: number;
  time: string;
  level: string;
  minuteVol: string;
  prev5Vol: string;
  volRatio: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退旧硬编码值 */
  reveal?: number;
};

export type MonitorIndexData = {
  waves: MonitorIndexWave[];
  keyPoints: MonitorIndexKeyPoint[];
  shape: { label: string; desc: string; reveal?: number };
};

/** 板块轮动与指数联动（panzh.txt「二、板块轮动与指数联动分析」）强/弱势板块卡 */
export type MonitorSectorCard = {
  name: string;
  link: string;
  logic: string;
  strength: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

export type MonitorResonanceData = {
  strong: MonitorSectorCard[];
  weak: MonitorSectorCard[];
};

/** 板块复盘段：某板块内的一只个股（事件点 + 揭示标记） */
export type MonitorBoardStock = {
  name: string;
  eventType: string;
  time: string;
  x: number;
  /** boards.txt 中被点名（解说词会提到 → 标签位置闪动小三角） */
  hl: boolean;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1） */
  reveal?: number;
};

/** 板块复盘段：一个被解说的概念板块（boards.txt） */
export type MonitorBoard = {
  /** boards.txt 文案里的板块名（人工智能安全） */
  title: string;
  /** 概念板块下拉里的板块名（人工智能） */
  plate: string;
  display: string;
  count: number;
  stocks: MonitorBoardStock[];
  /** 该板块在解说词中被点到的时机（段内进度 0-1，此时下拉切到该板块） */
  start?: number;
  /** 规则一命中标签（涨停最多/涨停≥6/跌停≥3/异动总量最多/昨涨停最多） */
  rules: string[];
  /** 每板块计数：涨停/跌停/炸板家数 */
  counts: { limitUp: number; down: number; broken: number };
  /** 规则二选出的点名个股（含命中原因：一字板/今日最高板/连续跌停…） */
  selected: { name: string; code: string; change: number | null; reasons: string[] }[];
};

export type MonitorData = {
  title: string;
  dateText: string;
  updateTime: string;
  prevClose: number;
  viewport: { minX: number; maxX: number; minY: number; maxY: number };
  indicators: Record<string, string>;
  market: { points: { x: number; change: number }[] };
  events: Record<string, MonitorEvent[]>;
  legend: MonitorLegend[];
  plates: { name: string; count: number }[];
  eventTypes: string[];
  /** 日内波段（折叠秒窗口），用于 zoom 目标 */
  waves: { no: string; x0: number; x1: number }[];
  /** 缩放/拖动交互序列关键帧 */
  interactions: InteractStep[];
  /** 指数复盘段：波段详情 + 关键点位量能 + 形态定性 */
  index: MonitorIndexData;
  /** 共振复盘段：板块轮动与指数联动（强势/弱势板块） */
  resonance: MonitorResonanceData;
  /** 消息逻辑复盘段：全天核心逻辑链链路图 */
  logic: MonitorLogicData;
  /** 板块复盘段：概念板块下拉选中板块后的画面（boards.txt） */
  boards: MonitorBoard[];
};

export type ReviewRow = Record<string, string>;

export type ReviewData = {
  dateText: string;
  limitUp: ReviewRow[];
  broken: ReviewRow[];
  down: ReviewRow[];
  hot: ReviewRow[];
  plateStats: { plateName: string; count: number; plateReason: string }[];
  reasonText: string;
};

export type JinjiStage = {
  stage: string;
  rateText: string;
  rateValue: number;
  stocks: { code: string; name: string; status: string; change: string; changeColor: string }[];
};

/** 连板速览卡单项（连板复盘段：连板家数/连板高度/首板封板率/晋级失败跌停） */
export type JinjiLadderSummaryItem = {
  key: string;
  label: string;
  value: string;
  note: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

/** 连板复盘段：一个晋级阶段行（3进4/2进3/1进2/首板） */
export type JinjiLadderRow = {
  stage: string;
  /** 该阶段「成」家数（各板家数） */
  count: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

/** 连板复盘段：被点名个股（晋级成功 / 晋级未成反遭跌停） */
export type JinjiLadderStock = {
  name: string;
  /** advance=晋级成功；failDown=晋级未成反遭跌停 */
  kind: 'advance' | 'failDown';
  /** 所属晋级阶段（3进4/2进3/1进2） */
  stage: string;
  change?: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1）；缺省回退按序均分 */
  reveal?: number;
};

export type JinjiLadderData = {
  summary: { items: JinjiLadderSummaryItem[] };
  rows: JinjiLadderRow[];
  stocks: JinjiLadderStock[];
};

export type JinjiData = {
  dataDate: string;
  lastUpdate: string;
  stages: JinjiStage[];
  ladder: JinjiLadderData;
};

/** 个股复盘段：按 6 条规则选出的复盘个股（build_movers.py） */
export type MoversReviewItem = {
  rule: number;
  ruleLabel: string;
  code: string;
  name: string;
  board?: string;
  theme?: string;
  note?: string;
  net?: string;
  change?: string;
  days?: number;
  rules?: number[];
  market?: string;
  /** 当日分时 + 近15日K 图（public 相对路径） */
  chart?: string;
  /** 揭示时机（解说词 cue 对齐，段内进度 0-1） */
  reveal?: number | null;
};

export type Views = {
  date: string;
  dateText: string;
  monitor: MonitorData;
  review: ReviewData;
  jinji: JinjiData;
  news: MonitorNews[];
  moversReview?: MoversReviewItem[];
};
