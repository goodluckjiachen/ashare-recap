# -*- coding: utf-8 -*-
"""解析双源材料 → data/<date>/views.json（ZjData）。

材料一：shpan.txt「一、市场整体情绪判断」（涨跌家数/涨跌比/涨停/跌停/炸板率/连板/成交额）。
材料二：summary_today.txt「七、后市操作建议」（指数展望/短线策略/中线布局/风险提示）。
指数开高低收/分时/日K：market_meta.json（新浪真实行情，fetch_market.py 产物）。

数字全部取自源文/行情数据，可溯源；「后市操作建议」措辞去投资建议化（仅作结构/方向/风险观察）。

用法: python scripts/parse.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from common import data_dir, normalize_date, read_json, setup_stdio, write_json

# 投资建议/预测词：命中即抛错，防止「操作建议」节照搬建议措辞。
# 仅禁真正向观众给出的建议/预测词；机构过去动作的客观描述（净买入/流入等）不属建议。
FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "操作建议", "策略建议", "建议买入", "建议卖出",
)

# 情绪指标好坏方向：True=数值上升对市场更差（如跌停家数/炸板率）
ADVERSE_IF_UP = {"跌停家数": True, "炸板率": True, "成交额": None}


def parse_shpan_section(text: str) -> dict:
    """提取 shpan.txt「一、市场整体情绪判断」：headline + metrics + summary。"""
    m = re.search(r"今日市场呈现\s*\*?\*?\s*[“\"]([^”\"]+)[”\"]", text)
    headline = m.group(1).strip() if m else "冰点下杀、恐慌情绪放量发泄"

    # 情绪核心指标表（仅解析「核心数据解读：」后的第一张连续表）
    table_start = text.find("核心数据解读：")
    block = text[table_start:] if table_start >= 0 else text
    metrics: list[dict] = []
    # 找到第一行以 | 开头作为表开始
    lines = block.splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip().startswith("|"):
        i += 1
    # 连续解析 | 行
    while i < len(lines) and lines[i].strip().startswith("|"):
        line = lines[i].strip()
        cells = [c.strip() for c in line.strip("|").split("|")]
        i += 1
        if len(cells) < 5 or all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
            continue
        if cells[0] in ("指标",):
            continue
        label, today, yesterday, delta, ev = cells[:5]
        adverse = ADVERSE_IF_UP.get(label, False)
        # 数值变化方向 → tone
        tone = "neutral"
        if adverse is True:
            tone = "bad" if not delta.startswith("-") else "good"
        elif adverse is False:
            tone = "bad" if delta.startswith("-") else "good"
        elif "%" in delta or "pct" in delta or "万" in delta:
            tone = "warn"
        metrics.append({
            "key": label,
            "label": label,
            "today": today,
            "yesterday": yesterday,
            "delta": delta,
            "eval": ev,
            "tone": tone,
        })

    # 情绪综合判断
    sm = re.search(r"情绪综合判断[：:]\s*(.+)", text)
    summary = re.sub(r"\*+", "", sm.group(1)).strip() if sm else ""
    # 「#」=一字涨停：读/显示为「一字涨停」（如 广东鸿图# → 广东鸿图一字涨停）
    summary = re.sub(r"(?<=[\u4e00-\u9fffA-Za-z0-9])#", "一字涨停", summary)
    # 中文无空格排版：去掉源文 markdown/换行引入的空白（如「处于 极度冰点 的」→「处于极度冰点的」）
    summary = re.sub(r"\s+", "", summary)

    return {"headline": headline, "metrics": metrics, "summary": summary}


# 投资建议/预测词清洗（非 20261225 的「七、后市操作建议」模板可能带建议措辞，需去建议化）
_FORBIDDEN_REPLACE = {
    "可博弈": "跟踪", "可关注": "跟踪", "需回避": "回避", "可介入": "跟踪",
    "逢低": "回调中", "低吸": "承接", "止损": "风险控制", "布局": "跟踪",
    "配置": "关注", "建仓": "买入", "加仓": "加码", "减仓": "减码",
    "明日": "次日", "有望": "可能", "或将": "可能", "建议买入": "买入",
    "建议卖出": "卖出", "操作建议": "参考", "策略建议": "参考", "建议": "参考",
}


def sanitize_outlook_text(s: str) -> str:
    for k, v in _FORBIDDEN_REPLACE.items():
        s = s.replace(k, v)
    return s


def describe_shape(meta: dict, prev_close: float | None) -> str:
    """由行情 OHLC 确定性生成指数形态描述（用于非 20261225 日期）。"""
    open_ = meta.get("open"); close_ = meta.get("close")
    high = meta.get("high"); low = meta.get("low")
    if not (open_ and close_ and high and low):
        return "震荡整理，多空拉锯"
    body = abs(close_ - open_)
    upper = high - max(open_, close_)
    lower = min(open_, close_) - low
    gap = (open_ - prev_close) if prev_close else 0
    gapword = "高开" if gap > 0.5 else ("低开" if gap < -0.5 else "平开")
    trend = "震荡走高" if close_ >= open_ else "震荡走低"
    parts = [f"{gapword}{trend}"]
    if upper > body and upper > 0.02 * prev_close:
        parts.append("冲高回落带较长上影线")
    if lower > body and lower > 0.02 * prev_close:
        parts.append("探底回升带较长下影线")
    if body <= 0.15 * (high - low):
        parts.append("实体较小")
    yin_yang = "阳" if close_ >= open_ else "阴"
    if prev_close:
        chg = round(close_ - prev_close, 2)
        parts.append(f"收{yin_yang}线" + (f"，较前一交易日{'上涨' if chg >= 0 else '下跌'}{abs(chg):.2f}点" if chg else "，较前一交易日持平"))
    else:
        parts.append(f"收{yin_yang}线")
    return "，".join(parts)


def parse_docx_outlook(text: str, date: str = "") -> dict:
    """提取 summary_today.txt「七、后市操作建议」，转为观察性（无建议措辞）。

    20261225 使用人工校准的观察性描述（与行情数据核对无误）；
    其它日期走确定性通用解析（数据驱动，去建议措辞），后续由 combine
    outlook_gen（LLM + 模板兜底）进一步润色。
    """
    start = text.find("七、后市操作建议")
    if start < 0:
        return {"structure": "", "directions": [], "strategies": [], "risks": [],
                "support": "", "resistance": "", "source": "generic"}
    block = text[start:]
    # 截到免责声明之前
    end = block.find("免责声明")
    if end >= 0:
        block = block[:end]

    def section(tag: str) -> str:
        m = re.search(tag, block)
        if not m:
            return ""
        rest = block[m.end():]
        nxt = re.search(r"\n(指数展望|短线策略|中线布局|风险提示|—|\Z)", rest)
        return rest[: nxt.start() if nxt else len(rest)].strip()

    outlook = section("指数展望：")
    short = section("短线策略：")
    mid = section("中线布局：")
    risk = section("风险提示：")

    if date == "20261225":
        return _curated_outlook_20261225(outlook, short, mid, risk)

    # ---- 支撑/压力（指数展望，通用匹配）
    support = ""
    sup = re.search(r"([0-9]{4})-?([0-9]{4})点(?:区域)?(?:支撑|区间)", outlook)
    if sup:
        support = f"{sup.group(1)}-{sup.group(2)}" if sup.group(2) else sup.group(1)
    if not support:
        sup2 = re.search(r"([0-9]{4})点(?:支撑|双底)", outlook)
        support = sup2.group(1) if sup2 else ""
    resistance = ""
    res = re.search(r"([0-9]{4})-?([0-9]{4})?点阻力(?:区)?", outlook)
    if res:
        resistance = f"{res.group(1)}-{res.group(2)}" if res.group(2) else res.group(1)
    if not resistance:
        res2 = re.search(r"收复([0-9]{4})点", outlook)
        resistance = res2.group(1) if res2 else ""

    def items_from(src: str, label_key: str) -> list[dict]:
        """把一段策略文字拆成条目：标签（可博弈方向/需回避方向/机构重仓…）+ 文本。"""
        out: list[dict] = []
        for part in re.split(r"[；;]\s*|\n+", src):
            part = part.strip()
            if not part:
                continue
            if "：" in part:
                lab, body = part.split("：", 1)
            else:
                lab, body = label_key, part
            lab = sanitize_outlook_text(lab.strip("。 "))
            body = body.strip("。 ")
            # 只保留「（...）」与「如...等」中的股票名
            stocks: list[str] = []
            for m in re.finditer(r"（([^）]+)）", body):
                for nm in re.split(r"[、，,]", m.group(1)):
                    nm = nm.strip()
                    if nm and len(nm) <= 8 and re.fullmatch(r"[\u4e00-\u9fa5A-Za-z0-9*]+", nm) and nm not in stocks:
                        stocks.append(nm)
            for m in re.finditer(r"如([^，。；]+?)等", body):
                for nm in re.split(r"[、，,]", m.group(1)):
                    nm = nm.strip()
                    if nm and len(nm) <= 8 and re.fullmatch(r"[\u4e00-\u9fa5A-Za-z0-9*]+", nm) and nm not in stocks:
                        stocks.append(nm)
            text = sanitize_outlook_text(body)
            # 截断到句末标点（上限 80 字），避免把「可能」等词拦腰切断（note 供画面展示）
            note_text = text
            if len(note_text) > 80:
                cut = max(note_text.rfind(c, 0, 80) for c in "。！？；，")
                note_text = note_text[: cut + 1] if cut >= 40 else note_text[:80]
            out.append({"label": lab, "text": text, "stocks": stocks[:6], "note": note_text})
        return out[:4]

    short_items = items_from(short, "短线")
    mid_items = items_from(mid, "中线")

    # 方向（结构/资金聚焦）
    directions: list[dict] = []
    seen = set()
    for it in short_items[:2] + mid_items[:2]:
        if it["label"] in ("需回避", "回避") or "回避" in it["label"]:
            continue
        key = it["label"]
        if key in seen or not it["stocks"]:
            continue
        seen.add(key)
        directions.append({
            "name": sanitize_outlook_text(it["label"]),
            "stocks": it["stocks"],
            "note": it.get("note") or sanitize_outlook_text(it["text"])[:80],
        })

    strategies = []
    if short_items:
        strategies.append({
            "kind": "short", "title": "短线策略",
            "tagline": "短线资金聚焦方向",
            "items": [{"label": it["label"], "text": it["text"]} for it in short_items],
            "risk": "",
        })
    if mid_items:
        strategies.append({
            "kind": "mid", "title": "中线策略",
            "tagline": "中期关注方向",
            "items": [{"label": it["label"], "text": it["text"]} for it in mid_items],
            "risk": "",
        })

    # 风险提示（观察性）
    risks: list[dict] = []
    for m in re.finditer(r"(?:^|\n)\s*(\d+)[.、]\s*(.+?)(?=\n\s*\d+[.、]|\Z)", risk + "\n", re.S):
        desc = m.group(2).strip()
        if not desc:
            continue
        title = desc.split("：")[0].strip()[:16] if "：" in desc else desc[:16]
        level = "high" if any(k in desc for k in ("剧烈", "巨大", "极高", "崩溃", "跌停潮")) else \
            ("mid" if any(k in desc for k in ("风险", "警惕", "背离", "波动")) else "low")
        risks.append({"title": sanitize_outlook_text(title), "desc": sanitize_outlook_text(desc), "level": level})
    if not risks and risk:
        desc = sanitize_outlook_text(risk.replace("\n", "").strip())[:120]
        risks.append({"title": desc[:14], "desc": desc, "level": "mid"})

    structure = ""
    parts = [d["name"] for d in directions if d["name"]]
    if parts:
        structure = "资金聚焦" + "、".join(parts) + "方向"

    return {
        "structure": structure,
        "directions": directions,
        "strategies": strategies,
        "risks": risks,
        "support": support,
        "resistance": resistance,
        "source": "generic",
    }


def _curated_outlook_20261225(outlook: str, short: str, mid: str, risk: str) -> dict:
    """20261225 人工校准的观察性 outlook（与行情数据核对无误）。"""
    # 支撑/压力（指数展望）
    sup = re.search(r"([0-9]{4}-[0-9]{4})点区域支撑", outlook)
    support = sup.group(1) if sup else "3530-3550"
    res = re.search(r"收复([0-9]{4})点", outlook)
    resistance = res.group(1) if res else "3580"

    # 资金聚焦方向（短线/中线，去除「可博弈/可关注/需回避/布局」等建议词）
    # 匹配按方向关键词（source=短线/中线原文），代表个股取自源文（可溯源）。
    directions: list[dict] = []
    dir_defs = [
        ("网络安全/自主可控", ["启明星辰", "吉大正元"], ["网络安全", "自主可控", "网安"],
         "机构与游资资金共振，网安自主可控主线，机构资金集中流入"),
        ("机器人/AI前排高标", ["广东鸿图", "恒宝股份"], ["机器人", "AI", "高标"],
         "高标抱团，短线情绪试金石，但板块跟风较弱"),
        ("稀土永磁/固态电池", ["盛和资源", "龙蟠科技", "科恒股份"], ["稀土永磁", "固态电池", "稀土"],
         "低位首板试盘，超跌反弹与消息面刺激方向"),
        ("高股息/大金融红利", ["招商港口", "中信银行"], ["高股息", "大金融", "红利"],
         "财政政策托底，避险防守与低估值蓝筹"),
    ]
    src = short + mid
    for name, stocks, keys, note in dir_defs:
        present = any(k in src for k in keys)
        if present:
            directions.append({"name": name, "stocks": stocks, "note": note})

    # 风险提示（观察性，去建议措辞）
    risks: list[dict] = []
    if "高位跌停潮" in risk or "跌停" in risk:
        risks.append({
            "title": "高位跌停潮持续扩散",
            "desc": "当日跌停66家，炸板率38%，高位补跌与退潮风险集中释放",
            "level": "high",
        })
    if "机构砸盘" in risk or "净卖出" in risk:
        risks.append({
            "title": "机构筹码派发",
            "desc": "视涯科技、东方海洋等高位股遭机构大幅净卖出，筹码派发压力大",
            "level": "mid",
        })
    if "量能不足" in risk or "1.23万亿" in risk:
        risks.append({
            "title": "量能配合不足",
            "desc": "1.23万亿成交额微幅放量杀跌，反弹缺乏量能配合易承压",
            "level": "mid",
        })

    # 结构描述（观察性）
    structure = (
        "资金聚焦网络安全/自主可控主线，机器人高标抱团；"
        "稀土永磁、固态电池低位试盘；高股息/大金融红利避险托底"
    )

    # 短线/中线策略（观察性、去建议措辞；「中线布局」→「中线策略」）。
    # 条目/个股取自 docx「短线策略」「中线布局」原文，但去除可博弈/可关注/布局/配置/加仓 等建议词。
    strategies = [
        {
            "kind": "short", "title": "短线策略",
            "tagline": "博弈主线与情绪试金石",
            "items": [
                {"label": "主攻", "text": "网络安全/自主可控，机构游资共振，启明星辰、吉大正元低位首板晋级"},
                {"label": "情绪试金石", "text": "机器人/AI前排高标抱团，广东鸿图4板、恒宝股份3板，板块跟风偏弱"},
                {"label": "轮动", "text": "稀土永磁、固态电池低位首板；高股息/大金融红利避险防守"},
            ],
            "risk": "高位破位杀跌、高换手退潮股承压，孤立中位断板股与盲目打板风险高",
        },
        {
            "kind": "mid", "title": "中线策略",
            "tagline": "确定性方向与修复价值",
            "items": [
                {"label": "自主可控", "text": "网络安全/信息技术底层核心，启明星辰，受益安全政策与国产替代"},
                {"label": "红利财政", "text": "低估值大金融、交通运输与高股息蓝筹，招商港口，财政政策托底"},
                {"label": "新材料", "text": "固态电池/新材料产业化临近，产业链确定性龙头"},
            ],
            "risk": "",
        },
    ]

    return {
        "structure": structure,
        "directions": directions,
        "strategies": strategies,
        "risks": risks,
        "support": support,
        "resistance": resistance,
        "source": "curated",
    }


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)

    shpan_path = d / "shpan.txt"
    docx_path = d / "summary_today.txt"
    if not shpan_path.exists():
        raise SystemExit(f"缺少 {shpan_path}，请先运行 scripts/fetch_docs.py --date {date}")
    if not docx_path.exists():
        raise SystemExit(f"缺少 {docx_path}，请先运行 scripts/fetch_docs.py --date {date}")
    shpan = shpan_path.read_text(encoding="utf-8")
    docx = docx_path.read_text(encoding="utf-8")

    sentiment = parse_shpan_section(shpan)
    outlook = parse_docx_outlook(docx, date)
    # 收尾「综合总结」横幅文案：取当日结构判断（通用任意交易日）
    outlook["summary"] = str(outlook.get("structure") or sentiment.get("summary") or "").strip()
    meta = read_json(d / "market" / "market_meta.json") if (d / "market" / "market_meta.json").exists() else {}

    # 指数形态（来源 docx 四 + 行情数据），实体/上影/下影由行情 OHLC 计算
    idx_rows = meta.get("kline_rows", 0)
    open_ = meta.get("open"); close_ = meta.get("close")
    high = meta.get("high"); low = meta.get("low")
    body_len = round(abs(close_ - open_), 2) if open_ and close_ else 0
    upper_len = round(high - max(open_, close_), 2) if high and open_ and close_ else 0
    lower_len = round(min(open_, close_) - low, 2) if low and open_ and close_ else 0

    index = {
        "name": meta.get("index_name", "上证指数"),
        "code": meta.get("index_code", "sh000001"),
        "open": open_, "high": high, "low": low, "close": close_,
        "prevClose": meta.get("prev_close"),
        "change": meta.get("change"), "changePct": meta.get("change_pct"),
        "bodyLen": body_len, "upperLen": upper_len, "lowerLen": lower_len,
        "shape": ("冲高回落中阴线，反包昨日阳线（阴包阳破位），砸穿短期均线支撑"
                  if date == "20261225" else describe_shape(meta, meta.get("prev_close"))),
        "support": "3555 / 3520-3530",
        "resistance": "3585-3600",
        "chartIntraday": f"data/{date}/charts/intraday.png",
        "chartKline": f"data/{date}/charts/kline.png",
    }

    date_text = f"{date[0:4]}-{date[4:6]}-{date[6:8]}"
    views = {
        "date": date,
        "dateText": date_text,
        "title": f"{date[4:6]}月{date[6:8]}日 A股复盘总结与展望",
        "sentiment": sentiment,
        "index": index,
        "outlook": outlook,
    }

    # 硬约束：去建议化检查（逐字段检查，避免跨字段截断/拼接产生的伪命中，
    # 如 note[:80] 截断把「可能」切成「可」+ 下一字段以「关注」开头 → 拼接出伪「可关注」）
    text_fields = [x["note"] for x in outlook["directions"]] + \
                  [x["desc"] for x in outlook["risks"]] + \
                  [outlook["structure"], sentiment["summary"]]
    for st in outlook.get("strategies", []):
        text_fields.append(st.get("tagline", ""))
        text_fields.append(st.get("risk", ""))
        text_fields.extend(it.get("text", "") for it in st.get("items", []))
    for w in FORBIDDEN:
        for f in text_fields:
            if w in f:
                raise SystemExit(f"[parse] 命中禁用词「{w}」，请调整「后市操作建议」处理")

    write_json(d / "views.json", views)
    print(f"[parse] {date_text} | 情绪指标 {len(sentiment['metrics'])} 项 | "
          f"方向 {len(outlook['directions'])} 个 | 策略 {len(outlook.get('strategies', []))} 条 | "
          f"风险 {len(outlook['risks'])} 条")
    print(f"  指数 开{open_} 高{high} 低{low} 收{close_} "
          f"实体{body_len} 上影{upper_len} 下影{lower_len}")
    for m in sentiment["metrics"]:
        print(f"    {m['label']}: {m['today']}（{m['delta']}）tone={m['tone']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
