# -*- coding: utf-8 -*-
"""为盘面复盘生成口语化解说词（6 个复盘部分），含视图 focus 与硬约束校验。

段定义（固定，第一部分直接指数复盘）：
  指数复盘 → 共振复盘 → 消息逻辑复盘 → 板块复盘 → 连板复盘 → 个股复盘。
每段 source 从 盘中表现(panzh.txt) / 收盘分析(shpan.txt) 对应章节抽取，
narration 只能使用该 source 的数字与事实（check_numbers 逐字校验）。
各段必须按顺序包含「画面揭示触发词」（must），保证 build_timeline 的 cue 对齐。
板块复盘段最终由 build_sector_script.py 数据驱动生成（选板块/选个股），此处也会用其确定性结果覆盖。

用法: python scripts/generate_script.py --date 20261225 [--force]
"""
from __future__ import annotations

import argparse
import copy
import json
import re

from common import agnes_chat, cfg, data_dir, extract_json_object, normalize_date, read_json, setup_stdio, write_json
import reveal_triggers as rt

ADVICE_WORDS = [
    "建议买入", "建议卖出", "建议关注", "建议加仓", "建议减仓", "建议持有", "建议配置",
    "推荐", "回避", "半仓", "满仓", "空仓", "加仓", "减仓", "止盈", "止损", "建仓",
    "抄底", "梭哈", "目标价", "买入", "卖出", "仓位",
    "值得关注", "可以关注", "值得买入", "值得持有",
]
# 不允许报点位的指数（只能方向词）
FORBIDDEN_INDEX = ["深证成指", "创业板指", "科创50", "北证50", "道指", "纳指", "标普500", "恒生", "日经225", "KOSPI"]
# 前瞻性/预测词：只描述当天已发生的事，不给行情方向
FORECAST_WORDS = [
    "继续下探", "继续上行", "继续走低", "或将", "大概率", "明日", "次日", "下周",
    "预计", "预计将", "有望", "或将延续",
]
# 语气词（全片禁用，用户要求去掉所有语气词）：确定性兜底清洗 + 校验。
TONE_WORDS = set("哈呢哦吧啊嘛哟咯耶哇呐咧嘞喽呀喔唉哎嗯唔呃呗啦诶")
TONE_PROTECT = (
    "哈药股份", "哈三联", "哈尔斯", "哈投股份", "哈森股份", "哈焊华通",
    "哈空调", "哈铁科技", "广哈通信", "哈尔滨", "哈工大", "哈啰",
    "酒吧", "网吧", "水吧", "茶吧", "吧台", "吧嗒", "呢绒", "呢子", "毛呢", "呢喃",
    "咯血", "咯吱", "咧嘴", "啦啦队", "哗啦", "哇啦",
)
_TONE_RE = re.compile("[" + "".join(sorted(TONE_WORDS)) + "]+")
_TONE_PROTECT_RE = re.compile("|".join(re.escape(w) for w in sorted(TONE_PROTECT, key=len, reverse=True)))
_TONE_PH_RE = re.compile(r"\x00(\d+)\x00")


def strip_tone_words(text: str) -> str:
    """确定性删除语气词，并清理删除后产生的悬空/重复标点（保护专名）。"""
    if not isinstance(text, str) or not text:
        return text or ""
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _TONE_PROTECT_RE.sub(_prot, text)
    out = _TONE_RE.sub("", masked)
    if out == masked:
        return text
    out = re.sub(r"([，、；：])\1+", r"\1", out)
    out = re.sub(r"([。！？])\1+", r"\1", out)
    out = re.sub(r"[，、；：]+(?=[。；！？])", "", out)
    out = re.sub(r"(^|(?<=[。！？；：\n]))[，、；：]+", "", out)
    out = re.sub(r"[，、；：]+$", "", out)
    return _TONE_PH_RE.sub(lambda m: saved[int(m.group(1))], out)


def find_tone_words(text: str) -> list[str]:
    if not isinstance(text, str) or not text:
        return []
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _TONE_PROTECT_RE.sub(_prot, text)
    return [ch for ch in masked if ch in TONE_WORDS]


# 每段：kind/title/view/focus/素材/字数范围/百分比上限/内容提示/must（画面揭示触发词，按顺序）。
SECTIONS_DEF = [
    {
        "kind": "index", "title": "指数复盘", "view": "timeaxis", "focus": {"mode": "index"},
        "src": [("p", 1)], "min_len": 60, "max_len": 180, "max_pct": 1,
        "hint": (
            "第一部分·指数复盘。素材只用 panzh.txt「一、上证指数日内波段与形态分析」。"
            "按时间顺序讲：开盘价、早盘冲高到全天最高点、随后单边下杀、弱势横盘、午后震荡下探、"
            "砸出全天最低点、宽基ETF托盘反抽、尾盘跟风不足回落，最后报收盘点位3557.74与涨跌幅；"
            "关键点位量能要报最高点与最低点的量比（可带该分钟成交额）；最后说上证指数的形态定性。"
            "必须依次出现这些触发词：开盘、最高、下杀、横盘、下探、最低、托盘、回落、形态定性。"
            "不要讲个股，不要提深证成指/创业板指/科创50等其它指数，不要讲龙虎榜、涨停跌停家数、压力位支撑位。"
        ),
        "must": ["开盘", "最高", "下杀", "横盘", "下探", "最低", "托盘", "回落", "形态定性"],
        "must_re": [r"收[^\d]{0,4}3557\.74"],
    },
    {
        "kind": "resonance", "title": "共振复盘", "view": "timeaxis", "focus": {"mode": "resonance"},
        "src": [("p", 2)], "min_len": 60, "max_len": 220, "max_pct": 1,
        "hint": (
            "第二部分·共振复盘。素材为 panzh.txt「二、板块轮动与指数联动分析」。"
            "只讲强势板块（稀土永磁、电池、大金融）与弱势板块（机器人、半导体、AI应用、房地产）和指数的联动对比。"
            "必须提炼精简：不要照念素材原文，不要罗列素材里的个股名单，每个板块一句话说清联动方向和原因即可。"
            "必须依次出现这些触发词：稀土永磁、电池、大金融、机器人、半导体、AI应用、房地产。"
            "不要讲日内波段时间点。"
        ),
        "must": ["稀土永磁", "电池", "大金融", "机器人", "半导体", "AI应用", "房地产"],
    },
    {
        "kind": "news", "title": "消息逻辑复盘", "view": "timeaxis", "focus": {"mode": "logic"},
        "src": [("p", 4), ("p", 5)], "min_len": 80, "max_len": 280, "max_pct": 3,
        "hint": (
            "第三部分·消息逻辑复盘。素材为 panzh.txt「四、盘中新闻」和「五、全天总结」。"
            "先用口语报时按时间顺序播报 5 条盘中新闻，每条必须包含：时间 + 主体 + 新闻要点 + 对市场的影响"
            "（人民日报→科技硬件获利回吐压力；台积电→A股芯片跟涨乏力；丰田→固态电池/电池链逆势走强；"
            "财政部→大金融高股息红利托底；欧线集运→航运周期情绪承压），影响用简短口语说，不要照念原文。"
            "必须依次出现：人民日报、台积电、丰田、财政部、欧线集运；"
            "然后说一句“核心逻辑链”，按链路顺序讲 6 个节点：冲高诱多、高位获利盘抛售、地产科技链杀跌、"
            "指数加速探底、宽基ETF爆量接盘、尾盘跟风不足回落。"
            "必须依次出现这些触发词：人民日报、台积电、丰田、财政部、欧线集运、核心逻辑链、"
            "冲高诱多、获利盘、杀跌、探底、宽基、回落。"
            "新闻里的百分比最多念 3 个（如 97%、7%），不要念 5%-10% 这种区间。不要讲个股涨停跌停细节。"
        ),
        "must": ["人民日报", "台积电", "丰田", "财政部", "欧线集运", "核心逻辑链",
                 "冲高诱多", "获利盘", "杀跌", "探底", "宽基", "回落"],
        "must_re": [
            r"人民日报[^。]{0,40}(?:获利回吐|自主可控|科技硬件|科技股|压力)",
            r"台积电[^。]{0,40}(?:跟涨乏力|芯片|半导体|算力)",
            r"丰田[^。]{0,40}(?:固态电池|电池链|电池)",
            r"财政部[^。]{0,40}(?:红利|大金融|蓝筹|托底|高股息)",
            r"欧线集运[^。]{0,40}(?:航运|周期|承压)",
        ],
    },
    {
        "kind": "sector", "title": "板块复盘", "view": "timeaxis", "focus": {"mode": "board"},
        "src": [("s", 3)], "min_len": 60, "max_len": 500, "max_pct": 0,
        "hint": (
            "第四部分·板块复盘。最终由数据脚本 build_sector_script 按规则一/规则二数据驱动生成"
            "（选板块、选点名个股），此处写简短概述即可，后续会被覆盖。"
            "可提板块名与代表个股名，不念个股涨跌幅百分比，不提投资建议。"
        ),
        "must": [],
    },
    {
        "kind": "ladder", "title": "连板复盘", "view": "jinji", "focus": {"mode": "ladder"},
        "src": [("s", 4)], "min_len": 80, "max_len": 300, "max_pct": 1,
        "hint": (
            "第五部分·连板复盘。素材为 shpan.txt「四、连板股表现分析」+ 涨停晋级标签源数据（见素材末尾）。"
            "必须按顺序讲到：连板家数*家、较昨日减少/增加*家、连板高度*板、各板家数（四板*家、三板*家、二板*家、首板*家）、"
            "首板封板率*%（必须照抄素材数字并带百分号，例如首板封板率59%）、晋级未成反遭跌停*家，"
            "并把晋级未成反遭跌停的个股逐只点名播报。"
            "必须依次出现这些触发词：连板家数、连板高度、四板、三板、二板、首板、首板封板率、跌停、"
            "首开股份、奋达科技、凯迪股份、香山股份、中重科技。"
            "可提晋级成功个股名，但不念任何个股涨跌幅百分比。"
        ),
        "must": ["连板家数", "连板高度", "四板", "三板", "二板", "首板", "首板封板率", "跌停",
                 "首开股份", "奋达科技", "凯迪股份", "香山股份", "中重科技"],
        "must_re": [
            r"连板家数\d+家",
            r"较昨日(?:减少|增加)\d+家",
            r"连板高度[^\d]{0,6}\d+板",
            r"首板封板率\d+%",
            r"跌停[^0-9]{0,6}\d+[家只]",
        ],
    },
    {
        "kind": "movers", "title": "个股复盘", "view": "yidong", "focus": {"mode": "sort", "sort": "board"},
        "src": [("p", 3)], "min_len": 60, "max_len": 160, "max_pct": 0,
        "hint": "讲异动个股：连板/跌停/20cm/炸板个股及所属方向，可提名字与方向词，不念个股涨跌幅百分比。",
        "must": [],
    },
]

CN_NUM = "一二三四五六七八九十"
_STAGE_CN = {"3进4": "四板", "2进3": "三板", "1进2": "二板", "首板": "首板"}


def dynamic_sections(date: str) -> list[dict]:
    """按当日 views.json 数据动态生成各段 must/hint（通用任意交易日，不写死日期/板块/新闻/个股）。"""
    defs = copy.deepcopy(SECTIONS_DEF)
    by_kind = {s["kind"]: s for s in defs}
    views = read_json(data_dir(date) / "views.json") or {}

    # 指数复盘：波段（按时间）+ 关键点位（最高/最低）+ 形态定性
    idx_tr = rt.index_triggers(views)
    if idx_tr:
        by_kind["index"]["must"] = idx_tr
        by_kind["index"]["must_re"] = [r"收[^\d]{0,6}\d+\.\d+"]
        by_kind["index"]["hint"] = (
            "第一部分·指数复盘。素材只用 panzh.txt「一、上证指数日内波段与形态分析」。"
            "按时间顺序讲：开盘价、各波段方向与起止点位、关键点位（最高/最低及量比）、收盘点位与涨跌幅，最后说形态定性。"
            f"必须依次出现这些触发词：{'、'.join(idx_tr)}。"
            "不要讲个股，不要提深证成指/创业板指/科创50等其它指数，不要讲龙虎榜、涨停跌停家数、压力位支撑位。"
        )

    # 共振复盘：强势/弱势板块名
    res_tr = rt.resonance_triggers(views)
    if res_tr:
        res = ((views.get("monitor") or {}).get("resonance") or {})
        strong = [rt.trigger_display(rt.resonance_spec(x.get("name", ""))) for x in (res.get("strong") or []) if x.get("name")]
        weak = [rt.trigger_display(rt.resonance_spec(x.get("name", ""))) for x in (res.get("weak") or []) if x.get("name")]
        by_kind["resonance"]["must"] = res_tr
        by_kind["resonance"]["hint"] = (
            "第二部分·共振复盘。素材为 panzh.txt「二、板块轮动与指数联动分析」。"
            f"只讲强势板块（{'、'.join(strong)}）与弱势板块（{'、'.join(weak)}）和指数的联动对比。"
            "必须提炼精简：不要照念素材原文，不要罗列素材里的个股名单，每个板块一句话说清联动方向和原因即可。"
            f"必须依次出现这些触发词：{'、'.join(rt.trigger_display(t) for t in res_tr)}。不要讲日内波段时间点。"
        )

    # 消息逻辑复盘：当日新闻主体 + 核心逻辑链 + 各链路节点标题
    logic_order = rt.build_logic_order(views)
    news_tr = [t for k, _, t in logic_order if k == "news"]
    chain_tr = [t for k, _, t in logic_order if k == "chain"]
    if news_tr:
        by_kind["news"]["must"] = news_tr + ["核心逻辑链"] + chain_tr
        by_kind["news"]["must_re"] = []
        by_kind["news"]["hint"] = (
            "第三部分·消息逻辑复盘。素材为 panzh.txt「四、盘中新闻」和「五、全天总结」。"
            f"先用口语报时按时间顺序播报 {len(news_tr)} 条盘中新闻，每条必须包含：时间 + 主体 + 新闻要点 + 对市场的影响，影响用简短口语说，不要照念原文。"
            f"必须依次出现这些新闻主体触发词：{'、'.join(news_tr)}；然后说一句“核心逻辑链”，按链路顺序讲 {len(chain_tr)} 个节点，"
            f"必须依次出现这些节点触发词：{'、'.join(chain_tr)}。"
            "新闻里的百分比最多念 3 个，不要念区间。不要讲个股涨停跌停细节。"
        )

    # 连板复盘：连板家数/连板高度/各板家数/首板封板率/跌停/晋级失败跌停个股
    lad_tr = rt.ladder_triggers(views)
    if lad_tr:
        ladder = ((views.get("jinji") or {}).get("ladder") or {})
        row_labels = [rt.stage_board_label(str(r.get("stage", ""))) for r in (ladder.get("rows") or [])]
        fail_names = rt.ladder_fail_names(ladder)
        by_kind["ladder"]["must"] = lad_tr
        if fail_names:
            fail_txt = ("、晋级未成反遭跌停*家，并把晋级未成反遭跌停的个股逐只点名播报。")
        else:
            # 当日晋级未成反遭跌停为 0 家：不播报这句（也不要求出现「跌停」触发词）
            fail_txt = "。当日晋级未成反遭跌停为0家，这句不要播报（不要出现「晋级未成反遭跌停」「晋级失败跌停」等表述）。"
            by_kind["ladder"]["must_re"] = [p for p in by_kind["ladder"]["must_re"] if "跌停" not in p]
            by_kind["ladder"]["forbid_re"] = [r"晋级未成反遭跌停|晋级失败跌停"]
        by_kind["ladder"]["hint"] = (
            "第五部分·连板复盘。素材为 shpan.txt「四、连板股表现分析」+ 涨停晋级标签源数据（见素材末尾）。"
            "必须按顺序讲到：连板家数*家、较昨日减少/增加*家、连板高度*板、"
            f"各板家数（{'、'.join(r + '*家' for r in row_labels)}）、"
            "首板封板率*%（必须照抄素材数字并带百分号）"
            + fail_txt +
            f"必须依次出现这些触发词：{'、'.join(lad_tr)}。"
            "可提晋级成功个股名，但不念任何个股涨跌幅百分比。"
        )
    return defs


def split_blocks(text: str) -> list[tuple[int, str]]:
    """按"一、二、…"章节标题切块，返回 [(章节序号, 正文)]。"""
    lines = text.splitlines()
    out: list[tuple[int, str]] = []
    cur_idx = 0
    buf: list[str] = []
    for ln in lines:
        s = re.sub(r"^#+\s*", "", ln).strip()
        m = re.match(r"^([一二三四五六七八九十]+)、", s)
        if m and len(s) < 30:
            if buf:
                out.append((cur_idx, "\n".join(buf).strip()))
            cur_idx = CN_NUM.index(m.group(1)) + 1
            buf = [s]
        else:
            buf.append(ln)
    if buf:
        out.append((cur_idx, "\n".join(buf).strip()))
    return out


def ladder_facts(date: str) -> str:
    """涨停晋级标签源数据 → 连板复盘段补充素材（供 LLM 与数字溯源使用）。"""
    try:
        views = read_json(data_dir(date) / "views.json")
    except Exception:  # noqa: BLE001
        return ""
    ladder = (views.get("jinji") or {}).get("ladder") or {}
    items = {it.get("key"): it for it in ((ladder.get("summary") or {}).get("items") or [])}
    rows = ladder.get("rows") or []
    stocks = ladder.get("stocks") or []
    if not items and not rows:
        return ""
    lines = ["涨停晋级标签源数据："]
    streak = items.get("streak")
    if streak:
        lines.append(f"- 连板家数{streak.get('value', '')}，较昨日（{streak.get('note', '')}）")
    height = items.get("height")
    if height:
        lines.append(f"- 连板高度{height.get('value', '')}（{height.get('note', '')}）")
    for r in rows:
        stage = r.get("stage", "")
        lines.append(f"- {_STAGE_CN.get(stage, stage)}{r.get('count', '')}家")
    seal = items.get("sealRate")
    if seal:
        lines.append(f"- 首板封板率{seal.get('value', '')}")
    fd = items.get("failDown")
    fd_names = [s.get("name", "") for s in stocks if s.get("kind") == "failDown" and s.get("name")]
    if fd and fd_names:
        lines.append(f"- 晋级未成反遭跌停{fd.get('value', '')}：{'、'.join(fd_names)}")
    adv_names = [s.get("name", "") for s in stocks if s.get("kind") == "advance"]
    if adv_names:
        lines.append(f"- 晋级成功个股：{'、'.join(adv_names)}")
    return "\n".join(lines)


def build_sources(date: str) -> list[dict[str, str]]:
    """返回与 SECTIONS_DEF 对齐的每段素材文本（排除 shpan 六、明日展望）。"""
    d = data_dir(date)
    pan = split_blocks((d / "panzh.txt").read_text(encoding="utf-8"))
    sha = split_blocks((d / "shpan.txt").read_text(encoding="utf-8"))
    bank = {"p": pan, "s": sha}
    # split_blocks 的章节序号：一→1、二→2…（前言块为 0）；按序号精确取块
    by_no = {
        tag: {no: text for no, text in blocks}
        for tag, blocks in bank.items()
    }
    defs = SECTIONS_DEF
    sources: list[dict[str, str]] = []
    for sdef in defs:
        parts = [by_no[tag].get(idx, "") for tag, idx in sdef["src"]]
        if sdef["kind"] == "ladder":
            facts = ladder_facts(date)
            if facts:
                parts.append(facts)
        sources.append({"text": "\n\n".join(parts), "view": sdef["view"], "focus": sdef["focus"]})
    return sources


def check_numbers(narration: str, source: str, global_source: str) -> tuple[list[str], list[str]]:
    """数字可溯源：不在本段素材但在全篇原文中出现 -> 警告；全篇都没有 -> 不可溯源。"""
    fatal: list[str] = []
    warn: list[str] = []
    for n in sorted(set(re.findall(r"\d+(?:\.\d+)?", narration))):
        if n in source:
            continue
        if n in global_source:
            warn.append(n)
        else:
            fatal.append(n)
    return fatal, warn


# 市场层面指标（炸板率/涨停占比等），不是个股涨跌幅，允许在任意段口播
MARKET_PCT = re.compile(
    r"(?:炸板率|封板率|晋级率|连板率|涨停占比|跌停占比|涨幅|跌幅)[^0-9]{0,4}\d+(?:\.\d+)?%"
    r"|\d+(?:\.\d+)?%[^0-9]{0,4}(?:炸板率|封板率|晋级率|连板率|涨停占比|跌停占比)"
)


def check_percent(text: str) -> list[str]:
    """个股涨跌幅百分比（市场层面指标已剔除）。"""
    return re.findall(r"\d+(?:\.\d+)?%", MARKET_PCT.sub(" ", text))


def check_index_points(text: str) -> list[str]:
    """检测「违规报点位」：仅当禁用指数名旁出现绝对点位值（报/收报/收于/现报/收在/报收/涨至/跌至 + 数字，
    或 数字+点）。方向词/涨跌幅百分比不算点位（百分比由 max_pct 单独约束）。
    例：'科创50大涨超2%' 合法；'科创50报1080.23点' / '科创50收于1080' 违规。"""
    out: list[str] = []
    for ix in FORBIDDEN_INDEX:
        for m in re.finditer(re.escape(ix), text):
            tail = text[m.end(): m.end() + 40]
            if re.search(r"(?:报|收报|收于|现报|收在|报收|涨至|跌至)\s*\d[\d.,]*", tail) \
               or re.search(r"\d[\d.,]*\s*点", tail):
                out.append(ix)
                break
    return out


def check_advice(text: str) -> list[str]:
    return [w for w in ADVICE_WORDS if w in text]


def check_forecast(text: str) -> list[str]:
    """前瞻性/预测表述（只描述当天已发生的事）。"""
    return [w for w in FORECAST_WORDS if w in text]


def check_no_tone(texts: list[str]) -> list[str]:
    """全片禁止任何语气词（用户要求去掉所有语气词）。"""
    errs = []
    for i, t in enumerate(texts):
        c = find_tone_words(t)
        if c:
            errs.append(f"段{i}含语气词 {'/'.join(c)}")
    return errs


def check_triggers(text: str, must: list[str]) -> list[str]:
    """画面揭示触发词：必须按顺序出现（缺词或顺序不符都返回）。"""
    cur = 0
    miss: list[str] = []
    for t in must:
        hit = rt.find_trigger(text, t, cur)
        if hit is None:
            miss.append(rt.trigger_display(t))
        else:
            cur = hit[0] + hit[1]
    return miss


def char_len(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def sector_deterministic(date: str) -> str | None:
    """板块复盘段：数据驱动确定性生成（与 build_sector_script v2 一致，Tier2 由该脚本后置叠加）。"""
    try:
        import build_sector_script as bss  # noqa: WPS433
        d = data_dir(date)
        views = read_json(d / "views.json")
        panmian = read_json(d / "panmian.json")
        return bss.build(views, panmian, bss.load_prev_archive(date), tier2=False)
    except Exception as e:  # noqa: BLE001
        print(f"[script] 板块段确定性生成失败（保留 LLM 文本）：{e}", flush=True)
        return None


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    script_path = d / "script.json"
    if script_path.exists() and not args.force:
        print(f"[script] 已存在 {script_path}（--force 重生成）")
        return 0

    defs = dynamic_sections(date)
    n_sec = len(defs)
    n_all = len(defs)
    sources = build_sources(date)
    global_source = (
        (d / "panzh.txt").read_text(encoding="utf-8")
        + "\n"
        + (d / "shpan.txt").read_text(encoding="utf-8")
    )
    for i, s in enumerate(defs):
        print(f"[script] 段{i} {s['title']} view={s['view']} focus={s['focus']} 素材 {len(sources[i]['text'])} 字", flush=True)

    user = (
        f"为一份A股盘面复盘短视频写解说词，共{n_all}段：{n_sec} 个复盘部分"
        "（指数复盘、共振复盘、消息逻辑复盘、板块复盘、连板复盘、个股复盘）。"
        "第一部分直接是上证指数复盘。\n"
        "每段只能使用该段【素材】里出现的数字与事实，数字要照抄原文，不要换算、不要新增。\n"
        "全篇口语化，像跟老股民朋友聊天，不要新闻腔、不要公文化。\n\n"
        + "\n\n".join(
            f"=== 段{i}【{s['title']}】=== 内容提示：{s.get('hint', '')}\n素材：\n{sources[i]['text']}"
            for i, s in enumerate(defs)
        )
        + "\n\n硬性要求：\n"
        "- 每段字数按提示：一般 60—160 个汉字；消息逻辑复盘可到 280 字，连板复盘可到 300 字，共振复盘可到 220 字。"
        "字数不够就从素材里挑细节补足（时间点/点位/家数/板块名），不要凑空话。\n"
        "- 短句（≤25字一句），少用书面连接词（然而/因此/同时/此外/综上），"
        "少用公文化词（提振/边际/筑底/映射/承压/偏好/利好/预期/托底/情绪面修复），"
        "可用\"咱们/你注意/先看看/说白了/不过\"，避免口语填充词（其实/然后/这个/的话/就是说/基本上/就是）。\n"
        "- 禁止\"其一…其二…\"\"首先…其次…\"列点，禁止\"这显示出/这表明\"。\n"
        "- 指数：只有\"上证指数\"能报具体点位；其它指数（深证成指/创业板指/科创50/道指/纳指/标普500/日经225/KOSPI）"
        "一律不报点位，只用方向词（大涨/上涨/微涨/持平/微跌/下跌/大跌）。\n"
        "- 板块复盘、连板复盘、个股复盘三段不念任何个股涨跌幅百分比（百分比只出现在画面表格里，"
        "市场层面如炸板率/封板率/涨停占比可念）；指数复盘最多 1 个百分比，消息逻辑复盘最多 3 个百分比（新闻原文数据），"
        "连板复盘最多 1 个百分比（首板封板率，必须带百分号数字），其它段最多 1 个百分比。\n"
        "- 不给投资建议：不出现买入/卖出/推荐/回避/仓位/加仓/减仓/止盈/止损/建仓/抄底/目标价/值得关注/可以关注。\n"
        "- 只讲当天已经发生的事：禁止预测或展望，不要用\"继续下探/继续上行/或将/大概率/惯性/明日/次日/下周/有望/预计\"这类词。\n"
        "- 语气词：全片禁止使用任何语气词（哈/呢/哦/吧/啊/嘛/呀/啦/哟/咯/哇/嗯/呃/呗/哎/唉/喔等），每段一律直接收尾，不加语气词。\n"
        "- 只输出一个 JSON 对象，不要 Markdown 代码块，结构："
        f"{{\"sections\":[{{\"narration\":\"...\"}}, ...共{n_sec}个]}}。"
    )
    system = (
        "你是A股盘面复盘短视频的文稿策划。严格按用户给的素材与规则写解说词，"
        "不虚构数字、不给投资建议、不写书面新闻腔。"
    )

    def validate(nar: list[str], sector_overridden: bool) -> list[str]:
        errs: list[str] = []
        for i, s in enumerate(defs):
            t = nar[i]
            src = sources[i]["text"]
            n = char_len(t)
            lo = s.get("min_len", 60)
            hi = s.get("max_len", 120)
            skip_numbers = s["kind"] == "sector" and sector_overridden
            if not skip_numbers and not lo <= n <= hi:
                errs.append(f"段{i}（{s['title']}）{n} 字，应 {lo}—{hi}")
            if not skip_numbers:
                fatal, warn = check_numbers(t, src, global_source)
                if fatal:
                    errs.append(f"段{i}（{s['title']}）数字不可溯源 {fatal}")
                elif warn:
                    print(f"[script]   段{i}（{s['title']}）数字仅在别章出现（仍可溯源原文）{warn}", flush=True)
            adv = check_advice(t)
            if adv:
                errs.append(f"段{i}（{s['title']}）投资建议词 {adv}")
            fc = check_forecast(t)
            if fc:
                errs.append(f"段{i}（{s['title']}）前瞻性/预测表述 {fc}（只描述当天已发生的事）")
            ix = check_index_points(t)
            if ix:
                errs.append(f"段{i}（{s['title']}）违规报点位指数 {ix}")
            max_pct = s.get("max_pct", 1)
            pcts = check_percent(t)
            if len(pcts) > max_pct:
                errs.append(f"段{i}（{s['title']}）念了 {len(pcts)} 个百分比 {pcts}，上限 {max_pct}")
            miss = check_triggers(t, s.get("must", []))
            if miss:
                errs.append(f"段{i}（{s['title']}）缺少或顺序不符的触发词 {miss}（画面按此顺序揭示）")
            for pat in s.get("must_re", []):
                if not re.search(pat, t):
                    errs.append(f"段{i}（{s['title']}）缺少必需表述 /{pat}/")
            for pat in s.get("forbid_re", []):
                if re.search(pat, t):
                    errs.append(f"段{i}（{s['title']}）出现不应播报的表述 /{pat}/（当日为 0 家，不要播报这句）")
        errs += check_no_tone(nar)
        return errs

    def to_draft(nar: list[str]) -> dict:
        return {
            "sections": [{"narration": nar[i]} for i in range(n_sec)],
        }

    nar: list[str] = [""] * n_all
    errors: list[str] = []
    sector_det = sector_deterministic(date)
    sector_overridden = False
    for attempt in range(1, int(cfg("AGNES_SCRIPT_ATTEMPTS", "6")) + 1):
        prompt = user
        if errors:
            prompt = (
                user
                + "\n\n【上一版草稿（JSON）】\n"
                + json.dumps(to_draft(nar), ensure_ascii=False)
                + "\n\n【未通过的问题】\n- "
                + "\n- ".join(errors)
                + "\n\n请只修正上面列出的问题，其它段落尽量保持原样，重新输出完整 JSON。"
            )
        print(f"[script] 第 {attempt} 次调用 Agnes", flush=True)
        content, _ = agnes_chat(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            json_mode=True, max_tokens=3600,
        )
        try:
            obj = extract_json_object(content)
            secs = obj.get("sections", [])
            if len(secs) < n_sec:
                raise ValueError(f"sections 数量 {len(secs)} < {n_sec}")
            for i in range(n_sec):
                item = secs[i]
                if isinstance(item, dict):
                    nar[i] = str(item.get("narration", "")).strip()
                elif isinstance(item, str):
                    nar[i] = item.strip()
                else:
                    nar[i] = ""
        except Exception as e:  # noqa: BLE001
            print(f"[script] 解析失败：{e}", flush=True)
            errors = [f"解析失败：{e}"]
            continue

        # 板块复盘段：数据驱动确定性覆盖（Tier2 由 build_sector_script --tier2 --write 后置叠加）
        sector_overridden = False
        if sector_det:
            for i, s in enumerate(SECTIONS_DEF):
                if s["kind"] == "sector":
                    nar[i] = sector_det
                    sector_overridden = True
                    break

        # 确定性去语气词（用户要求全片去掉所有语气词）：提示词已禁用，这里兜底清洗。
        for i in range(n_all):
            nar[i] = strip_tone_words(nar[i])
        errors = validate(nar, sector_overridden)
        if not errors:
            print(f"[script] 第 {attempt} 次输出校验通过（CLEAN）")
            break
        print(f"[script] 第 {attempt} 次校验未通过（{len(errors)} 项）")
        for e in errors[:14]:
            print(f"   - {e}", flush=True)

    if errors:
        raise SystemExit("[script] 校验未通过：\n" + "\n".join(errors))

    sections_out = []
    for i, s in enumerate(SECTIONS_DEF):
        sections_out.append({
            "kind": s["kind"],
            "title": s["title"],
            "view": s["view"],
            "focus": s["focus"],
            "narration": nar[i],
            "source_key": s["title"],
        })
    script = {
        "sections": sections_out,
        "date": date,
        "llm": {"model": cfg("AGNES_MODEL", "agnes-3.0-flash")},
        "tone": {"words": sorted(TONE_WORDS), "allowed": 0, "max": 0},
    }
    write_json(script_path, script)
    print(f"[script] 完成：{script_path}")
    for i, s in enumerate(defs):
        print(f"   段{i} [{s['title']}] view={s['view']} focus={s['focus']} 字数={char_len(nar[i])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
