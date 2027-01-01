# -*- coding: utf-8 -*-
"""构建三个真实界面 1:1 复刻视图的数据文件 views.json。

数据源（全部来自原程序项目「stock-merged - Kvideo web」的真实数据，不硬编码、不拉行情）：
  - data/<date>/archive.json ：原程序 monitor/review/jinji 三 tab 的 R2 归档
      * monitor.events/indicators/market
      * review.stocks / review.hot_stocks
      * jinji.stats / jinji.details
  - data/<date>/panmian.json ：结构化盘中表现（仅复用 日内波段 waves 与 盘中新闻 news）
      * news 来自 panzh.txt「四、盘中新闻」——与 monitor.events 是两套数据，勿混用

字段映射与 backend/stock-review/app.go parse* / backend/stock-monitor/app.go 一致：
  - 涨停池：first_limit_up>0 且 last_limit_up>last_break_limit_up
  - 炸板池：first_limit_up>0 且 last_break_limit_up>last_limit_up
  - 跌停池：limit_down_days>0
  - 时间戳：unix 秒（UTC）→ 北京时间（UTC+8）；折叠秒 = fold(unix - b)，b=当日北京 0 点 unix
  - 图例板块：surge_reason.related_plates[0].plate_name（缺省 '其他'；概念下拉过滤 ''/其他/-1/N/A）

指标栏显示格式（excludeST=false，与源程序 formatDisplay 一致）：
  - 涨停 24（24） / 跌停 66（66） / 炸板 15（15）
  - 炸板率 38.46%（38.46%）（limit_up_broken_ratio_no_st 归档缺失，因三池 no_st=total，
    即当日无 ST 股，故两值同用 limit_up_broken_ratio）
"""

import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_DIR, data_dir, normalize_date, setup_stdio, write_json  # noqa: E402
import reveal_triggers as rt  # noqa: E402


# ---------------- 常量（与源程序 StockMonitorTab.vue 一致） ----------------

LUNCH_END = 46800     # 13:00（未折叠秒）
LUNCH_GAP = 5400      # 11:30—13:00 午休 90 分钟
VIEWPORT_MIN_X = 33600  # 09:20
VIEWPORT_MAX_X = 54300 - LUNCH_GAP  # 15:05 折叠 = 48900

# 无效板块名（analyzePlateData 过滤口径）
INVALID_PLATES = {'', '其他', '-1', 'N/A'}

# 不进入板块复盘的板块（规则一选中即排除，画面/解说/reveal 全不含）。
# 「公告」是原因标签非真板块，用户已决定不解说、画面也不出现。
SKIP_PLATES = {'公告'}

EVENT_TYPES = ['全部显示', '板块异动', '个股涨停', '个股跌停', '炸板个股', '翘板个股']
EVENT_COLOR = {
    '市场': '#007bff',
    '板块异动': '#1f77b4',
    '个股涨停': '#e63946',
    '个股跌停': '#2a9d8f',
    '炸板个股': '#ff9f1c',
    '翘板个股': '#7c4dff',
}


# ---------------- 工具函数 ----------------

def fold(sec: int) -> int:
    """未折叠秒 → 折叠秒（11:30—13:00 去掉 5400 秒，与源程序 replayFold 一致）。"""
    return sec - LUNCH_GAP if sec >= LUNCH_END else sec


def beijing_midnight_unix(date: str) -> int:
    """'20261225' → 当日北京 0 点 unix 秒（b：unix → 当日未折叠秒的基准）。"""
    y, m, d = int(date[0:4]), int(date[4:6]), int(date[6:8])
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return int(datetime.datetime(y, m, d, tzinfo=tz).timestamp())


def fold_unix(ts: float, b: int) -> int:
    """unix 秒(UTC) → 折叠秒（源程序 internalTime = rawTime - b，b=当日北京 0 点 unix）。"""
    return fold(int(ts) - b)


def bj_time(ts, b: int) -> str:
    """unix 秒 → 北京时间 HH:MM:SS。"""
    if not ts:
        return ''
    sec = int(ts) - b
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f'{h:02d}:{m:02d}:{s:02d}'


def num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def norm_code(symbol: str) -> str:
    """'002101' → '002101'；'600000.SS' → '600000'。"""
    if not symbol:
        return ''
    return str(symbol).split('.')[0]


def pct2(v: float) -> str:
    """0.10010319 → '10.01%'。"""
    return f'{v * 100:.2f}%'


def circ_yi(v: float) -> str:
    """流通市值（元）→ 'x.xx亿'。"""
    return f'{v / 1e8:.2f}亿'


def seal_ratio_str(stock) -> str:
    """封成比 = 封单额 ÷ 成交额 × 100%（缺失返回 '' → 前端显示 '--'）。"""
    amt = num(stock.get('amount'))
    seal = num(stock.get('seal_amount'))
    if amt <= 0 or seal <= 0:
        return ''
    return f'{seal / amt * 100:.2f}%'


def plate_of(stock) -> str:
    """surge_reason.related_plates[0].plate_name；缺省 '其他'（图例口径）。"""
    sr = stock.get('surge_reason') or {}
    plates = sr.get('related_plates') or []
    if plates:
        name = (plates[0].get('plate_name') or '').strip()
        return name if name else '其他'
    return '其他'


def reason_of(stock) -> str:
    sr = stock.get('surge_reason') or {}
    return (sr.get('stock_reason') or '').strip()


def pool_of(stock) -> str:
    """与源程序分池条件一致：涨停/炸板/跌停/None。"""
    fu = num(stock.get('first_limit_up'))
    lu = num(stock.get('last_limit_up'))
    lb = num(stock.get('last_break_limit_up'))
    if fu > 0 and lu > lb:
        return 'limitUp'
    if fu > 0 and lb > lu:
        return 'broken'
    if num(stock.get('limit_down_days')) > 0:
        return 'down'
    return None


# ---------------- 盘中新闻短标题 ----------------

# 主体识别：新闻机构/公司/市场，优先于机构名
_SUBJECTS = [
    '人民日报', '新华社', '央视新闻', '央行', '财政部', '工信部', '证监会',
    '发改委', '商务部', '上期所', '欧线集运', '台积电', '丰田', '特斯拉',
    '苹果', '英伟达', '华为', '宁德时代',
]
# 关键对象（按优先级，命中即作为卡片关键词）
_KEYS = [
    '出口管制', '全固态电池', '产能利用率', '财政政策', '生产准备',
    '提价', '量产', '大跌', '大涨', '涨', '跌',
]


def short_title(title: str) -> str:
    """把完整新闻标题精简到约 10 字（画面卡片标题，数据驱动）。"""
    t = title.strip().rstrip('。.…')
    if len(t) <= 12:
        return t
    head = next((s for s in _SUBJECTS if s in t), '')
    if not head:
        head = rt.news_trigger_from_title(t)
    kw = next((k for k in _KEYS if k in t), '')
    if kw in ('涨', '跌', '大跌', '大涨'):
        pct = re.search(r'(-?\d+(?:\.\d+)?)%', t)
        if pct:
            kw = kw + pct.group(0)
    if not kw:
        pct = re.search(r'\d+(?:\.\d+)?%', t)
        kw = pct.group(0) if pct else ''
    return (f'{head}:{kw}' if kw else head)[:12]


# ---------------- 视图构建 ----------------

def build_monitor(archive, panmian, date, b, prev_archive=None):
    ind = archive['monitor']['indicators']
    market = archive['monitor']['market']
    events = archive['monitor']['events']

    # ---- 指标栏（excludeST=false：noST（total）） ----
    def fmt_pair(no_st, total):
        return f'{no_st}（{total}）' if total else '--'
    def int_str(v):
        return str(int(num(v))) if num(v) else '--'
    up_ns, up_t = int(num(ind.get('limit_up_count_no_st'))), int(num(ind.get('limit_up_count')))
    dn_ns, dn_t = int(num(ind.get('limit_down_count_no_st'))), int(num(ind.get('limit_down_count')))
    bk_ns, bk_t = int(num(ind.get('limit_up_broken_count_no_st'))), int(num(ind.get('limit_up_broken_count')))
    ratio = num(ind.get('limit_up_broken_ratio'))
    ratio_ns = num(ind.get('limit_up_broken_ratio_no_st'))
    # no_st 比率归档缺失：当日三池 no_st==total（无 ST 股），两值同用 ratio
    if ratio_ns <= 0:
        ratio_ns = ratio
    indicators = {
        'turnover': ind.get('turnover') or '--',
        'turnoverChange': ind.get('turnover_change') or '--',
        'riseCount': int_str(ind.get('rise_count')),
        'fallCount': int_str(ind.get('fall_count')),
        'limitUp': fmt_pair(up_ns, up_t),
        'limitDown': fmt_pair(dn_ns, dn_t),
        'broken': fmt_pair(bk_ns, bk_t),
        'brokenRatio': f'{ratio_ns * 100:.2f}%（{ratio * 100:.2f}%）' if ratio > 0 else '--',
    }

    # ---- 分时线（上证 sse_trend 真实 241 点） ----
    prev_close = num(market['current'].get('change'))  # 昨收 = 3583.72
    lines = market['sse_trend']['candle']['000001.SS']['lines']
    market_points = [{'x': fold_unix(ts, b), 'change': round((px - prev_close) / prev_close * 100, 4)}
                     for ts, px in lines]

    # ---- viewport：X = 09:20—15:05 折叠；Y 按源程序 min/max ± 10% padding ----
    changes = [p['change'] for p in market_points]
    min_c, max_c = min(changes), max(changes)
    pad = (max_c - min_c) * 0.1
    viewport = {
        'minX': VIEWPORT_MIN_X, 'maxX': VIEWPORT_MAX_X,
        'minY': round(min_c - pad, 4), 'maxY': round(max_c + pad, 4),
    }

    # ---- 事件点（四类真实事件 + 空翘板） ----
    ev_map = {
        '板块异动': ('板块异动', '个股板块异动'),
        '个股涨停': ('个股涨停', '个股涨停'),
        '个股跌停': ('个股跌停', '个股跌停'),
        '炸板个股': ('炸板个股', '炸板个股'),
    }
    built = {}
    for etype in ['板块异动', '个股涨停', '个股跌停', '炸板个股']:
        if etype not in events:
            built[etype] = []
            continue
        data = events[etype]
        times = data.get('time') or []
        names = data.get('event') or []
        clues = data.get('clue') or []
        lst = []
        for i, ts in enumerate(times):
            if not isinstance(ts, (int, float)):
                continue
            name = (names[i] if i < len(names) else '') or ''
            name = name.split(',')[0] or name
            clue = clues[i] if i < len(clues) else ''
            lst.append({
                'x': fold_unix(ts, b),
                'time': bj_time(ts, b)[:5],
                'stockName': name,
                'clue': clue,
                'plateName': '',
                'code': '',
            })
        lst.sort(key=lambda e: e['x'])
        built[etype] = lst
    built['翘板个股'] = []

    # ---- 图例：上证 + 板块异动 + 涨停 + 跌停 + 炸板（全部 105 只） ----
    legend = [{
        'id': 'market', 'name': '上证指数', 'code': '000001', 'color': EVENT_COLOR['市场'],
        'type': 'line', 'eventType': 'market', 'visible': True, 'plate': None,
    }]
    for i, e in enumerate(built['板块异动']):
        legend.append({
            'id': f'yd_{i}', 'name': e['stockName'], 'code': '',
            'color': EVENT_COLOR['板块异动'], 'type': 'event',
            'eventType': '板块异动', 'visible': True, 'plate': '板块异动',
        })

    review = archive['review']
    pools = {'个股涨停': [], '个股跌停': [], '炸板个股': []}
    for s in review['stocks']:
        pool = pool_of(s)
        if pool == 'limitUp':
            pools['个股涨停'].append(s)
        elif pool == 'down':
            pools['个股跌停'].append(s)
        elif pool == 'broken':
            pools['炸板个股'].append(s)

    legend_ids = {'个股涨停': 'zt', '个股跌停': 'dt', '炸板个股': 'zb'}
    for etype in ['个股涨停', '个股跌停', '炸板个股']:
        for i, s in enumerate(pools[etype]):
            legend.append({
                'id': f'{legend_ids[etype]}_{i}',
                'name': (s.get('stock_chi_name') or '').replace(' ', ''),
                'code': norm_code(s.get('symbol')),
                'color': EVENT_COLOR[etype], 'type': 'stock',
                'eventType': etype, 'visible': True,
                'plate': plate_of(s),
            })

    # 概念板块下拉：按 有效板块名 合并计数（去重股票名）
    plate_count = {}
    for lg in legend:
        if lg['type'] != 'stock':
            continue
        if lg['plate'] in INVALID_PLATES:
            continue
        plate_count[lg['plate']] = plate_count.get(lg['plate'], 0) + 1
    plates = [{'name': k, 'count': v} for k, v in sorted(plate_count.items(), key=lambda kv: -kv[1])]

    # ---- 日内波段（来自 panzh.txt，用于 zoom 目标 / 交互序列 / 指数复盘） ----
    waves = [{
        'no': w['no'],
        'x0': fold(int(w['time'].split('-')[0].strip().split(':')[0]) * 3600 +
                   int(w['time'].split('-')[0].strip().split(':')[1]) * 60),
        'x1': fold(int(w['time'].split('-')[1].strip().split(':')[0]) * 3600 +
                   int(w['time'].split('-')[1].strip().split(':')[1]) * 60),
        'time': w['time'],
        'direction': w['direction'],
        'range': w['range'],
        'volume': w['volume'],
    } for w in panmian['indexTech']['waves']]

    # ---- 指数复盘段：关键点位量能 + 形态定性（panzh.txt「一、上证指数」） ----
    key_points = []
    for kp in panmian['indexTech'].get('keyPoints', []):
        hh, mm = (kp['time'].split(':') + ['0'])[:2]
        key_points.append({
            'kind': kp['kind'],
            'x': fold(int(hh) * 3600 + int(mm) * 60),
            'time': kp['time'],
            'level': kp['level'],
            'minuteVol': kp['minuteVol'],
            'prev5Vol': kp['prev5Vol'],
            'volRatio': kp['volRatio'],
        })
    shape = panmian['indexTech'].get('shape', {'label': '', 'desc': ''})
    index = {'waves': waves, 'keyPoints': key_points, 'shape': shape}

    # ---- seg2 缩放/拖动交互序列（视口关键帧，progress 驱动） ----
    # 窗口宽度固定 1800 秒：放大/拖动只平移不改变缩放级别，与源程序拖动行为一致。
    interactions = [
        {'at': 0.00, 'minX': VIEWPORT_MIN_X, 'maxX': VIEWPORT_MAX_X, 'hint': ''},
        {'at': 0.20, 'minX': 34200, 'maxX': 36000, 'hint': '滚轮放大 · 聚焦早盘异动'},
        {'at': 0.45, 'minX': 34200, 'maxX': 36000, 'hint': '按住拖动 · 查看右侧异动'},
        {'at': 0.62, 'minX': 38400, 'maxX': 40200, 'hint': ''},
        {'at': 0.82, 'minX': VIEWPORT_MIN_X, 'maxX': VIEWPORT_MAX_X, 'hint': '滚轮缩小 · 回看全天'},
        {'at': 1.00, 'minX': VIEWPORT_MIN_X, 'maxX': VIEWPORT_MAX_X, 'hint': ''},
    ]

    return {
        'title': '大盘走势与异动',
        'dateText': f'{date[:4]}-{date[4:6]}-{date[6:]}',
        'updateTime': bj_time_from_iso(ind.get('timestamp'), date),
        'prevClose': round(prev_close, 2),
        'viewport': viewport,
        'indicators': indicators,
        'market': {'points': market_points},
        'events': built,
        'legend': legend,
        'plates': plates,
        'eventTypes': EVENT_TYPES,
        'waves': waves,
        'interactions': interactions,
        'index': index,
        # 板块轮动与指数联动（panzh.txt「二、板块轮动与指数联动分析」）：强势/弱势板块
        'resonance': panmian.get('resonance', {'strong': [], 'weak': []}),
        # 消息逻辑复盘（panzh.txt「五、全天总结」核心逻辑链条）：链路图节点
        'logic': build_logic(panmian),
        # 板块复盘（boards.txt「第四部分」）：概念板块下拉选中板块后的画面（数据驱动选板块/选个股）
        'boards': build_boards(legend, built, select_boards(archive, prev_archive, b)),
    }


def _chain_display(raw: str) -> tuple[str, str]:
    """链路节点原文 → (标题, 关键数据)：括号外为标题、括号内为数据（无括号则仅标题）。"""
    s = raw.strip().rstrip('。')
    m = re.match(r'^(.*?)[（(]([^（）()]*)[）)]\s*$', s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return s, ''


def build_logic(panmian):
    """全天核心逻辑链（panzh.txt「五、全天总结 · 核心逻辑链条」）→ 链路图节点。

    chain 原文按 '→' 拆分（节点数按当日实际数量，不固定 6 个）；
    title/detail 从节点原文动态提炼，text 保留节点原文（可溯源）。
    reveal/chainSplit 由 build_timeline.py 按 cue 注入。
    """
    chain = (panmian.get('summary') or {}).get('chain') or ''
    nodes = [n.strip() for n in re.split(r'→', chain) if n.strip()]
    out = []
    for raw in nodes:
        title, detail = _chain_display(raw)
        out.append({
            'title': title,
            'detail': detail,
            'text': raw.rstrip('。'),
        })
    return {
        'chain': out,
        # 画面1→画面2 切换点（段内进度 0-1）；build_timeline 按"核心逻辑链"cue 覆盖
        'chainSplit': 0.62,
    }


# ---------------------------------------------------------------------------
# 板块复盘段选板块/选个股（数据驱动，替代写死 BOARD_SECTIONS）
# 规则一（选板块，多条件只算一次）：涨停最多 / 涨停+跌停+炸板最多 / 涨停≥6 / 跌停≥3 / 昨日涨停最多。
# 规则二（板块内点名个股）：竞价一字 / 昨日最高板 / 今日最高板 / 天地·地天 / 连续跌停 / 创科连板。
# ---------------------------------------------------------------------------

# 竞价一字（近似）：首封时间 ≤ 09:31（竞价或开盘秒板）且全天未炸（break_limit_up_times==0）
AUCTION_END_SEC = 9 * 3600 + 31 * 60


def plate_pool_stats(review):
    """每概念板块 {plate: {'limitUp':[s], 'down':[s], 'broken':[s]}}。

    按 plate_of 分组、过滤无效板块名，与概念板块下拉口径一致（涨停/跌停/炸板分池）。
    """
    stats = {}
    for s in review['stocks']:
        plate = plate_of(s)
        if plate in INVALID_PLATES:
            continue
        pool = pool_of(s)
        if pool is None:
            continue
        bucket = stats.setdefault(plate, {'limitUp': [], 'down': [], 'broken': []})
        bucket[pool].append(s)
    return stats


def max_plates(stats, key):
    """满足 key(计数) == 全局最大（>0）的板块列表（规则一.1 / 一.2 / 一.5）。"""
    vals = {p: key(b) for p, b in stats.items()}
    mx = max(vals.values()) if vals else 0
    if mx <= 0:
        return []
    return [p for p, v in vals.items() if v == mx]


def jinji_stages(jinji):
    """archive['jinji']（stats+details）→ 与 build_jinji 相同的 stages 结构（code/name/status/change）。

    供 select_boards 从当日/昨日归档计算最高板个股（build_jinji 的 stages 是另一处构建）。
    """
    stats = jinji.get('stats') or []
    details = jinji.get('details') or {}
    stages = []
    for st in stats:
        stage = st.get('stage')
        stocks = []
        for s in details.get(stage) or []:
            stocks.append({
                'code': norm_code(s.get('code')),
                'name': (s.get('name') or ''),
                'status': s.get('status') or '败',
                'change': s.get('change') or '--',
            })
        stages.append({'stage': stage, 'stocks': stocks})
    return stages


def height_stock_codes(stages):
    """stages → (连板高度, 该高度「成」个股 code 集合)。与 build_ladder 的 height 推导一致。"""
    succ = lambda st: sum(1 for x in st['stocks'] if x['status'] == '成')  # noqa: E731
    height = max([STAGE_BOARDS.get(s['stage'], 0) for s in stages if succ(s) > 0] or [0])
    codes = set()
    for s in stages:
        if STAGE_BOARDS.get(s['stage'], 0) == height:
            for x in s['stocks']:
                if x['status'] == '成' and x.get('code'):
                    codes.add(x['code'])
    return height, codes


def sky_ground(stock):
    """天地板/地天板：一天内 limit_timeline 先后出现 涨停(1) 与 跌停(3)。"""
    tl = (stock.get('limit_timeline') or {}).get('items') or []
    st = [it.get('status') for it in tl]
    if 1 in st and 3 in st:
        return '天地板' if st.index(1) < st.index(3) else '地天板'
    return ''


def is_gem_star_2day(stock):
    """创业板(30x)/科创板(688) 连续 2 天涨停（规则二.6）。"""
    code = norm_code(stock.get('symbol'))
    if not (code.startswith('30') or code.startswith('688')):
        return False
    return int(num(stock.get('limit_up_days'))) >= 2


def stock_reasons(stock, today_codes, prev_codes, b):
    """单只股票在规则二下命中的标签列表（可为多个，去重由调用方处理）。"""
    reasons = []
    code = norm_code(stock.get('symbol'))
    # 二.1 竞价一字（近似）
    fu = num(stock.get('first_limit_up'))
    if fu > 0 and fu <= b + AUCTION_END_SEC and int(num(stock.get('break_limit_up_times'))) == 0:
        reasons.append('一字板')
    # 二.2 昨日市场最高板
    if code and code in prev_codes:
        reasons.append('昨日最高板')
    # 二.3 今日市场最高板
    if code and code in today_codes:
        reasons.append('今日最高板')
    # 二.4 天地板/地天板
    t = sky_ground(stock)
    if t:
        reasons.append(t)
    # 二.5 连续 2 天及以上跌停
    if int(num(stock.get('limit_down_days'))) >= 2:
        reasons.append('连续跌停')
    # 二.6 创业板/科创板连续 2 天涨停
    if is_gem_star_2day(stock):
        reasons.append('创科连板')
    return reasons


def select_board_stocks(plate, review, stages, prev_stages, b):
    """板块内点名个股（规则二.1-6）→ [{name, code, change, reasons}]。"""
    today_h, today_codes = height_stock_codes(stages)
    prev_h, prev_codes = height_stock_codes(prev_stages) if prev_stages else (0, set())
    out = []
    seen = set()
    for s in review['stocks']:
        if plate_of(s) != plate:
            continue
        reasons = stock_reasons(s, today_codes, prev_codes, b)
        if not reasons:
            continue
        name = (s.get('stock_chi_name') or '').replace(' ', '')
        if not name:
            continue
        key = norm_code(s.get('symbol')) or name
        if key in seen:
            continue
        seen.add(key)
        out.append({'name': name, 'code': norm_code(s.get('symbol')),
                    'change': s.get('change_percent'), 'reasons': reasons})
    return out


def select_boards(archive, prev_archive, b):
    """选板块（规则一.1-5，多条件只算一次）→ 每板块 {title, plate, counts, rules, stocks}。

    prev_archive：昨日归档（规则一.5「昨日涨停最多」），无则跳过该规则。
    """
    review = archive['review']
    stats = plate_pool_stats(review)
    stages = jinji_stages(archive['jinji'])
    prev_stages = jinji_stages(prev_archive['jinji']) if prev_archive else None

    chosen = {}
    def add(plates, label):
        for p in plates:
            chosen.setdefault(p, []).append(label)

    # 一.1 涨停家数最多
    add(max_plates(stats, lambda bc: len(bc['limitUp'])), '涨停最多')
    # 一.2 涨停+跌停+炸板数量最多
    add(max_plates(stats, lambda bc: len(bc['limitUp']) + len(bc['down']) + len(bc['broken'])), '异动总量最多')
    # 一.3 涨停 ≥ 6 家
    add([p for p, bc in stats.items() if len(bc['limitUp']) >= 6], '涨停≥6')
    # 一.4 跌停 ≥ 3 家
    add([p for p, bc in stats.items() if len(bc['down']) >= 3], '跌停≥3')
    # 一.5 昨日涨停最多
    if prev_archive:
        prev_stats = plate_pool_stats(prev_archive['review'])
        add(max_plates(prev_stats, lambda bc: len(bc['limitUp'])), '昨涨停最多')

    # 排序：涨停多 → 异动总量多 → 名称
    order = sorted(chosen, key=lambda p: (-len(stats[p]['limitUp']),
                                          -(len(stats[p]['limitUp']) + len(stats[p]['down']) + len(stats[p]['broken'])),
                                          p))
    out = []
    for p in order:
        if p in SKIP_PLATES:
            continue
        bucket = stats[p]
        out.append({
            'title': p,
            'plate': p,
            'counts': {'limitUp': len(bucket['limitUp']), 'down': len(bucket['down']), 'broken': len(bucket['broken'])},
            'rules': chosen[p],
            'stocks': select_board_stocks(p, review, stages, prev_stages, b),
        })
    return out


def build_boards(legend, built, board_sections):
    """板块复盘段：数据驱动选出的板块 → 板块内个股事件点。

    板块→个股：legend 中 type=='stock' 且 plate==板块名（events 无 plateName，
    只能经 legend 关联）；个股→时间：按 (stockName, eventType) 匹配 built 事件点。
    hl=select_boards 选出的点名个股（规则二，解说词会提到 → 标签位置闪动小三角）。
    start/reveal 由 build_timeline.py 按解说词 cue 注入。
    """
    ev_map = {}
    for etype, lst in built.items():
        for e in lst:
            ev_map[(e['stockName'], etype)] = e
    boards = []
    for bs in board_sections:
        title, plate = bs['title'], bs['plate']
        hl = {x['name'] for x in bs['stocks']}
        stocks = []
        for lg in legend:
            if lg['type'] != 'stock' or lg.get('plate') != plate:
                continue
            ev = ev_map.get((lg['name'], lg['eventType']))
            if not ev:
                continue
            stocks.append({
                'name': lg['name'],
                'eventType': lg['eventType'],
                'time': ev['time'],
                'x': ev['x'],
                'hl': lg['name'] in hl,
            })
        stocks.sort(key=lambda s: s['x'])
        boards.append({
            'title': title,
            'plate': plate,
            'display': plate,
            'count': len(stocks),
            'stocks': stocks,
            'counts': bs['counts'],
            'rules': bs['rules'],
            'selected': bs['stocks'],
        })
    return boards


def bj_time_from_iso(iso, date) -> str:
    """'2026-12-25T07:01:00.588Z' → '15:01:00'（北京时间）。"""
    if not iso:
        return '--:--:--'
    try:
        dt = datetime.datetime.fromisoformat(iso.replace('Z', '+00:00'))
        dt = dt.astimezone(datetime.timezone(datetime.timedelta(hours=8)))
        return dt.strftime('%H:%M:%S')
    except ValueError:
        return '--:--:--'


def build_review(archive, date, b):
    review = archive['review']
    limit_up, broken, down = [], [], []
    # 概念图例（涨停 tab 口径，与源程序 parseLimitUpStocks 一致）：
    # 仅统计涨停池、过滤无效板块名；plateReason 取该板块首个非空 plate_reason
    plate_map = {}

    for s in review['stocks']:
        pool = pool_of(s)
        name = (s.get('stock_chi_name') or '').replace(' ', '')
        if not name:
            continue
        plate, reason = plate_of(s), reason_of(s)
        common = {
            'code': norm_code(s.get('symbol')),
            'name': name,
            'plateName': plate,
            'analysis': reason,
        }
        if pool == 'limitUp':
            limit_up.append({
                **common,
                'continuous': str(int(num(s.get('limit_up_days')))),
                'sealed': bj_time(num(s.get('last_limit_up')), b) or '--',
                'firstSeal': bj_time(num(s.get('first_limit_up')), b) or '--',
                'price': f'{num(s.get("price")):.2f}',
                'changePercent': pct2(num(s.get('change_percent'))),
                'turnoverRatio': pct2(num(s.get('turnover_ratio'))),
                'circMarketCap': circ_yi(num(s.get('non_restricted_capital'))),
                'sealRatio': seal_ratio_str(s) or '--',
            })
            if plate not in INVALID_PLATES:
                sr = s.get('surge_reason') or {}
                rp = sr.get('related_plates') or []
                pr = (rp[0].get('plate_reason') or '').strip() if rp else ''
                st = plate_map.get(plate)
                if st is None:
                    plate_map[plate] = {'plateName': plate, 'count': 1, 'plateReason': pr}
                else:
                    st['count'] += 1
                    if not st['plateReason'] and pr:
                        st['plateReason'] = pr
        elif pool == 'broken':
            broken.append({
                **common,
                'lastBroken': bj_time(num(s.get('last_break_limit_up')), b) or '--',
                'firstSeal': bj_time(num(s.get('first_limit_up')), b) or '--',
                'currentPrice': f'{num(s.get("price")):.2f}',
                'changePercent': pct2(num(s.get('change_percent'))),
                'turnoverRatio': pct2(num(s.get('turnover_ratio'))),
            })
        elif pool == 'down':
            down.append({
                **common,
                'firstLimitDown': bj_time(num(s.get('first_limit_down')), b) or '--',
                'lastLimitDown': bj_time(num(s.get('last_limit_down')), b) or '--',
                'latestPrice': f'{num(s.get("price")):.2f}',
                'changePercent': pct2(num(s.get('change_percent'))),
                'turnoverRatio': pct2(num(s.get('turnover_ratio'))),
                'circMarketCap': circ_yi(num(s.get('non_restricted_capital'))),
            })

    # 人气热榜（review.hot_stocks 15 条真实数据）
    hot = [{
        'order': str(h.get('order', i + 1)),
        'code': norm_code(h.get('code')),
        'name': (h.get('name') or ''),
        'risePercent': h.get('rise_percent') or '--',
        'conceptTag': h.get('concept_tag') or '',
        'popularityTag': h.get('popularity_tag') or '',
    } for i, h in enumerate(review.get('hot_stocks') or [])]

    # 概念图例：按数量降序（仅涨停池口径）
    plateStats = sorted(plate_map.values(), key=lambda x: -x['count'])

    return {
        'dateText': f'{date[:4]}-{date[4:6]}-{date[6:]}',
        'limitUp': limit_up, 'broken': broken, 'down': down, 'hot': hot,
        'plateStats': plateStats,
        # 源程序默认底部说明文字；点击行/图例后才变为【名称】说明
        'reasonText': '单击股票或图例查看详细说明',
    }


# 连板复盘段（shpan.txt「四、连板股表现分析」）：晋级阶段名 → 对应板数。
# 「连板家数」= 3进4/2进3/1进2 三阶段「成」之和（不含首板：首板为涨停非连板）。
STAGE_BOARDS = {'3进4': 4, '2进3': 3, '1进2': 2, '首板': 1}


def ladder_prev_count(panmian):
    """昨日连板家数 = panmian.overview.stats「连板家数」行的 yesterday（可溯源，不硬编码）。

    panmian.json 由 extract_panmian.py 从 shpan.txt「一、市场整体情绪判断」表格解析，
    数据源原文为「连板家数 今7/昨8/-1」；缺行即抛错，避免静默用错默认值。
    """
    stats = (panmian.get('overview') or {}).get('stats') or []
    for row in stats:
        if (row.get('label') or '').strip() == '连板家数':
            try:
                return int(str(row.get('yesterday')).strip())
            except (TypeError, ValueError):
                break
    raise ValueError('panmian.overview.stats 缺少「连板家数」行，无法计算较昨日连板家数')


def build_ladder(stages, panmian):
    """连板复盘段（shpan.txt「四、连板股表现分析」+ 晋级标签源数据）→
    连板速览卡 + 各板行 + 被点名个股（晋级成功 / 晋级未成反遭跌停）。

    全部从 jinji.stages 推导（不硬编码）：
      - 连板家数   = 3进4/2进3/1进2 三阶段「成」之和（不含首板）
      - 连板高度   = 最高有「成」的晋级阶段对应板数（数据推导）
      - 首板封板率 = 首板阶段 rateText
      - 各板家数   = 每阶段「成」的个股数
      - 较昨日连板家数 = panmian.overview.stats「连板家数」行 yesterday（数据推导）
      - 晋级未成反遭跌停 = 1进2 池 status=='败' 且 change≤-9.9% 的个股
        （全为机器人/机器人概念/电子皮肤方向，机器人链条）
    reveal 由 build_timeline.py 按解说词 cue 注入（此处留 None）。
    """
    prev_count = ladder_prev_count(panmian)

    def pct_of(v):
        try:
            return float(str(v).replace('%', ''))
        except (TypeError, ValueError):
            return 0.0

    def succ_cnt(s):
        return sum(1 for x in s['stocks'] if x['status'] == '成')

    # 连板高度 = 最高有「成」的晋级阶段对应板数
    height = max([STAGE_BOARDS.get(s['stage'], 0) for s in stages
                  if succ_cnt(s) > 0] or [0])

    # 各板行（按表内顺序）：stage + 该阶段「成」家数
    rows = [{'stage': s['stage'], 'count': str(succ_cnt(s))} for s in stages]

    # 晋级未成反遭跌停（1进2 池 败 且 跌停）
    s12 = next((s for s in stages if s['stage'] == '1进2'), None)
    fail_down = [x for x in (s12 or {}).get('stocks', [])
                 if x['status'] == '败' and pct_of(x.get('change')) <= -9.9]

    # 被点名个股：晋级成功（3进4/2进3/1进2 三阶段「成」，即解说逐一点名的连板股；
    # 首板 17 家「成」不逐只高亮——解说只说到「首板封板率59%」，整行高亮即可）
    # + 晋级失败跌停（1进2 池）。
    stocks = []
    for s in stages:
        if STAGE_BOARDS.get(s['stage'], 0) < 2:
            continue
        for x in s['stocks']:
            if x['status'] == '成':
                stocks.append({'name': x['name'], 'kind': 'advance',
                               'stage': s['stage'], 'change': x.get('change')})
    for x in fail_down:
        stocks.append({'name': x['name'], 'kind': 'failDown',
                       'stage': '1进2', 'change': x.get('change')})

    # 连板家数 = 3进4/2进3/1进2 三阶段「成」之和
    streak = sum(int(r['count']) for r in rows
                 if STAGE_BOARDS.get(r['stage'], 0) >= 2)
    diff = streak - prev_count
    first = next((s for s in stages if s['stage'] == '首板'), None)
    first_rate = (first or {}).get('rateText') or '--'
    height_lead = next((x['name'] for s in stages if succ_cnt(s) > 0
                        for x in s['stocks'] if x['status'] == '成'
                        and STAGE_BOARDS.get(s['stage']) == height), '')
    fail_cnt = len(fail_down)

    return {
        'summary': {
            # 连板速览卡：逐项揭示（reveal 由 build_timeline 注入）
            'items': [
                {'key': 'streak', 'label': '连板家数', 'value': f'{streak}家',
                 'note': f'昨{prev_count}家 {diff:+d}', 'reveal': None},
                {'key': 'height', 'label': '连板高度', 'value': f'{height}板',
                 'note': height_lead, 'reveal': None},
                {'key': 'sealRate', 'label': '首板封板率', 'value': first_rate,
                 'note': '', 'reveal': None},
                {'key': 'failDown', 'label': '晋级失败跌停', 'value': f'{fail_cnt}家',
                 'note': '机器人链条', 'reveal': None},
            ],
        },
        'rows': rows,
        'stocks': stocks,
    }


def build_jinji(archive, panmian, date):
    jinji = archive['jinji']
    stats = jinji.get('stats') or []
    details = jinji.get('details') or {}

    # 状态排序：成(1) / 炸(2) / 败(3)
    status_rank = {'成': 1, '炸': 2, '败': 3}

    stages = []
    for st in stats:
        stage = st.get('stage')
        total = num(st.get('total_count'))
        succ = num(st.get('success_count'))
        stocks = []
        for s in details.get(stage) or []:
            status = s.get('status') or '败'
            stocks.append({
                'code': norm_code(s.get('code')),
                'name': (s.get('name') or ''),
                'status': status,
                'change': s.get('change') or '--',
                'changeColor': s.get('change_color') or '',
                'concept': s.get('concept') or '',
                '_rank': status_rank.get(status, 3),
            })
        stocks.sort(key=lambda x: x['_rank'])
        stages.append({
            'stage': stage,
            'rateText': st.get('success_rate') or '--',
            'rateValue': round(succ / total, 4) if total else 0,
            'stocks': stocks,
        })

    return {
        'dataDate': f'{date[:4]}-{date[4:6]}-{date[6:]}',
        'lastUpdate': '更新: 15:01:00',
        'stages': stages,
        # 连板复盘段：连板速览卡 + 各板行 + 被点名个股（shpan.txt「四、连板股表现分析」）
        'ladder': build_ladder(stages, panmian),
    }


def build_news(panmian, b, date):
    """盘中消息（panzh.txt「四、盘中新闻」）→ 锚定到上证分时图对应时间位置。

    与 monitor.events（异动事件）是两套数据，互不混用。
    """
    out = []
    for n in panmian['news']:
        t = n['time']
        hh, mm = t.split(':')
        x = fold(int(hh) * 3600 + int(mm) * 60)
        out.append({
            'time': t,
            'title': n['title'],
            'short': short_title(n['title']),
            'trigger': rt.news_trigger_from_title(n['title']),
            'impact': n.get('impact', ''),
            'x': x,
            'inWindow': VIEWPORT_MIN_X <= x <= VIEWPORT_MAX_X,
        })
    return out


def load_prev_archive(date: str):
    """最近一个早于 date 且已归档的 archive.json（规则一.5「昨日涨停最多」用）。

    无则返回 None（跳过规则一.5）。升序扫描 data/ 下 8 位日期目录，命中的是最近一个。
    """
    prev = None
    for p in sorted(DATA_DIR.iterdir()):
        if not p.is_dir() or len(p.name) != 8:
            continue
        if p.name >= date:
            continue
        f = p / 'archive.json'
        if f.exists():
            prev = f
    if prev is not None:
        print(f'[views] 昨日归档 {prev}（规则一.5 昨日涨停最多板块）')
        return json.load(open(prev, encoding='utf-8'))
    print('[views] 无昨日归档，规则一.5（昨日涨停最多板块）跳过')
    return None


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    archive = json.load(open(d / 'archive.json', encoding='utf-8'))
    panmian = json.load(open(d / 'panmian.json', encoding='utf-8'))
    b = beijing_midnight_unix(date)
    prev_archive = load_prev_archive(date)

    views = {
        'date': date,
        'dateText': f'{date[:4]}-{date[4:6]}-{date[6:]}',
        'monitor': build_monitor(archive, panmian, date, b, prev_archive),
        'review': build_review(archive, date, b),
        'jinji': build_jinji(archive, panmian, date),
        'news': build_news(panmian, b, date),
    }
    out = d / 'views.json'
    write_json(out, views)
    v = views
    print(f'[views] 写出 {out}')
    print(f'  指标: 涨{len(v["review"]["limitUp"])} 炸{len(v["review"]["broken"])} '
          f'跌{len(v["review"]["down"])} 热{v["review"]["hot"] and len(v["review"]["hot"]) or 0}')
    print(f'  图例: {len(v["monitor"]["legend"])} 项 / 事件: '
          f'{sum(len(x) for x in v["monitor"]["events"].values())} 点')
    print(f'  晋级: ' + ' | '.join(f'{s["stage"]} {s["rateText"]}({len(s["stocks"])})'
                                   for s in v['jinji']['stages']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
