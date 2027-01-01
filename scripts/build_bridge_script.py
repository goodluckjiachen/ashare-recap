# -*- coding: utf-8 -*-
"""开场卡的确定性解说生成（所有章节过渡页已去掉，仅保留 card_00 开场卡）。

用法:
    python scripts/build_bridge_script.py --date 20261225 [--llm]

输出:
    data/<date>/combined/cards.json   [card_00]（narration/chips/chapter/title）

视角约束：开场卡为收盘后复盘视角；禁止投资建议/预测措辞。
"""
from __future__ import annotations

import argparse
import json

from common import (
    data_dir,
    date_cn,
    extract_json_object,
    agnes_chat,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    strip_tone_words,
    write_json,
)

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "布局", "配置", "建仓", "加仓", "减仓",
    "操作建议", "策略建议", "建议买入", "建议卖出",
)

_REPLACE = {
    "可博弈": "跟踪", "可关注": "跟踪", "需回避": "回避", "可介入": "跟踪",
    "逢低": "回调中", "低吸": "承接", "止损": "风险控制", "布局": "跟踪",
    "配置": "关注", "建仓": "买入", "加仓": "加码", "减仓": "减码",
    "明日": "次日", "有望": "可能", "或将": "可能", "建议买入": "买入",
    "建议卖出": "卖出", "操作建议": "参考", "策略建议": "参考", "建议": "参考",
}


def scrub(text: str) -> str:
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    for w in FORBIDDEN:
        text = text.replace(w, "")
    return strip_tone_words(text)


def _fmt(v, nd=2):
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def opening_metrics(facts: dict) -> dict:
    """开场卡结构化指标（确定性，无 LLM）：从 facts 抽关键数字供数字卡片渲染。

    多头强度由涨跌家数比 ratio=up/down 派生：strength = ratio/(1+ratio)*100。
    """
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    auc = facts.get("auction") or {}
    ratio = 0.0
    try:
        ratio = float(close.get("ratio") or 0)
    except (TypeError, ValueError):
        ratio = 0.0
    strength = round(ratio / (1 + ratio) * 100) if ratio > 0 else None
    return {
        "index": {
            "close": sh.get("close"), "change": sh.get("change"),
            "changePct": sh.get("changePct"), "high": sh.get("high"), "low": sh.get("low"),
            "shape": sh.get("shape"),
        },
        "amount": {"text": close.get("amountText"), "deltaText": close.get("amountDeltaText"),
                   "yi": close.get("amountYi")},
        "breadth": {"up": close.get("up"), "upDelta": close.get("upDelta"),
                    "ratio": close.get("ratio"), "limitUp": close.get("limitUp"),
                    "limitDown": close.get("limitDown"), "brokenRate": close.get("brokenRate"),
                    "lianban": close.get("lianban")},
        "sentiment": {"text": close.get("sentiment"), "strength": strength},
        "auction": {"limitUpCount": auc.get("limitUpCount"),
                    "limitDownCount": auc.get("limitDownCount"),
                    "upCount": auc.get("upCount")},
    }


def _a_cats_for(links: dict, module: str) -> list[str]:
    out = []
    for c in links.get("catalysts") or []:
        if c.get("grade") == "A" and (c.get("evidence") or {}).get(module):
            nm = c.get("name", "")
            if nm and nm not in out:
                out.append(nm)
    return out


def build_cards(date: str, facts: dict, links: dict) -> list[dict]:
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    lv = facts.get("levels") or {}
    auc = facts.get("auction") or {}
    lhb = facts.get("lhb") or {}
    out = facts.get("outlook") or {}
    sectors = facts.get("sectors") or []

    chg = sh.get("change") or 0
    chgword = "上涨" if chg >= 0 else "下跌"
    pctword = "涨幅" if chg >= 0 else "跌幅"
    pct = sh.get("changePct") or 0

    def chips(*items):
        return [{"label": k, "tone": t} for k, t in items]

    # card_00 开场
    card_00 = {
        "cardKey": "card_00", "kind": "opening", "chapter": "开场", "title": "今日总览",
        "narration": scrub(
            f"这里是{date_cn(date)}的A股复盘。今天市场{close.get('sentiment') or '震荡整理'}，上证指数收于{_fmt(sh.get('close'))}点，"
            f"{chgword}{_fmt(abs(chg))}点，{pctword}{abs(pct)}%，盘中最高{_fmt(sh.get('high'))}点、最低{_fmt(sh.get('low'))}点。"
            f"全市场上涨{close.get('up')}家，涨停{close.get('limitUp')}家、跌停{close.get('limitDown')}家，"
            f"炸板率{close.get('brokenRate')}%，两市成交额{close.get('amountText')}。"
        ),
        "chips": chips((f"上证 {abs(pct)}%", "good" if chg >= 0 else "bad"), (f"涨停{close.get('limitUp')} / 跌停{close.get('limitDown')}", "bad"),
                       (f"成交{close.get('amountText')}", "warn")),
        "metrics": opening_metrics(facts),
    }

    # 所有章节过渡页（card_01..card_04）已按用户要求去掉：
    # 不再生成过渡卡，仅保留 card_00 开场卡（build_audio / build_timeline 只装配 card_00）。
    return [card_00]


def _llm_polish(cards: list[dict], facts: dict) -> list[dict]:
    sys_msg = (
        "你是A股复盘文字编辑。把开场卡解说润色为收盘后客观复盘口径，"
        "保留所有数字/股票名/板块名；删除口语词和所有语气词；禁止词：" + "、".join(FORBIDDEN) + "。"
        "不要添加章节结构说明句（如“复盘涵盖…五个部分”）；保留涨跌方向（上涨/下跌、涨幅/跌幅）不得改错。"
        "只输出严格JSON {\"cards\":[{\"cardKey\":\"...\",\"narration\":\"...\"}]}。"
    )
    try:
        content, _ = agnes_chat([
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": json.dumps(
                [{"cardKey": c["cardKey"], "title": c["title"], "narration": c["narration"]} for c in cards],
                ensure_ascii=False)},
        ], max_tokens=2000, temperature=0.25, json_mode=True)
        obj = extract_json_object(content)
        polished = {c["cardKey"]: scrub(c["narration"]) for c in obj.get("cards", [])}
        for c in cards:
            if c["cardKey"] in polished and len(polished[c["cardKey"]]) > 40:
                c["narration"] = polished[c["cardKey"]]
    except Exception as e:  # noqa: BLE001
        print(f"[bridge] LLM 润色失败（保留确定性草稿）: {str(e)[:120]}", flush=True)
    return cards


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--llm", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise SystemExit("facts.json 缺失")
    links = read_json(data_dir(date) / "links.json") or {"catalysts": []}

    cards = build_cards(date, facts, links)
    if args.llm:
        cards = _llm_polish(cards, facts)
    combined = data_dir(date) / "combined"
    combined.mkdir(parents=True, exist_ok=True)
    write_json(combined / "cards.json", {
        "date": date, "generatedAt": now_iso(), "cards": cards,
    })
    for c in cards:
        print(f"[bridge] {c['cardKey']} {c['title']} {len(c['narration'])}字")
    print(f"[bridge] {date} 完成：{len(cards)} 张卡")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
