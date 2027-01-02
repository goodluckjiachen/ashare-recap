# -*- coding: utf-8 -*-
"""盘面复盘：按当日数据推导各段「画面揭示触发词」（通用任意交易日）。

供 generate_script.py / build_timeline.py / combine scripts/rewrite.py 共用：
  - 指数复盘：波段（按方向关键词）+ 关键点位（最高/最低，按时间排序）+ 形态定性
  - 共振复盘：强势/弱势板块名（取 '/' 前主名，去 概念/板块/行业 后缀）
  - 消息逻辑复盘：盘中新闻主体触发词 + 核心逻辑链 + 各链路节点标题
  - 连板复盘：连板家数/连板高度/各板家数（阶段通用映射）/首板封板率/跌停/晋级失败跌停个股
"""
from __future__ import annotations

import re

CN_NUM = "零一二三四五六七八九十"


def cn_num(n: int) -> str:
    if 0 <= n <= 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n - 10] if n > 10 else "")
    return str(n)


def stage_board_label(stage: str) -> str:
    """晋级阶段 → 板数标签：首板→首板；1进2→二板；2进3→三板；3进4→四板；4进5→五板…"""
    s = (stage or "").strip()
    if s == "首板":
        return "首板"
    m = re.search(r"(\d+)\s*进\s*(\d+)", s)
    if m:
        return f"{cn_num(int(m.group(2)))}板"
    return s


def _clean_alias(s: str) -> str:
    base = (s or "").strip()
    for suf in ("概念", "板块", "行业"):
        if base.endswith(suf) and len(base) > len(suf) + 1:
            base = base[:-len(suf)]
    return base


def resonance_aliases(name: str) -> list[str]:
    """板块名「金属铜/有色金属」→ 别名列表 [金属铜, 有色金属]（去重保序）。"""
    out: list[str] = []
    for part in str(name or "").split("/"):
        a = _clean_alias(part)
        if a and a not in out:
            out.append(a)
    return out


def resonance_trigger(name: str) -> str:
    al = resonance_aliases(name)
    return al[0] if al else ""


def resonance_spec(name: str) -> str:
    """板块触发词规格：多个别名用 '|' 连接（解说命中任一别名即算命中）。"""
    return "|".join(resonance_aliases(name))


def trigger_alternatives(t: str) -> list[str]:
    """触发词规格 → 可接受写法列表（'A|B' 表示 A 或 B 均可）。"""
    return [x for x in str(t).split("|") if x]


def trigger_display(t: str) -> str:
    """提示词中的触发词展示形式（'A|B' → 'A或B'）。"""
    return str(t).replace("|", "或")


def find_trigger(text: str, t: str, start: int = 0) -> tuple[int, int] | None:
    """在 text[start:] 中查找触发词（支持 '|' 别名），返回最先出现的 (位置, 长度)；未命中 None。"""
    best: tuple[int, int] | None = None
    for a in trigger_alternatives(t):
        i = text.find(a, start)
        if i >= 0 and (best is None or i < best[0] or (i == best[0] and len(a) > best[1])):
            best = (i, len(a))
    return best


def resonance_triggers(views: dict) -> list[str]:
    res = ((views.get("monitor") or {}).get("resonance") or {})
    out: list[str] = []
    for side in ("strong", "weak"):
        for item in res.get(side) or []:
            t = resonance_spec(str(item.get("name", "")))
            if t:
                out.append(t)
    return out


_WAVE_KEYWORDS = ["开盘", "冲高", "探底", "下杀", "拉升", "横盘", "蓄势", "整固",
                  "下探", "托盘", "爆发", "反抽", "回落", "震荡"]


def _wave_trigger(direction: str, used: set[str]) -> str:
    d = str(direction or "")
    for k in _WAVE_KEYWORDS:
        if k in d and k not in used:
            return k
    for k in _WAVE_KEYWORDS:
        if k in d:
            return k
    t = re.sub(r"[（(].*?[）)]", "", d).strip()[:2]
    return t or "波段"


def build_index_order(views: dict) -> list[tuple[str, object, str]]:
    """指数复盘揭示顺序：按时间（波段起点 + 关键点位）排序，形态定性最后。"""
    idx = ((views.get("monitor") or {}).get("index") or {})
    waves = idx.get("waves") or []
    kps = idx.get("keyPoints") or []
    events: list[dict] = []
    used: set[str] = set()
    for i, w in enumerate(waves):
        trig = _wave_trigger(str(w.get("direction", "")), used)
        used.add(trig)
        events.append({"x": float(w.get("x0") or 0), "pri": 1, "kind": "wave", "key": i, "trigger": trig})
    for kp in kps:
        kind = kp.get("kind")
        trig = "最高" if kind == "high" else "最低"
        events.append({"x": float(kp.get("x") or 0), "pri": 0, "kind": "kp", "key": kind, "trigger": trig})
    events.sort(key=lambda e: (e["x"], e["pri"]))
    order: list[tuple[str, object, str]] = [(e["kind"], e["key"], e["trigger"]) for e in events]
    if idx.get("shape"):
        order.append(("shape", None, "形态定性"))
    return order


def index_triggers(views: dict) -> list[str]:
    return [t for _, _, t in build_index_order(views)]


# 新闻主体词（按出现位置优先，其次长词优先）
_NEWS_SUBJECTS = [
    "人民日报", "新华社", "央视新闻", "央行", "财政部", "工信部", "证监会",
    "发改委", "商务部", "上期所", "大商所", "郑商所", "广期所", "海关总署",
    "国家能源局", "国家矿山安监局", "能源局", "支付机构", "中汽协", "乘联会",
    "白宫", "特朗普", "美国", "欧盟", "俄罗斯", "乌克兰", "伊朗", "以色列",
    "日本", "韩国", "台积电", "丰田", "特斯拉", "苹果", "英伟达", "华为",
    "宁德时代", "欧线集运",
]


def news_trigger_from_title(title: str) -> str:
    t = str(title or "").strip()
    best = None
    for s in _NEWS_SUBJECTS:
        pos = t.find(s)
        if pos >= 0:
            cand = (pos, -len(s), s)
            if best is None or cand < best:
                best = cand
    if best is not None:
        return best[2]
    m = re.match(r"^(?:多家)?([\u4e00-\u9fa5A-Za-z]{2,6}?)(?:称|表示|发布|印发|签署|开展|收到|宣布|回应|：|:)", t)
    if m:
        return m.group(1)
    m = re.match(r"^([\u4e00-\u9fa5A-Za-z]{2,4})", t)
    return m.group(1) if m else t[:4]


def news_trigger(n: dict) -> str:
    if n.get("trigger"):
        return str(n["trigger"])
    short = str(n.get("short") or "")
    if ":" in short:
        return short.split(":", 1)[0].strip()
    if "：" in short:
        return short.split("：", 1)[0].strip()
    return news_trigger_from_title(str(n.get("title") or ""))


_CHAIN_KEYWORDS = [
    "冲高诱多", "获利盘", "杀跌", "探底", "宽基", "回落",
    "铜关税", "监管提示", "双轮驱动", "盘中高点", "尾盘", "整固",
    "爆发", "拉升", "蓄势", "突破", "大涨", "风险提示",
]


def chain_trigger(node: dict) -> str:
    """链路节点标题 → 短触发词（优先语义关键词，其次标题前 4 字）。"""
    title = str(node.get("title") or node.get("text") or "")
    for k in _CHAIN_KEYWORDS:
        if k in title:
            return k
    return title[:4]


def build_logic_order(views: dict) -> list[tuple[str, object, str]]:
    """消息逻辑复盘揭示顺序：各条新闻主体 → 核心逻辑链 → 各链路节点触发词。"""
    order: list[tuple[str, object, str]] = []
    for i, n in enumerate(views.get("news") or []):
        order.append(("news", i, news_trigger(n)))
    order.append(("split", None, "核心逻辑链"))
    chain = ((views.get("monitor") or {}).get("logic") or {}).get("chain") or []
    for i, node in enumerate(chain):
        order.append(("chain", i, chain_trigger(node)))
    return order


def news_triggers(views: dict) -> list[str]:
    return [t for _, _, t in build_logic_order(views)]


def ladder_fail_names(ladder: dict) -> list[str]:
    """晋级未成反遭跌停个股名列表（当日为 0 家时返回空列表）。"""
    return [str(s.get("name")) for s in (ladder.get("stocks") or [])
            if s.get("kind") == "failDown" and s.get("name")]


def ladder_triggers(views: dict) -> list[str]:
    ladder = ((views.get("jinji") or {}).get("ladder") or {})
    out = ["连板家数", "连板高度"]
    for r in ladder.get("rows") or []:
        out.append(stage_board_label(str(r.get("stage", ""))))
    out.append("首板封板率")
    # 晋级未成反遭跌停为 0 家时不播报这句，也不要求出现「跌停」触发词
    fail_names = ladder_fail_names(ladder)
    if fail_names:
        out.append("跌停")
        out += fail_names
    return out
