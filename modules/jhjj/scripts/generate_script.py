# -*- coding: utf-8 -*-
"""Use Agnes 3.0 Flash + the same-day 竞价分析 docx to select jingjia sections and write narration.

Usage: python scripts/generate_script.py --date 20261225 [--force]

Inputs : data/<date>/jingjia.txt, data/<date>/review.txt, data/<date>/jjlive.json, data/<date>/meta.json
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
REVIEW_REF_WORDS = ["实盘", "收盘", "复盘", "竞价", "开盘", "盘中", "当日", "对照", "跌幅", "涨幅"]

# 连板语义冲突：doc 用“2进3/1进2”，zt CSV 用“4天4板/5天4板”，解说一律不引用这两种表述
CONFLICT_LIANBAN_RE = re.compile(r"\d+\s*[进]\s*\d+|\d+\s*天\s*\d+\s*板")

SYSTEM_PROMPT = """你是A股集合竞价复盘短视频的文稿策划。你会收到三份材料：
A.【竞价分析原文】：视频画面中滚动展示的文档（一、竞价数据 ~ 六、总结），也是解说词的唯一事实来源。
B.【当日复盘文件】：包含当日真实收盘数据与盘中表现，只用于判断A中哪些竞价内容与当日盘面最相关（把判断依据写进 why_selected），不得作为解说词的事实来源。
C.【竞价封单数据】：竞价涨停/竞价跌停/竞价统计（来自解析 CSV），用于 jjlive 佐证段核对数字，不得编造。

严格遵守以下规则：
1. opening.text 基于A中“一、竞价数据”概括核心意思，不要求逐字照念：必须保留“竞价涨停家数、竞价跌停家数、竞价上涨、竞价涨停总封单、上证指数开盘情况”等关键信息（如：竞价涨停3家、跌停10家、上涨1885家、总封单12.10亿元、上证指数开盘微跌）；不得编造任何数字；不得引用B。指数只播报上证指数开盘情况（用方向词），不要播报全A指数、深证、创业板、科创50、北证50等其它指数；播报完上证指数后 opening 直接结束，下一段就是竞价涨停，两者之间不要加入其它指数或额外内容。
2. 指数表述规则（贯穿 opening 与所有 narration）：只有“上证指数”允许报具体点位（且不是必须），其它任何指数（深证成指、创业板指、科创50、北证50、全A指数、道指、纳指、恒生等）一律不报具体点位；opening 段除上证指数外不要播报任何其它指数；描述涨跌一律优先使用方向词“大涨/上涨/微涨/持平/微跌/下跌/大跌”，只有需要特别强调某个涨幅时才读涨幅百分比（例如“科创50指数开盘-1.02%”）。
3. sections 顺序固定，共 2 段：
   （1）第1段：A中“二、整体情绪”段落；
   （2）第2段：A中“六、总结”段落。
   不要输出“三、盘前热竞价表现”“四、核心热点解析”“五、竞价异动与风险信号”的段落（讲完整体情绪直接讲总结）。
4. 每段字段要求：
   - part：A中对应的一级标题（如“二、整体情绪”“六、总结”），去掉首尾空格；
   - title：不超过10个字的小标题，不含标点；
   - anchor：从该段核心原文行开头截取的连续 10—20 个字，必须与A原文逐字一致（不改字、不改标点、不加省略号）；
   - narration：50—110 个汉字的口语化解说（建议控制在 60—95 字，避免超长；风格必须符合规则6），只能使用A原文该主题内的信息；遵守规则2的指数表述要求；不得引用B中的收盘数字；不得编造任何数字、涨跌幅、因果；不得出现“建议买入/建议卖出/建议关注/建议加仓/建议减仓/推荐/回避/半仓/满仓/空仓/加仓/减仓/止盈/止损/建仓/抄底/买入/卖出/目标价”等投资建议或仓位措辞，需要表达倾向时用“可以留意、观察、关注”等中性表述；不得使用“X进X”“X天X板”等连板语义表述；
   - why_selected：一句话说明与B中哪条收盘数据或当日盘面相关（只写在这里，不要写进 narration）。
5. jjlive 两段（竞价涨停/竞价跌停佐证，画面切到“竞价封单”标签展示对应子表）：
   - limit_up.narration：基于A中提及竞价涨停个股（如“广东鸿图（002101）（机器人）竞价涨幅10.01%实现2进3”）的原文概括，说明竞价涨停家数与前排个股；50—110 字（建议 60—90 字）；数字必须与C中竞价涨停子表一致（家数即可），不得使用“X进X”表述；
   - limit_down.narration：基于A中提及竞价跌停个股（如“盈新发展（000620）（芯片）竞价跌幅-9.73%封跌停”）的原文概括，说明竞价跌停家数与风险；50—110 字（建议 60—90 字）；数字必须与C中竞价跌停子表一致（家数即可）；
   - 重要：limit_up / limit_down 的 narration 一律不得念任何个股的涨跌幅百分比（如“涨幅10.01%”“跌幅-10.71%”）。涨跌幅只显示在画面表格里，解说词只讲“涨停3家、分别是…”“跌停10家、集中在…板块”这类家数+个股/板块描述，把涨跌幅留给画面。
   - 各自 anchor：A原文中提及对应个股的连续 10—20 个字，逐字一致；
   - 各自 why_selected：说明与B/当日盘面相关的一句。
6. 口语化要求（贯穿 opening 与所有 narration）：像跟股民朋友聊天那样说，不要写成研究报告或新闻稿。
   - 多用短句，一句尽量不超过 25 字，少用长定语与“的”字堆叠；
   - 少用或不用书面连接词（然而、因此、同时、此外、与此同时、从而、进而、综上、鉴于），可用“不过、而且、你看、其实、说白了、另外、那、再说”等口语连接；
   - 少用或不用公文化词汇（显示、表明、呈现、体现、彰显、展现、进一步、显著、明显、较为、较强、充分、有效、依然、尚未、有待、结构、动能、合力、承接、托底、压制、退潮、分歧），尽量换成大白话；
   - 可加“咱们、你注意、先看看、说说、说白了”等口语引导；全片禁止使用任何语气词（哈、呢、哦、吧、啊、嘛、哟、咯、呀、哇、耶、呐、咧、嘞、喽、喔、唉、哎、嗯、唔、呃、呗、啦、诶），一律直接收尾，不加语气词、不加“哈”“啊”等收尾。
   - 禁止“其一…其二…”“首先…其次…”“一方面…另一方面…”列点排比，禁止“是…的”判断句堆叠，禁止“这显示出/这表明”。
7. 只输出一个 JSON 对象，不要 Markdown 代码块，不要任何解释。结构：
{"opening":{"text":"…"},
 "sections":[{"part":"…","title":"…","anchor":"…","narration":"…","why_selected":"…"}],
 "jjlive":{"limit_up":{"title":"竞价涨停","anchor":"…","narration":"…","why_selected":"…"},
           "limit_down":{"title":"竞价跌停","anchor":"…","narration":"…","why_selected":"…"}}}"""


# ---------------------------------------------------------------------------
# Jingjia structure analysis
# ---------------------------------------------------------------------------

SECTION_ORDER = ["一", "二", "三", "四", "五", "六"]
SECTION_LABELS = {
    "一": "竞价数据",
    "二": "整体情绪",
    "三": "盘前热竞价表现",
    "四": "核心热点解析",
    "五": "竞价异动与风险信号",
    "六": "总结",
}


def analyze_jingjia(text: str) -> dict:
    """按 “X、标题” 一级标题切分文档，识别各节行区间与标题行。"""
    lines = text.replace("\r\n", "\n").split("\n")
    h_re = re.compile(r"^\s*([一二三四五六])\s*、\s*(.*?)\s*$")
    sections: dict[str, dict] = {}
    cur_key = None
    for idx, raw in enumerate(lines, start=1):
        m = h_re.match(raw)
        if m:
            cur_key = m.group(1)
            sections[cur_key] = {
                "key": cur_key,
                "label": SECTION_LABELS.get(cur_key, ""),
                "heading": m.group(2),
                "heading_line": idx,
                "content_lines": [],  # (line, text)
            }
            continue
        if cur_key and raw.strip():
            sections[cur_key]["content_lines"].append((idx, raw))

    title_line = None
    for idx, raw in enumerate(lines, start=1):
        if raw.strip() and not raw.strip().startswith(("一、", "二、", "三、", "四、", "五、", "六、")):
            title_line = idx
            break

    opening = None
    if "一" in sections:
        s = sections["一"]
        opening = {
            "line": s["heading_line"],
            "text": "\n".join(t for _, t in s["content_lines"]),
            "first_content_line": s["content_lines"][0][0] if s["content_lines"] else s["heading_line"],
            "block": [s["heading_line"]]
            + [ln for ln, _ in s["content_lines"]]
            + ([] if not s["content_lines"] else []),
        }
    closing = None
    if "六" in sections:
        s = sections["六"]
        closing = {
            "line": s["heading_line"],
            "text": "\n".join(t for _, t in s["content_lines"]),
            "first_content_line": s["content_lines"][0][0] if s["content_lines"] else s["heading_line"],
        }
    return {
        "lines": lines,
        "title_line": title_line,
        "sections": sections,
        "opening": opening,
        "closing": closing,
    }


def section_block(lines: list[str], section: dict) -> tuple[int, int]:
    """某节整体行区间（标题行到最后一个内容行），用于整节高亮。"""
    start = section["heading_line"]
    end = start
    if section["content_lines"]:
        end = section["content_lines"][-1][0]
    return start, end


def paragraph_block(lines: list[str], line_no: int) -> tuple[int, int]:
    """line_no 所在段落块 [start, end]（1-based 闭区间，空行分隔）。"""
    idx = line_no - 1
    start = idx
    while start > 0 and lines[start - 1].strip():
        start -= 1
    end = idx
    while end < len(lines) - 1 and lines[end + 1].strip():
        end += 1
    return start + 1, end + 1


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def count_cn_chars(s: str) -> int:
    return len(re.sub(r"\s+", "", s))


# 语气词黑名单：全片禁用（用户要求去掉所有语气词）。
# 删除后可能残留悬空/重复标点，strip_tone_words 一并清理。
# 含语气字但属专名/实词的词需保护，避免误伤「哈药股份」「酒吧」等。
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
    """确定性删除语气词，并清理删除后产生的悬空/重复标点。

    用于 LLM 输出通过校验后的兜底清洗：保证落盘的 narration 不含任何语气词，
    即使模型在提示词约束下仍偶发使用。
    """
    if not text:
        return text
    saved: list[str] = []

    def _prot(m):
        saved.append(m.group(0))
        return f"\x00{len(saved) - 1}\x00"

    masked = _TONE_PROTECT_RE.sub(_prot, text)
    out = _TONE_RE.sub("", masked)
    if out == masked:
        return text
    # 重复标点折叠：，， → ，
    out = re.sub(r"([，、；：])\1+", r"\1", out)
    out = re.sub(r"([。！？])\1+", r"\1", out)
    # 连接性标点后紧跟句末标点：，。 → 。
    out = re.sub(r"[，、；：]+(?=[。；！？])", "", out)
    # 首尾悬空标点
    out = re.sub(r"(^|(?<=[。！？；：\n]))[，、；：]+", "", out)
    out = re.sub(r"[，、；：]+$", "", out)
    return _TONE_PH_RE.sub(lambda m: saved[int(m.group(1))], out)


# 开场措辞确定性替换（用户指定）：「咱们先看今天竞价」→「咱们来看今天竞价」。
OPENING_PHRASE_OLD = "咱们先看今天竞价"
OPENING_PHRASE_NEW = "咱们来看今天竞价"


def _replace_opening_phrase(text: str) -> str:
    """把 opening 解说文本中的指定措辞替换为用户要求的版本（LLM 偶发生成旧措辞时兜底）。"""
    if not text:
        return text
    return text.replace(OPENING_PHRASE_OLD, OPENING_PHRASE_NEW)


def digits_in(s: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", s.replace(",", "").replace("，", ""))


def check_numbers(text: str, source: str) -> list[str]:
    src = source.replace(",", "").replace("，", "")
    missing = []
    for tok in digits_in(text):
        if tok not in src:
            missing.append(tok)
    return missing


def check_advice(text: str) -> list[str]:
    return [w for w in ADVICE_WORDS if w in text]


# 指数表述规则：仅“上证指数”可报具体点位，其它指数一律只报涨跌方向
SH_INDEX_NAMES = ["上证指数", "上证综指", "上证", "沪指"]
NON_SH_INDEX_NAMES = [
    "深证成指", "深成指", "深证", "创业板指", "创业板", "科创50", "北证50",
    "全A指数", "沪深300", "道指", "道琼斯", "纳指", "纳斯达克", "标普500", "标普",
    "恒生", "日经", "韩国", "KOSPI", "KOSDAQ", "DAX", "富时",
]
POINT_NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*点")
CLAUSE_SPLIT_RE = re.compile(r"[，。；、！？?!;…%\n]")


def _is_point_like(tok: str) -> bool:
    try:
        return float(tok) >= 1000
    except ValueError:
        return False


def check_index_points(text: str) -> list[str]:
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


def check_lianban_conflict(text: str) -> list[str]:
    return CONFLICT_LIANBAN_RE.findall(text)


def check_percent(text: str) -> list[str]:
    """返回文本中出现的涨跌幅百分比片段（如 10.01%、-10.71%）。"""
    return re.findall(r"[-\d.]+%", text)


OPENING_CORE_WORDS = ["涨停", "跌停", "上涨", "封单", "开盘"]


def validate_opening(llm_opening: str, doc_text: str, opening_section: dict) -> list[str]:
    errs: list[str] = []
    n = count_cn_chars(llm_opening)
    if not (25 <= n <= 175):
        errs.append(
            f"opening.text 概括后 {n} 字，需控制在 25—175 字："
            "保留竞价涨停/跌停家数、竞价上涨、涨停总封单、上证指数开盘情况等关键信息。"
        )
    if not any(w in llm_opening for w in OPENING_CORE_WORDS):
        errs.append("opening.text 需保留至少一项关键信息（涨停/跌停/上涨/封单/开盘）。")
    # 指数：opening 只播报上证指数开盘情况，不播报全A指数等其它指数；
    # 播报完上证指数后直接进入竞价涨停（下一段），两者之间不插入其它内容。
    if not any(w in llm_opening for w in SH_INDEX_NAMES):
        errs.append(
            "opening.text 必须播报上证指数开盘情况（如“上证指数开盘微跌”）；"
            "用上证指数替代全A指数，播报完后直接进入竞价涨停。"
        )
    other_idx = [w for w in NON_SH_INDEX_NAMES if w in llm_opening]
    if other_idx:
        errs.append(
            f"opening.text 不要播报其它指数 {other_idx}：只播报上证指数开盘情况，"
            "播报完上证指数后直接开始竞价涨停，不要插入全A指数/深证/创业板/科创50/北证50等其它内容。"
        )
    miss = check_numbers(llm_opening, opening_section["text"])
    if miss:
        errs.append(
            f"opening.text 出现“一、竞价数据”没有的数字 {miss}，只能概括该节内容，不要把其它节内容写进 opening。"
        )
    adv = check_advice(llm_opening)
    if adv:
        errs.append(f"opening.text 含投资建议/仓位措辞 {adv}，请改为中性表述。")
    bad = check_index_points(llm_opening)
    if bad:
        errs.append(f"opening.text 违反指数表述规则，下列分句报出非上证指数点位：{bad}。")
    lianban = check_lianban_conflict(llm_opening)
    if lianban:
        errs.append(f"opening.text 含连板语义表述 {lianban}，请改用“竞价涨停/竞价跌停家数”等中性表述。")
    return errs


def validate_narration(narration: str, part: str, doc_text: str, csv_text: str, *, jjlive: bool) -> list[str]:
    errs: list[str] = []
    n = count_cn_chars(narration)
    if n < 40 or n > 138:
        errs.append(f"（{part}）narration 长度 {n} 字，不符合 50—110 字要求（可接受上限 138）。")
    adv = check_advice(narration)
    if adv:
        errs.append(f"（{part}）narration 含投资建议/仓位措辞 {adv}，请改为中性表述。")
    bad = check_index_points(narration)
    if bad:
        errs.append(f"（{part}）narration 违反指数表述规则：{bad}。")
    lianban = check_lianban_conflict(narration)
    if lianban:
        errs.append(f"（{part}）narration 含连板语义表述 {lianban}，请删除（改用“竞价涨停/跌停”等）。")
    miss = check_numbers(narration, doc_text)
    if miss:
        errs.append(f"（{part}）narration 出现A原文没有的数字 {miss}。")
    if jjlive:
        # 涨停/跌停佐证段：不念个股涨跌幅百分比（画面表格已显示，解说词只讲家数+个股/板块）
        pct = check_percent(narration)
        if pct:
            errs.append(
                f"（{part}）jjlive 佐证段念了涨跌幅百分比 {pct}，请全部删除："
                "涨跌幅只显示在画面表格，解说词只讲家数与个股/板块。"
            )
        # jjlive 佐证段：数字必须与画面数据（CSV）一致（交集校验）
        miss_csv = check_numbers(narration, csv_text)
        if miss_csv:
            errs.append(
                f"（{part}）jjlive 佐证段数字 {miss_csv} 未在竞价封单数据(C)中出现；"
                "竞价涨停/跌停段的数字必须与画面子表一致（涨幅、家数），不能只来自文档。"
            )
    return errs


def locate_anchor(info: dict, anchor: str) -> int | None:
    for ln, raw in enumerate(info["lines"], start=1):
        if anchor and anchor in raw:
            return ln
    return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

_AUCTION_NUM_KEYS = [
    ("竞价涨停家数", "竞价涨停"),
    ("竞价跌停家数", "竞价跌停"),
    ("竞价上涨", "竞价上涨"),
]


def _ensure_auction_numbers(script: dict, stats: dict) -> dict:
    """确定性兜底：把竞价关键数字补进 opening.text（若缺失）。

    仅当 LLM 输出漏掉某数字时，在 opening 末尾追加「，竞价XX N家」。
    数字取自已解析的竞价统计（stats），保证与画面/数据一致，
    使下游 consistency C4（竞价指标一致，fatal）恒通过。
    """
    opening = script.get("opening") or {}
    text = opening.get("text") or ""
    add = []
    for key, label in _AUCTION_NUM_KEYS:
        raw = str(stats.get(key, ""))
        num = ""
        m = re.match(r"(\d+)", raw)
        if m:
            num = m.group(1)
        if num and num not in text:
            add.append(f"{label}{num}家")
    if add and text:
        opening["text"] = text + "，" + "、".join(add)
        script["opening"] = opening
        print(f"[script] 确定性补齐 opening 竞价数字: {add}", flush=True)
    return script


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
        print(f"[script] 已存在 {script_path}（{len(old.get('segments', []))} 段），使用 --force 可重新生成")
        return 0

    doc_text = (d / "jingjia.txt").read_text(encoding="utf-8")
    review = (d / "review.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    meta = read_json(d / "meta.json")
    jjlive = read_json(d / "jjlive.json")
    info = analyze_jingjia(doc_text)

    # CSV 原文（交集校验用）：拼接解析 CSV + 封单 CSV 原文
    csv_text = ""
    csv_path = d / "analyz_jj.csv"
    if csv_path.exists():
        csv_text += csv_path.read_text(encoding="utf-8-sig")
    zt_path = d / "zt.csv"
    if zt_path.exists():
        csv_text += zt_path.read_text(encoding="utf-8-sig")

    if info["opening"] is None:
        raise RuntimeError("未找到“一、竞价数据”节")
    print(f"[script] 节区间：{', '.join(k + ':' + str(v['heading_line']) for k, v in info['sections'].items())}", flush=True)

    user_content = (
        "【竞价分析原文开始】\n"
        + doc_text
        + "\n【竞价分析原文结束】\n\n"
        + "【竞价封单数据】\n"
        + "竞价涨停：" + "；".join(f"{s['name']}({s['code']}) 涨幅{s['change_percent']}%" for s in jjlive["daban"]["limitUpStocks"]) + "\n"
        + "竞价跌停：" + "；".join(f"{s['name']}({s['code']}) 涨幅{s['change_percent']}%" for s in jjlive["daban"]["limitDownStocks"]) + "\n"
        + "竞价统计：" + "；".join(f"{k}={v}" for k, v in jjlive["daban"]["stats"].items()) + "\n\n"
        + "【当日复盘文件开始】\n"
        + review
        + "\n【当日复盘文件结束】\n\n"
        + "请严格按系统规则输出 JSON：opening.text 指数只播报上证指数开盘情况（不要播报全A指数/深证/创业板/科创50/北证50），播报完上证指数后直接结束，下一段是竞价涨停；"
        + "sections 共 2 段 = 整体情绪 + 总结（不要输出盘前热竞价表现/核心热点解析/竞价异动与风险信号）；"
        + "jjlive 两段为竞价涨停/竞价跌停佐证（数字与竞价封单数据一致，只讲家数+个股/板块，不念任何个股涨跌幅百分比）；"
        + "narration 每段 50—110 字、只用A原文信息、不含投资建议；全篇按规则6 口语化，像跟朋友聊天，不要报告/新闻腔。"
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
        content, usage = agnes_chat(messages, max_tokens=3600, temperature=0.15)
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
        report = validate_output(obj, doc_text, csv_text, review, info, jjlive, meta)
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
            + "\n\n请逐条修正后，重新输出完整的 JSON 对象（不要解释、不要 Markdown 代码块）。"
        )
        messages.append({"role": "user", "content": feedback})

    if final is None:
        print("[script] 失败：多次重试后仍未通过校验：", file=sys.stderr)
        for e in last_errors:
            print("   -", e, file=sys.stderr)
        return 2

    final["date"] = date
    final["title"] = meta.get("title") or f"{date[:4]}年{date[4:6]}月{date[6:8]}日 A股竞价复盘"
    # 确定性兜底：确保 opening 保留竞价关键数字（LLM 限流下可能丢精确值，
    # 会触发下游 consistency C4 致命门禁）。仅在缺失时追加，数字取自解析数据。
    final = _ensure_auction_numbers(final, jjlive["daban"].get("stats") or {})
    # 确定性去语气词：全片禁止任何语气词（用户要求）。提示词规则6已约束 LLM，
    # 这里再兜底清洗，保证落盘文本不含 哈/呢/哦/吧/啊 等，直接收尾。
    stripped: list[str] = []
    for obj in (final.get("opening"),):
        if isinstance(obj, dict) and obj.get("text"):
            clean = strip_tone_words(obj["text"])
            if clean != obj["text"]:
                stripped.append(f"opening:{obj['text']} -> {clean}")
                obj["text"] = clean
    for s in final.get("segments", []):
        if not isinstance(s, dict):
            continue
        txt = s.get("narration")
        if txt:
            clean = strip_tone_words(txt)
            if clean != txt:
                stripped.append(f"{s.get('kind')}:{txt} -> {clean}")
                s["narration"] = clean
        if s.get("kind") == "opening" and s.get("text"):
            clean = strip_tone_words(s["text"])
            if clean != s["text"]:
                s["text"] = clean
    if stripped:
        print("[script] 已删除语气词：", flush=True)
        for line in stripped:
            print(f"    {line}", flush=True)
    # 确定性替换开场措辞（用户指定）：「咱们先看今天竞价」→「咱们来看今天竞价」。
    # opening.text 与 opening 段 text 都可能出现（二者同源），都替换保证落盘一致。
    replaced_opening: list[str] = []
    _op = final.get("opening")
    if isinstance(_op, dict) and _op.get("text"):
        n = _replace_opening_phrase(_op["text"])
        if n != _op["text"]:
            replaced_opening.append(f"opening.text: {_op['text'][:30]} -> {n[:30]}")
            _op["text"] = n
    for s in final.get("segments", []):
        if isinstance(s, dict) and s.get("kind") == "opening" and s.get("text"):
            n = _replace_opening_phrase(s["text"])
            if n != s["text"]:
                s["text"] = n
    if replaced_opening:
        print("[script] 开场措辞替换：", flush=True)
        for line in replaced_opening:
            print(f"    {line}", flush=True)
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
        "anchors": [
            {"line": s["line"], "anchor": s["anchor"], "exact": s["anchor"] in doc_text}
            for s in final["segments"]
        ],
    }
    write_json(script_path, final)
    print(f"[script] 校验通过并写入 {script_path}")
    print(f"[script] 开场概括：{final['opening']['text'][:40]}…")
    for i, s in enumerate(final["segments"], 1):
        narration = s.get("narration") or s.get("text", "")
        print(
            f"[script]   段落{i} [{s['kind']}] {s['title']} | view={s['view']}"
            f"{' | ' + s['table'] + ' #' + (s['rowCode'] or '') if s['view'] == 'jjlive' else ' | 行' + str(s['line'])}"
            f" | {len(narration)}字\n"
            f"           {narration}\n           why: {s.get('why_selected', '')}"
        )
    return 0


def validate_output(obj: dict, doc_text: str, csv_text: str, review: str, info: dict, jjlive: dict, meta: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(obj, dict):
        return {"errors": ["输出不是 JSON 对象"], "warnings": [], "data": None}

    op = obj.get("opening")
    llm_opening = str(op.get("text", "")).strip() if isinstance(op, dict) else ""
    opening_valid = True
    if not llm_opening:
        opening_valid = False
        errors.append("缺少 opening.text：请基于“一、竞价数据”概括核心意思。")
    else:
        for e in validate_opening(llm_opening, doc_text, info["opening"]):
            opening_valid = False
            errors.append(e)

    raw_sections = obj.get("sections")
    if not isinstance(raw_sections, list):
        raw_sections = []
    cleaned: list[dict] = []
    seen_kind: dict[str, dict] = {}
    for i, sec in enumerate(raw_sections):
        if not isinstance(sec, dict):
            errors.append(f"sections[{i}] 不是对象")
            continue
        part = str(sec.get("part", "")).strip()
        title = str(sec.get("title", "")).strip()
        anchor = str(sec.get("anchor", "")).strip().strip("“”\"'")
        narration = str(sec.get("narration", "")).strip()
        why = str(sec.get("why_selected", "")).strip()

        line_no = locate_anchor(info, anchor)
        anchor_ok = bool(anchor) and anchor in doc_text and line_no is not None
        if not anchor_ok:
            errors.append(f"sections[{i}]（{title or part}）的 anchor 未能在A原文逐字找到：{anchor[:30]!r}。")
        elif not (10 <= len(anchor) <= 26):
            warnings.append(f"sections[{i}] anchor 长度 {len(anchor)} 不在 10—20 字建议范围")

        # 分类：只允许“二、整体情绪”与“六、总结”两段
        if "整体情绪" in part:
            kind = "sentiment"
            mandatory_label = "整体情绪"
        elif "总结" in part:
            kind = "summary"
            mandatory_label = "总结"
        else:
            errors.append(
                f"sections[{i}]（{title}）的 part 不在允许范围：{part!r}；"
                "只允许“二、整体情绪”“六、总结”两段。"
            )
            continue

        if kind in seen_kind:
            errors.append(f"必讲段落“{mandatory_label}”重复出现，只保留一段。")
            continue
        seen_kind[kind] = True

        if not narration:
            errors.append(f"sections[{i}] 缺少 narration")
        else:
            for e in validate_narration(narration, part, doc_text, csv_text, jjlive=False):
                errors.append(e)
        if not why:
            errors.append(f"sections[{i}] 缺少 why_selected")
        elif not any(w in why for w in REVIEW_REF_WORDS):
            warnings.append(f"sections[{i}] why_selected 未明显引用当日复盘（B）")

        s, e = paragraph_block(info["lines"], line_no) if line_no else (None, None)
        cleaned.append({
            "kind": kind,
            "part": part,
            "title": title,
            "anchor": anchor,
            "line": line_no,
            "narration": narration,
            "why_selected": why,
            "view": "jingjia",
            "table": None,
            "rowCode": None,
            "hlStart": s,
            "hlEnd": e,
        })

    # 必讲存在性：二、整体情绪 + 六、总结
    for label, key in (("整体情绪", "sentiment"), ("总结", "summary")):
        if key not in seen_kind:
            errors.append(f"缺少必讲段落“{label}”：必须加入A中对应一节（如 “二、整体情绪”“六、总结”）。")

    # jjlive 佐证
    jj = obj.get("jjlive")
    jj_segments: list[dict] = []
    if not isinstance(jj, dict):
        errors.append("缺少 jjlive 对象（limit_up / limit_down 两段佐证）。")
    else:
        for key, label, stocks in (
            ("limit_up", "竞价涨停", jjlive["daban"]["limitUpStocks"]),
            ("limit_down", "竞价跌停", jjlive["daban"]["limitDownStocks"]),
        ):
            sub = jj.get(key)
            if not isinstance(sub, dict):
                errors.append(f"缺少 jjlive.{key} 段。")
                continue
            narration = str(sub.get("narration", "")).strip()
            anchor = str(sub.get("anchor", "")).strip().strip("“”\"'")
            why = str(sub.get("why_selected", "")).strip()
            title = str(sub.get("title", "")).strip() or label
            line_no = locate_anchor(info, anchor)
            anchor_ok = bool(anchor) and anchor in doc_text and line_no is not None
            if not anchor_ok:
                errors.append(f"jjlive.{key} 的 anchor 未能在A原文逐字找到：{anchor[:30]!r}。")
            elif stocks and not any(s["name"] in anchor or s["code"] in anchor for s in stocks):
                errors.append(f"jjlive.{key} 的 anchor 未提及对应 {label} 个股（{stocks[0]['name']} {stocks[0]['code']}）。")
            if not narration:
                errors.append(f"jjlive.{key} 缺少 narration")
            else:
                for e in validate_narration(narration, label, doc_text, csv_text, jjlive=True):
                    errors.append(e)
            if not why:
                errors.append(f"jjlive.{key} 缺少 why_selected")
            # 目标行：narration 提到的涨停/跌停股优先，否则取第一只
            target = None
            for s in stocks:
                if s["name"] in narration or s["code"] in narration:
                    target = s
                    break
            if target is None and stocks:
                target = stocks[0]
            if target is None:
                errors.append(f"jjlive.{key} 无对应 {label} 个股数据（CSV 为空）。")
                continue
            s, e = (None, None)  # jjlive 段不在文档内高亮
            jj_segments.append({
                "kind": "jjlive",
                "part": label,
                "title": title,
                "anchor": anchor,
                "line": line_no,
                "narration": narration,
                "why_selected": why,
                "view": "jjlive",
                "table": "daban",
                "rowCode": target["code"],
                "hlStart": s,
                "hlEnd": e,
            })

    if errors:
        return {"errors": errors, "warnings": warnings, "data": None}

    # 组装最终顺序：opening → jjlive(涨停/跌停) → 整体情绪 → 总结
    opening_section = info["opening"]
    opening_seg = {
        "kind": "opening",
        "part": "一、竞价数据",
        "title": "竞价数据概览",
        "text": llm_opening,
        "source_text": opening_section["text"],
        "anchor": info["lines"][opening_section["first_content_line"] - 1].strip()[:22],
        "line": opening_section["first_content_line"],
        "hlStart": None,
        "hlEnd": None,
        # 开场即显示“竞价封单”标签页（第三列竞价分析：竞价统计+涨停/跌停子表），
        # 随解说逐项高亮竞价统计数据；讲完竞价跌停后再切回“文档系统→竞价分析”。
        "view": "jjlive",
        "table": "daban",
        "rowCode": None,
    }
    # 只保留 二、整体情绪 + 六、总结
    sentiment = next(s for s in cleaned if s["kind"] == "sentiment")
    summary = next(s for s in cleaned if s["kind"] == "summary")
    doc_segments = [sentiment, summary]

    # 文档滚动单向校验（jingjia 段的 line 严格递增）
    jingjia_lines = [s["line"] for s in doc_segments if s.get("line")]
    jj_all = [opening_seg["line"]] + jingjia_lines
    for a, b in zip(jj_all, jj_all[1:]):
        if a is not None and b is not None and b <= a:
            errors.append(f"jingjia 段文档行序不是单向递增：{a} -> {b}，请调整主题选择，保证画面自上而下滚动。")
    if errors:
        return {"errors": errors, "warnings": warnings, "data": None}

    segments = [opening_seg] + jj_segments + doc_segments
    for idx, seg in enumerate(segments):
        seg["index"] = idx
        if seg["kind"] == "opening":
            seg["chapter"] = "竞价数据"
        else:
            seg["chapter"] = seg["title"]
    return {
        "errors": [],
        "warnings": warnings,
        "data": {
            "opening": opening_seg,
            "sections": doc_segments,
            "jjlive": jj_segments,
            "segments": segments,
            "checks": {
                "opening_valid": opening_valid,
                "sections": [s["title"] for s in doc_segments],
                "jjlive_keys": [s["title"] for s in jj_segments],
            },
        },
    }


if __name__ == "__main__":
    raise SystemExit(main())
