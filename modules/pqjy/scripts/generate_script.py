# -*- coding: utf-8 -*-
"""Use Agnes 3.0 Flash + the same-day review docx to select panqian sections and write narration.

Usage: python scripts/generate_script.py --date 20261225 [--force]

Inputs : data/<date>/panqian.txt, data/<date>/review.txt, data/<date>/meta.json
Output : data/<date>/script.json
"""
from __future__ import annotations

import argparse
import re
import sys
import time

from common import (
    agnes_chat,
    cfg,
    data_dir,
    extract_json_object,
    normalize_date,
    read_json,
    setup_stdio,
    write_json,
)

ADVICE_WORDS = [
    "建议买入", "建议卖出", "建议关注", "建议加仓", "建议减仓", "建议持有", "建议配置",
    "推荐", "回避", "半仓", "满仓", "空仓", "加仓", "减仓", "止盈", "止损", "建仓",
    "抄底", "梭哈", "目标价", "买入", "卖出",
]
REVIEW_REF_WORDS = ["实盘对比", "实盘", "收盘", "复盘", "B中", "B的", "判读", "当日", "盘中", "对照"]
MANDATORY_DEFS = [
    {"key": "us_stock", "label": "美股", "keywords": ["美股"]},
    {"key": "jp_kr", "label": "日韩股市", "keywords": ["日韩"]},
    {"key": "commodity", "label": "商品（原油/黄金）", "keywords": ["原油", "黄金", "白银", "商品"]},
    {"key": "geopolitics", "label": "地缘政治", "keywords": ["地缘"]},
]

# 新闻简述中禁止出现的评论/分析/投资建议措辞（只简述本内容，不加评论）
COMMENTARY_WORDS = [
    "对A股", "影响指数", "影响范围", "映射", "提振", "承压", "压制",
    "利好", "利空", "资金", "情绪", "追高", "回调风险", "需谨慎",
    "需留意", "值得关注", "可关注", "建议", "博弈", "动能", "观望",
    "布局", "配置", "介入", "低吸", "高抛", "盘面", "节奏",
]

SYSTEM_PROMPT = """你是A股盘前纪要复盘短视频的文稿策划。你会收到两份材料：
A.【盘前纪要原文】：视频画面中滚动展示的文档，也是解说词的唯一事实来源。
B.【当日复盘文件】：包含当日真实收盘数据、盘中表现和“实盘对比”，只用于判断A中哪些盘前内容与当日盘面最相关（把判断依据写进 why_selected），不得作为解说词的事实来源。

严格遵守以下规则：
1. opening.text 基于A中“一、大势与宏观”的“上一交易日（…”或“昨日（…”段概括核心意思，不要求逐字照念：必须保留该段开头的日期（沿用原文“上一交易日（…”或“昨日（…”表述）与成交额、涨跌停家数、炸板率、连板高度等关键信息；三大指数具体点位与涨跌幅等次要精确数字可概括为“三大指数收盘上涨/涨跌互现”等，不得逐点罗列；只概括该段本身，不要把其它段落内容写进 opening；不得编造任何数字或与原文无关的内容，不得引用B。
2. 指数表述规则（贯穿 opening 与所有 sections 的 narration）：只有“上证指数”允许报具体点位（如“上证指数收报3583.72点”），而且不是必须，按语义需要才报；其它任何指数（深证成指、创业板指、道指、纳指、标普500、恒生、日经225、KOSPI 等）**一律不报具体点位**；描述涨跌一律优先使用方向词“大涨/上涨/微涨/持平/微跌/下跌/大跌”，只有需要特别强调某个涨幅时才读涨幅百分比（例如“金龙指数大涨2.03%”）。
2b. 美股/日韩段：默认只报方向词（上涨/微涨/大涨/持平/下跌/微跌/大跌/高开高走/高开低走/高开震荡/低开高走/低开低走/低开震荡），不逐点念具体指数点位或涨跌幅百分比；仅当某个数据需要特别强调时才读（且最多保留 1 个，如“中国金龙指数大涨2.03%”）。
2c. 商品（原油/黄金）段：同样只报方向词为主，最多保留 2 个涨跌幅百分比；只简述行情本身，不得出现“压制/承压/利好/利空”等影响点评。
3. sections 顺序固定为：
   （1）可选：0 到 3 个“盘前”新闻主题，只能从A的“二、重大产业与政策”里选**当日对盘面有影响**的新闻（依据B判断，把依据写进 why_selected），每个主题对应A中该新闻的原文段落；若当日没有对盘面有影响的重大产业政策新闻，则**省略**这一部分、不要硬凑；若存在，则**第一段**的 title 必须以“盘前”开头（如“盘前要闻”“盘前焦点”），且该段 narration 也**必须以“盘前”二字开头**（如“盘前，央行……”），确保“盘前”二字在标题与正文中都出现；
   （2）必有：A中“四、国际市场与商品”下实际存在的必讲子节——美股、日韩股市、商品（原油/黄金，仅当A有该子节时）——各一段；“四、国际市场与商品”下其它子节（如欧股、铜/有色金属等）不要选；
   （3）必有：A中“五、地缘政治风险”的地缘政治段落，一段。
   不得解说“三、公司与个股”内容；不得省略、合并或替换上述必有段落；不得用B的内容替换。
4. 每段字段要求：
   - part：A中对应的一级标题（如“四、国际市场与商品”），去掉“## ”；
   - title：不超过10个字的小标题，不含标点；
   - anchor：从该段核心原文行开头截取的连续 10—20 个字，必须与A原文逐字一致（不改字、不改标点、不加省略号）；
   - narration：40—90 个汉字，**只简述该条新闻本身内容**（谁/何时/何事/关键数字/涨跌方向），**严禁任何评论与分析**——不得出现“对A股/盘面、影响指数、影响范围、映射、提振、承压、利好、利空、资金、情绪、追高、回调风险、需谨慎、需留意、值得关注、建议、博弈、动能、观望、布局、配置、介入、低吸、高抛”等分析点评或投资建议措辞；不得照抄原文长句（要用自己的话简述）；不得引用B中的收盘数字或实盘结果；不得编造任何数字、涨跌幅、因果；
   - why_selected：一句话说明与B中哪条收盘数据或“实盘对比”相关（只写在这里供校验，不要写进 narration，视频中不念出）。
5. 不要输出 closing：解说完“四、国际市场与商品”和“五、地缘政治风险”的新闻简述后即结束，全片不加任何评论、收束、点评。
6. 口语化要求（贯穿 opening 与所有 narration）：像跟股民朋友聊天那样说，但只陈述事实、不加观点。
   - 多用短句，一句尽量不超过 25 字，少用长定语与“的”字堆叠；
   - 少用或不用书面连接词（然而、因此、同时、此外、与此同时、从而、进而、综上、鉴于），可用“不过、另外、那、再说”等口语连接；
   - 少用或不用公文化词汇（推升、提振、边际、筑底、映射、承压、压制、偏好、利好、预期、共性、支撑、情绪），尽量换成大白话；
   - 全片禁止使用任何语气词（哈、呢、哦、吧、啊、嘛、呀、啦、哟、咯、哇、嗯、呃、呗、哎、唉、喔 等），一律直接收尾，不加语气词；
   - 禁止“其一…其二…”“首先…其次…”“一方面…另一方面…”列点排比，禁止“是…的”判断句堆叠，禁止“这显示出/这表明”。
7. 只输出一个 JSON 对象，不要 Markdown 代码块，不要任何解释。结构：
{"opening":{"text":"…"},"sections":[{"part":"…","title":"…","anchor":"…","narration":"…","why_selected":"…"}]}"""


# ---------------------------------------------------------------------------
# Panqian structure analysis
# ---------------------------------------------------------------------------

# 语气词（全片禁用）：确定性兜底清洗，按位置删除并保护专名（如 哈药股份/酒吧）。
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


def strip_md_bold(s: str) -> str:
    return re.sub(r"\*\*", "", s).strip()


def analyze_panqian(text: str) -> dict:
    lines = text.replace("\r\n", "\n").split("\n")
    # 兼容两种格式：
    #   markdown: "## 四、国际市场与商品" / "**3. 美股**"
    #   纯文本:   "四、国际市场与商品"      / "3. 美股：隔夜美股三大指数…"
    h1_re = re.compile(r"^\s*(?:#{1,3}\s+)?([一二三四五六七八九十]+、.+?)\s*$")
    # 小节标题：数字开头；标题到冒号/句末为止；冒号后的同行内容是正文。
    sub_re = re.compile(
        r"^\s*(?:\*\*)?\s*(\d+)[\.、]\s*(.+?)\s*(?:\*\*)?\s*(?:[：:]\s*(.*))?$"
    )

    h1 = ""  # current ## heading without ##
    h1_line = 0
    subs: list[dict] = []
    cur_sub: dict | None = None
    # H1 级段落块（如“五、地缘政治风险”，正文直接位于 H1 下、无编号子节）
    h1_blocks: list[dict] = []
    cur_h1: dict | None = None
    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        m1 = h1_re.match(raw)
        if m1:
            h1 = m1.group(1).strip()
            h1_line = idx
            cur_sub = None
            cur_h1 = {"line": idx, "heading": h1, "lines": []}
            h1_blocks.append(cur_h1)
            continue
        m2 = sub_re.match(raw)
        if m2:
            heading = m2.group(2).strip()
            inline = (m2.group(3) or "").strip()
            cur_sub = {
                "line": idx,
                "heading": heading,
                "part": h1,
                "part_line": h1_line,
                "lines": [],
            }
            if inline:
                cur_sub["lines"].append((idx, inline))
            subs.append(cur_sub)
            continue
        if not line:
            continue
        if cur_sub is not None:
            cur_sub["lines"].append((idx, line))
        if cur_h1 is not None:
            cur_h1["lines"].append((idx, line))
        # other bold lines (e.g. **正面信息**) end the current numbered sub-section
        if re.match(r"^\*\*.+\*\*$", line) and not sub_re.match(raw):
            cur_sub = None

    # opening paragraph: first line starting with 上一交易日 / 昨日
    opening = None
    for idx, raw in enumerate(lines, start=1):
        s = raw.strip()
        if s.startswith("上一交易日") or s.startswith("昨日"):
            opening = {"line": idx, "text": s}
            break
    if opening is None:
        raise RuntimeError("未在盘前纪要中找到以“上一交易日”或“昨日”开头的段落")

    # 是否存在“四、国际市场与商品”类板块：存在时 美股/日韩/商品 只在该板块内找，
    # 避免误选“二、重大产业与政策”里的同名条目（如「5. 美股科技股与中概股」）。
    has_intl = any("国际市场" in str(s.get("part", "")) for s in subs) or any(
        "国际市场" in strip_md_bold(hb["heading"]) for hb in h1_blocks
    )

    mandatory = []
    for d in MANDATORY_DEFS:
        found = None
        for sub in subs:
            if has_intl and d["key"] in ("us_stock", "jp_kr", "commodity") \
                    and "国际市场" not in str(sub.get("part", "")):
                continue
            heading_clean = strip_md_bold(sub["heading"])
            for kw in d["keywords"]:
                if kw in heading_clean:
                    # content lines = non-bold plain paragraphs under this sub-heading
                    content = [
                        (ln, t)
                        for ln, t in sub["lines"]
                        if not (t.startswith("**") and t.endswith("**"))
                        and not t.startswith("|")
                    ]
                    if not content:
                        continue
                    found = {
                        "key": d["key"],
                        "label": d["label"],
                        "heading": heading_clean,
                        "heading_line": sub["line"],
                        "part": sub["part"],
                        "part_line": sub["part_line"],
                        "content_line": content[0][0],
                        "content_text": content[0][1],
                        "all_text": "\n".join([sub["heading"]] + [t for _, t in sub["lines"]]),
                        "lines": [ln for ln, _ in sub["lines"]] + [sub["line"]],
                    }
                    break
            if found:
                break
        # 回退：匹配 H1 级标题（正文直接在 H1 下、无编号子节，如“五、地缘政治风险”）
        if not found and d["key"] == "geopolitics":
            for hb in h1_blocks:
                h_clean = strip_md_bold(hb["heading"])
                if not any(kw in h_clean for kw in d["keywords"]):
                    continue
                content = [
                    (ln, t)
                    for ln, t in hb["lines"]
                    if t.strip()
                    and not sub_re.match(t)
                    and not t.startswith("|")
                    and not (t.startswith("**") and t.endswith("**"))
                ]
                if not content:
                    continue
                first_text = re.sub(r"^[-*]\s+", "", content[0][1]).strip()
                found = {
                    "key": d["key"],
                    "label": d["label"],
                    "heading": h_clean,
                    "heading_line": hb["line"],
                    "part": h_clean,
                    "part_line": hb["line"],
                    "content_line": content[0][0],
                    "content_text": first_text,
                    "all_text": "\n".join([hb["heading"]] + [t for _, t in hb["lines"]]),
                    "lines": [ln for ln, _ in hb["lines"]] + [hb["line"]],
                }
                break
        if not found:
            # 商品（原油/黄金）子节并非每日都有：缺失时跳过；其余必讲段落缺失仍报错
            if d["key"] == "commodity":
                continue
            raise RuntimeError(f"未在盘前纪要中找到必讲段落：{d['label']}")
        mandatory.append(found)
    return {"lines": lines, "opening": opening, "mandatory": mandatory, "subs": subs}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def count_cn_chars(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


def paragraph_block(lines: list[str], line_no: int) -> tuple[int, int]:
    """返回 line_no 所在段落块的 [start, end]（1-based 闭区间）。

    盘前纪要逐行成段（空行分隔），高亮即作用于该段落块；
    例如美股段 131-132 两行相邻无空行，属同一段落块。
    """
    idx = line_no - 1
    start = idx
    while start > 0 and lines[start - 1].strip():
        start -= 1
    end = idx
    while end < len(lines) - 1 and lines[end + 1].strip():
        end += 1
    return start + 1, end + 1


def hl_range(lines: list[str], line_no: int | None) -> tuple[int | None, int | None]:
    """段落高亮区间：无锚点行（收尾等）返回 (None, None)。"""
    if not line_no:
        return None, None
    s, e = paragraph_block(lines, line_no)
    return s, e


def digits_in(s: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", s.replace(",", "").replace("，", ""))


def check_numbers(text: str, source: str) -> list[str]:
    src = source.replace(",", "")
    missing = []
    for tok in digits_in(text):
        if tok not in src:
            missing.append(tok)
    return missing


def check_advice(text: str) -> list[str]:
    return [w for w in ADVICE_WORDS if w in text]


def check_percent(text: str) -> list[str]:
    """返回文本中出现的涨跌幅百分比片段（如 2.03%、0.86%）。"""
    return re.findall(r"[-\d.]+%", text)


# 开场必须保留的关键信息词（至少命中其一，防止概括成空话）
OPENING_CORE_WORDS = ["万亿元", "亿元", "涨停", "跌停", "炸板", "连板", "缩量", "修复"]


def validate_opening(llm_opening: str, source_text: str) -> list[str]:
    """概括版开场校验：不要求逐字照念，但要保留核心信息与可溯源数字。

    数字只能来自“上一交易日（…”段本身（source_text），避免混入当日（12月25日）
    的MLF/监管稳市等其它段落内容。
    """
    errs: list[str] = []
    if not (llm_opening.startswith("上一交易日（") or llm_opening.startswith("昨日（")):
        errs.append(
            "opening.text 必须以“上一交易日（…）”或“昨日（…）”开头（沿用原文日期表述），不要改写开头。"
        )
    n = count_cn_chars(llm_opening)
    if not (25 <= n <= 175):
        errs.append(
            f"opening.text 概括后 {n} 字，需控制在 25—175 字："
            "保留成交额、涨跌停家数、炸板率、连板高度、缩量修复阶段等关键信息，"
            "三大指数点位/涨跌幅等次要精确数字可概括为“三大指数收盘上涨/涨跌互现”，不要逐点罗列。"
        )
    if not any(w in llm_opening for w in OPENING_CORE_WORDS):
        errs.append(
            "opening.text 需保留至少一项关键信息（成交额万亿元/亿元、涨停、跌停、炸板、连板、缩量、修复）。"
        )
    # 括号内是日期，允许自然书写；其余数字必须能在“上一交易日/昨日”段本身溯源
    body = re.sub(r"^(?:上一交易日|昨日)（[^）]*）", "", llm_opening)
    miss = check_numbers(body, source_text)
    if miss:
        errs.append(
            f"opening.text 出现“上一交易日/昨日”段没有的数字 {miss}，只能概括该段内容；"
            "不要把其它段落内容写进 opening。"
        )
    adv = check_advice(llm_opening)
    if adv:
        errs.append(f"opening.text 含投资建议/仓位措辞 {adv}，请改为中性表述。")
    bad = check_index_points(llm_opening)
    if bad:
        errs.append(
            f"opening.text 违反指数表述规则，下列分句报出了非上证指数的具体点位：{bad}。"
            "只有“上证指数”可报具体点位（且不是必须），其它指数只报涨跌方向"
            "（大涨/上涨/微涨/持平/微跌/下跌/大跌），涨幅数据仅在需要特别强调时才读。"
        )
    return errs


# 指数表述规则：仅“上证指数”可报具体点位，其它指数一律只报涨跌方向
SH_INDEX_NAMES = ["上证指数", "上证综指", "上证", "沪指"]
NON_SH_INDEX_NAMES = [
    "深证成指", "深成指", "深证", "创业板指", "创业板", "科创50", "北证50",
    "沪深300", "道指", "道琼斯", "纳指", "纳斯达克", "标普500", "标普",
    "恒生", "日经", "韩国", "KOSPI", "KOSDAQ", "DAX", "富时",
]
POINT_NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*点")
# 分句切分：不含“.”与“,”，避免把小数拆开
CLAUSE_SPLIT_RE = re.compile(r"[，。；、！？?!;…%\n]")


def _is_point_like(tok: str) -> bool:
    """指数点位通常 ≥1000，可与涨幅百分比（<100）区分。"""
    try:
        return float(tok) >= 1000
    except ValueError:
        return False


def check_index_points(text: str) -> list[str]:
    """返回违反“只有上证可报具体点位”的分句。"""
    bad: list[str] = []
    for cl in CLAUSE_SPLIT_RE.split(text):
        cl = cl.strip()
        if not cl or not any(_is_point_like(t) for t in digits_in(cl)):
            continue
        if any(n in cl for n in NON_SH_INDEX_NAMES):
            bad.append(cl)
        elif POINT_NUM_RE.search(cl) and not any(w in cl for w in SH_INDEX_NAMES):
            bad.append(cl)
    return bad


def validate_output(obj: dict, panqian: str, review: str, info: dict) -> dict:
    """Return {'errors': [...], 'warnings': [...], 'data': cleaned}."""
    errors: list[str] = []
    warnings: list[str] = []
    opening_text = info["opening"]["text"]
    mandatory = info["mandatory"]

    if not isinstance(obj, dict):
        return {"errors": ["输出不是 JSON 对象"], "warnings": [], "data": None}

    op = obj.get("opening")
    llm_opening = ""
    if isinstance(op, dict):
        llm_opening = str(op.get("text", "")).strip()
    elif isinstance(op, str):
        llm_opening = op.strip()
    opening_valid = True
    if not llm_opening:
        opening_valid = False
        errors.append(
            "缺少 opening.text：请基于A中“上一交易日（…”段概括核心意思"
            "（保留日期与成交额、涨跌停、炸板率、连板高度、缩量修复等关键信息）。"
        )
    else:
        for e in validate_opening(llm_opening, opening_text):
            opening_valid = False
            errors.append(e)

    sections = obj.get("sections")
    if not isinstance(sections, list):
        sections = []
    cleaned_sections: list[dict] = []
    topic_count = 0
    seen_mandatory: dict[str, dict] = {}

    for i, sec in enumerate(sections):
        if not isinstance(sec, dict):
            errors.append(f"sections[{i}] 不是对象")
            continue
        part = strip_md_bold(str(sec.get("part", ""))).strip()
        title = strip_md_bold(str(sec.get("title", ""))).strip()
        anchor = str(sec.get("anchor", "")).strip().strip("“”\"'")
        narration = str(sec.get("narration", "")).strip()
        why = str(sec.get("why_selected", "")).strip()

        # locate anchor
        line_no = None
        for ln, raw in enumerate(info["lines"], start=1):
            if anchor and anchor in raw:
                line_no = ln
                break
        anchor_ok = bool(anchor) and anchor in panqian and line_no is not None
        if not anchor_ok:
            errors.append(
                f"sections[{i}]（{title or part}）的 anchor 未能在A原文逐字找到：{anchor[:30]!r}；"
                "请从该段核心原文行开头截取连续 10—20 个字，逐字复制。"
            )
        elif not (10 <= len(anchor) <= 26):
            warnings.append(f"sections[{i}] anchor 长度 {len(anchor)} 不在 10—20 字建议范围")

        # mandatory?
        mandatory_key = None
        for m in mandatory:
            norm_line = info["lines"][line_no - 1].strip() if line_no else ""
            if anchor_ok and (
                anchor in m["content_text"]
                or anchor in m["all_text"]
                or norm_line in m["all_text"]
                or line_no == m.get("heading_line")
                or (m.get("content_text") and m["content_text"][:12] in norm_line)
            ):
                mandatory_key = m["key"]
                break

        if mandatory_key:
            if mandatory_key in seen_mandatory:
                errors.append(f"必讲段落“{mandatory[must_key_index(mandatory, mandatory_key)]['label']}”重复出现，只保留一段。")
            else:
                m = mandatory[must_key_index(mandatory, mandatory_key)]
                sec_out = {
                    "kind": "mandatory",
                    "mandatory_key": mandatory_key,
                    "label": m["label"],
                    "part": m["part"],
                    "title": title or m["label"],
                    "anchor": anchor,
                    "line": line_no,
                    "narration": narration,
                    "why_selected": why,
                }
                seen_mandatory[mandatory_key] = sec_out
        else:
            # 所属一级标题（按 anchor 行向上找最近的一级标题）
            sec_part = ""
            if line_no:
                for ln_i in range(1, min(line_no, len(info["lines"])) + 1):
                    m_h1 = re.match(r"^\s*(?:#{1,3}\s+)?([一二三四五六七八九十]+、.+?)\s*$", info["lines"][ln_i - 1])
                    if m_h1:
                        sec_part = m_h1.group(1).strip()
            is_intl_extra = ("国际市场" in sec_part) or ("地缘政治" in sec_part)
            if is_intl_extra:
                errors.append(
                    f"sections[{i}]（{title or part}）位于“{sec_part}”，不属于必讲段落（美股/日韩股市/商品/地缘政治）；"
                    "“四、国际市场与商品”下的其它子节（如欧股、铜/有色金属等）不要选，请删除该段。"
                )
            else:
                topic_count += 1
            sec_out = {
                "kind": "topic",
                "part": part,
                "title": title,
                "anchor": anchor,
                "line": line_no,
                "narration": narration,
                "why_selected": why,
            }
            if anchor_ok and line_no == info["opening"]["line"]:
                errors.append(f"sections[{i}] 选到了开场“上一交易日”段落，请改选其他主题。")
            if anchor_ok and line_no <= 3:
                errors.append(f"sections[{i}] 的 anchor 落在文档标题行，请改选正文段落。")
            cleaned_sections.append(sec_out)

        # narration checks
        n_len = count_cn_chars(narration)
        if n_len < 30 or n_len > 95:
            errors.append(
                f"sections[{i}]（{title or part}）narration 长度 {n_len} 字，不符合 40—90 字要求，请重写到范围内。"
            )
        elif n_len < 40 or n_len > 90:
            warnings.append(f"sections[{i}] narration 长度 {n_len} 字，略超出 40—90 字目标")
        if not narration:
            errors.append(f"sections[{i}] 缺少 narration")
        adv = check_advice(narration)
        if adv:
            errors.append(
                f"sections[{i}]（{title or part}）narration 含有投资建议/仓位措辞 {adv}，请改成中性表述（可以留意/观察/关注）。"
            )
        cmt = [w for w in COMMENTARY_WORDS if w in narration]
        if cmt:
            errors.append(
                f"sections[{i}]（{title or part}）narration 含评论/分析措辞 {cmt}，"
                "只简述新闻本内容，不得出现影响/映射/提振/利好/利空/资金/情绪/建议等点评。"
            )
        bad_idx = check_index_points(narration)
        if bad_idx:
            errors.append(
                f"sections[{i}]（{title or part}）narration 违反指数表述规则，下列分句报出非上证指数点位：{bad_idx}。"
                "只有“上证指数”可报具体点位（且不是必须），其它指数只报涨跌方向"
                "（大涨/上涨/微涨/持平/微跌/下跌/大跌），涨幅数据仅在需要特别强调时才读。"
            )
        missing_nums = check_numbers(narration, panqian)
        if missing_nums:
            errors.append(
                f"sections[{i}]（{title or part}）narration 出现A原文没有的数字 {missing_nums}，只能使用A原文出现过的数字。"
            )
        if mandatory_key:
            pct = check_percent(narration)
            pct_max = 2 if mandatory_key == "commodity" else 1
            if len(pct) > pct_max:
                errors.append(
                    f"sections[{i}]（{title or part}）美股/日韩/商品段念了 {len(pct)} 个涨跌幅百分比 {pct}，"
                    "默认只报方向词（上涨/微涨/大涨/持平/下跌/微跌/大跌/高开高走/高开低走/高开震荡/低开高走/低开低走/低开震荡），"
                    f"最多保留 {pct_max} 个需要强调的数据。"
                )
        if why and not any(w in why for w in REVIEW_REF_WORDS):
            warnings.append(f"sections[{i}] why_selected 未明显引用当日复盘（B）")
        if not why:
            errors.append(f"sections[{i}] 缺少 why_selected（需说明与B中哪条收盘/实盘对比相关）")

    # mandatory presence
    for m in mandatory:
        if m["key"] not in seen_mandatory:
            errors.append(
                f"缺少必讲段落“{m['label']}”：必须加入A中“{m['part']}”的{m['label']}段落，"
                f"anchor 取自该段原文（如：{m['content_text'][:18]!r}…）。"
            )
    if topic_count > 3:
        errors.append(f"盘前新闻主题（“二、重大产业与政策”）有 {topic_count} 个，最多 3 个。")
    # “盘前”二字必须出现（首个盘前新闻主题 title 以“盘前”开头；无主题时可在 opening 自然提及）
    all_titles = [strip_md_bold(str(s.get("title", ""))) for s in sections if isinstance(s, dict)]
    if not any("盘前" in t for t in all_titles) and "盘前" not in llm_opening:
        errors.append("缺少“盘前”二字：请让首个盘前新闻主题的 title 以“盘前”开头（如“盘前要闻”）。")
    # 首个盘前新闻主题（topic）的 narration 必须以“盘前”二字开头（后续新闻不加）
    first_topic = next((s for s in cleaned_sections if s.get("kind") == "topic"), None)
    if first_topic is not None and not first_topic["narration"].startswith("盘前"):
        errors.append(
            "首个盘前新闻主题的 narration 必须以“盘前”二字开头（如“盘前，央行……”）；"
            "只有第一条加“盘前”，后续新闻主题不要加。"
        )

    closing = str(obj.get("closing", "")).strip()
    if closing:
        errors.append("不要输出 closing：解说完国际市场与商品、地缘政治后即结束，不加收尾评论。")

    # order: topic sections first, then mandatory in defined order
    ordered = list(cleaned_sections)
    for m in mandatory:
        if m["key"] in seen_mandatory:
            ordered.append(seen_mandatory[m["key"]])
    # 按文档行序排列，保证滚动单向（自上而下），避免来回跳跃；
    # 无锚点段（收尾）排最后
    ordered.sort(
        key=lambda s: (s.get("line") if s.get("line") is not None else 10**9, s["index"] if "index" in s else 0)
    )
    # 每段高亮 = 锚点行所在段落块（空行分隔）；收尾/无锚点不高亮
    for sec in ordered:
        s, e = hl_range(info["lines"], sec.get("line"))
        sec["hlStart"] = s
        sec["hlEnd"] = e
    o_line = info["opening"]["line"]
    o_start, o_end = hl_range(info["lines"], o_line)
    data = {
        "opening": {
            "kind": "opening",
            "part": "一、大势与宏观",
            "title": "上一交易日情况",
            "text": llm_opening,
            "source_text": opening_text,
            "anchor": opening_text[:22],
            "line": o_line,
            "hlStart": o_start,
            "hlEnd": o_end,
        },
        "sections": ordered,
        "checks": {
            "opening_valid": opening_valid,
            "topic_count": topic_count,
            "mandatory_keys": [m["key"] for m in mandatory if m["key"] in seen_mandatory],
        },
    }
    return {"errors": errors, "warnings": warnings, "data": data}


def must_key_index(mandatory: list[dict], key: str) -> int:
    for i, m in enumerate(mandatory):
        if m["key"] == key:
            return i
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true", help="regenerate even if script.json exists")
    ap.add_argument("--max-attempts", type=int, default=int(cfg("AGNES_SCRIPT_ATTEMPTS", "4")))
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    script_path = d / "script.json"
    if script_path.exists() and not args.force:
        old = read_json(script_path)
        print(f"[script] 已存在 {script_path}（{len(old.get('sections', []))} 段），使用 --force 可重新生成")
        return 0

    panqian = (d / "panqian.txt").read_text(encoding="utf-8")
    review = (d / "review.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    meta = read_json(d / "meta.json")
    info = analyze_panqian(panqian)
    print(
        f"[script] 开场行={info['opening']['line']}；必讲段落："
        + "、".join(f"{m['label']}(行{m['content_line']})" for m in info["mandatory"]),
        flush=True,
    )

    user_content = (
        "【盘前纪要原文开始】\n"
        + panqian
        + "\n【盘前纪要原文结束】\n\n"
        + "【当日复盘文件开始】\n"
        + review
        + "\n【当日复盘文件结束】\n\n"
        + "请严格按系统规则输出 JSON：sections = 可选 0—3 个“盘前”新闻主题（仅取“二、重大产业与政策”中当日对盘面有影响的新闻，"
        + "若无则省略）+ 必有 A中“四、国际市场与商品”下实际存在的必讲子节（美股、日韩股市、商品（原油/黄金，仅当A有该子节时）；该节其它子节如欧股、铜等不要选）+ 地缘政治；"
        + "opening.text 概括“上一交易日（…”或“昨日（…”整段核心意思（保留日期与成交额/涨跌停/炸板率/连板高度，"
        + "三大指数次要点位可概括）；narration 每段 40—90 字、只用A原文信息、只简述新闻本内容、不含任何评论与投资建议；"
        + "不要输出 closing；全篇按规则6 口语化，像跟朋友聊天，只陈述事实不加观点，不要报告/新闻腔；全篇不得出现任何语气词（哈/呢/哦/吧/啊/嘛/呀/啦等），直接收尾。"
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    started = time.time()
    last_errors: list[str] = []
    final: dict | None = None
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
    attempts_used = 0
    all_warnings: list[str] = []
    for attempt in range(1, args.max_attempts + 1):
        attempts_used = attempt
        print(f"[script] 第 {attempt}/{args.max_attempts} 次调用 Agnes…", flush=True)
        content, usage = agnes_chat(messages, max_tokens=3200, temperature=0.15)
        usage_total["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        usage_total["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        try:
            obj = extract_json_object(content)
        except Exception as e:  # noqa: BLE001
            last_errors = [f"模型输出不是合法 JSON：{e}"]
            print("[script] 校验未通过：", last_errors, flush=True)
            messages.append({"role": "assistant", "content": content})
            messages.append({
                "role": "user",
                "content": "你的输出不是合法 JSON。请只输出一个合法 JSON 对象，不要 Markdown 代码块或额外文字。",
            })
            continue
        report = validate_output(obj, panqian, review, info)
        all_warnings = report["warnings"]
        if not report["errors"]:
            final = report["data"]
            break
        last_errors = report["errors"]
        print(f"[script] 第 {attempt} 次输出校验未通过（{len(last_errors)} 项）：", flush=True)
        for e in last_errors:
            print("   -", e, flush=True)
        if attempt >= args.max_attempts:
            break
        messages.append({"role": "assistant", "content": content})
        feedback = (
            "上面的 JSON 未通过校验，问题如下：\n"
            + "\n".join(f"{i + 1}. {e}" for i, e in enumerate(last_errors))
            + "\n\n请逐条修正后，重新输出完整的 JSON 对象（不要解释、不要 Markdown 代码块），"
            "sections = 可选 0—3 个“盘前”新闻主题（仅“二、重大产业与政策”中对盘面有影响的，无则省略）"
            "+ 必有 A中“四、国际市场与商品”下实际存在的必讲子节（美股、日韩股市、商品（原油/黄金，仅当A有该子节时）；该节其它子节如欧股、铜等不要选）+ 地缘政治；不要输出 closing。"
        )
        messages.append({"role": "user", "content": feedback})

    if final is None:
        print("[script] 失败：多次重试后仍未通过校验：", file=sys.stderr)
        for e in last_errors:
            print("   -", e, file=sys.stderr)
        return 2

    # Attach line numbers / anchors for mandatory sections as authoritative values.
    for sec in final["sections"]:
        if sec["kind"] == "mandatory":
            for m in info["mandatory"]:
                if m["key"] == sec["mandatory_key"]:
                    sec["part"] = m["part"]
                    sec["line"] = sec["line"] or m["content_line"]
                    sec["block_lines"] = sorted(set(m["lines"]))
                    sec["label"] = m["label"]

    # 确定性去语气词（用户要求全片去掉所有语气词）：提示词已禁用，这里兜底清洗。
    if isinstance(final.get("opening"), dict) and final["opening"].get("text"):
        final["opening"]["text"] = strip_tone_words(final["opening"]["text"])
    for sec in final.get("sections") or []:
        if isinstance(sec, dict) and sec.get("narration"):
            sec["narration"] = strip_tone_words(sec["narration"])

    final["date"] = date
    final["title"] = meta.get("title") or (meta.get("doc_title", "") + "复盘")
    final["llm"] = {
        "model": cfg("AGNES_MODEL", "agnes-3.0-flash"),
        "base_url": cfg("AGNES_BASE_URL", "https://api.agnes-ai.cn/v1"),
        "attempts": attempts_used,
        "elapsed_sec": round(time.time() - started, 2),
        "usage": usage_total,
        "warnings": all_warnings,
    }
    final["validation"] = {
        "passed": True,
        "opening_valid": True,
        "anchors": [
            {"line": s["line"], "anchor": s["anchor"], "exact": s["anchor"] in panqian}
            for s in final["sections"]
        ],
        "mandatory": [m["label"] for m in info["mandatory"]],
        "topic_count": sum(1 for s in final["sections"] if s["kind"] == "topic"),
    }
    write_json(script_path, final)
    print(f"[script] 校验通过并写入 {script_path}")
    print(f"[script] 开场概括：{final['opening']['text'][:40]}…")
    for i, s in enumerate(final["sections"], 1):
        print(
            f"[script]   段落{i} [{s['kind']}] {s['title']} | 行{s['line']} | anchor={s['anchor'][:24]} | {len(s['narration'])}字\n"
            f"           {s['narration']}\n           why: {s['why_selected']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
