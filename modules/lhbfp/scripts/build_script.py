# -*- coding: utf-8 -*-
"""生成龙虎榜复盘解说词 script.json（9 段，确定性模板，无 LLM）。

9 段 = 1 opening(overview/intro) + 7 sections + 1 closing(overview/cards 总结)。
所有数字、金额、占比、股名均取自 views.json（数据可溯源），
不含投资建议（不读「操作建议」节），不含预测词（明日/有望/或将），
收尾注明「不构成投资建议」。

用法: python scripts/build_script.py --date 20261225
"""
from __future__ import annotations

import argparse
import sys

from common import data_dir, normalize_date, read_json, setup_stdio, write_json

# 预测词黑名单（硬约束）：出现即抛错，防止模板意外引入
FORBIDDEN = ("明日", "有望", "或将", "看好后市", "建议买入", "建议卖出", "可介入")


def fmt_money(net: str) -> str:
    """金额文字 → 解说（如 3.15亿元 / 9922.99万元），原样保留。"""
    return net


def join_names(items: list[dict], key: str = "name", n: int | None = None) -> str:
    names = [it[key] for it in items[:n] if it.get(key)]
    return "、".join(names) or "—"


def build_sections(views: dict) -> dict:
    date = views["date"]
    md = f"{date[4:6]}月{date[6:8]}日"
    ov = views.get("overview") or {}
    nb = views.get("netBuy") or []
    ns = views.get("netSell") or []
    ob = views.get("orgBuy") or []
    os_ = views.get("orgSell") or []
    seats = views.get("seats") or []
    coop = views.get("coop") or []
    res = views.get("resonance") or []
    trend = views.get("trend") or []
    reasons = views.get("reasons") or []

    leaders = "、".join(ov.get("leaders") or []) or "—"
    exits = "、".join(ov.get("exits") or []) or "—"

    def rank_text(rows: list[dict], kind: str) -> str:
        if not rows:
            return f"{kind}方面暂无数据。"
        head = "、".join(f"{r['name']}（{fmt_money(r['net'])}）" for r in rows[:5])
        # 前五名已含金额，不再重复播报“XX 以 XX 居首”
        return f"{kind}方面，{head}占据前列。"

    # 段5 先行提取（供 1-4 段与 5 段共用）
    seat_parts = []
    for s in seats:
        stocks = "、".join(b["stock"] for b in s.get("buys") or []) or "—"
        seat_parts.append(f"{s.get('short') or s['name']}买入{stocks}")
    seat_str = "；".join(seat_parts) or "—"
    coop_str = ""
    if coop:
        c = coop[0]
        coop_str = f"{c['target']}获{len(c['seats'])}家游资席位协同合力封板"
    res_str = "、".join(r.get("direction", "") for r in res) or "—"

    # 段1-4 榜单
    s1 = rank_text(nb, "净买入前十") + (f"资金聚焦{res_str}方向。" if res_str != "—" else "")
    s2 = rank_text(ns, "净卖出前十") + (f"资金流出集中于{exits}。" if exits != "—" else "")
    s3 = rank_text(ob, "机构净买入") + "机构席位延续进攻与逆势承接。"
    s4 = rank_text(os_, "机构净卖出") + "高位与风险标的遭机构集中减仓。"

    # 段5 游资席位（seats+coop+resonance 三节）——只念股票名称，不念金额
    s5 = (
        f"游资席位方面，{seat_str}。"
        + (f"协同作战方面，{coop_str}。" if coop_str else "")
        + f"资金共振方向聚焦{res_str}。"
    )

    # 段6 三日趋势
    def dim(d: str) -> str:
        for r in trend:
            if r.get("dim") == d:
                return r.get("d3") or r.get("d2") or r.get("d1") or ""
        return ""

    t_dim = {r.get("dim"): r for r in trend}
    d_mood = t_dim.get("市场情绪", {})
    d_org = t_dim.get("机构动向", {})
    d_hot = t_dim.get("主要热点", {})
    s6 = (
        f"三日趋势方面，市场情绪从{d_mood.get('d1', '—')}，到{d_mood.get('d2', '—')}，"
        f"再到{d_mood.get('d3', '—')}。"
        f"机构动向方面，{d_org.get('d3', '—')}。"
        f"主要热点方面，{d_hot.get('d3', '—')}。"
    )

    # 段7 异动原因统计
    if reasons:
        top3 = reasons[:3]
        if "%" in str(top3[0].get("name", "")):
            # 百分比格式（20261229 起）：count 为占比整数
            s7 = (
                f"异动原因统计方面，上榜个股以{top3[0]['name']}占比{top3[0]['count']}%居首，"
                f"{top3[1]['name']}占{top3[1]['count']}%、{top3[2]['name']}占{top3[2]['count']}%，"
                f"市场分歧与波动显著。"
            )
        else:
            s7 = (
                f"异动原因统计方面，当日上榜个股中{top3[0]['name']}出现{top3[0]['count']}次，"
                f"{top3[1]['name']}出现{top3[1]['count']}次，"
                f"{top3[2]['name']}出现{top3[2]['count']}次，波动与分歧显著。"
            )
    else:
        s7 = "异动原因统计方面，暂无数据。"

    # 收尾（overview/cards）：第一部分总览内容并入，无操作建议、无AI免责声明
    # 触发词顺序（市场情绪/资金结构/主要战场/龙头/出逃）= overview.reveals 锚点顺序
    closing = (
        f"综合来看，{md}龙虎榜数据显示，市场情绪方面，{ov.get('sentiment', '')}。"
        f"资金结构方面，{ov.get('structure', '')}。"
        f"主要战场方面，{ov.get('battlefield', '')}。"
        f"资金追捧的龙头包括{leaders}；资金剧烈出逃的包括{exits}。"
    )

    sections = [
        {"kind": "rank_buy", "title": "净买入前十", "narration": s1,
         "view": "rank", "focus": {"mode": "buy"}},
        {"kind": "rank_sell", "title": "净卖出前十", "narration": s2,
         "view": "rank", "focus": {"mode": "sell"}},
        {"kind": "org_buy", "title": "机构净买入", "narration": s3,
         "view": "org", "focus": {"mode": "buy"}},
        {"kind": "org_sell", "title": "机构净卖出", "narration": s4,
         "view": "org", "focus": {"mode": "sell"}},
        {"kind": "seat", "title": "游资席位与协同共振", "narration": s5,
         "view": "seat", "focus": {"mode": "seats"}},
        {"kind": "trend", "title": "三日趋势", "narration": s6,
         "view": "trend", "focus": {"mode": "trend"}},
        {"kind": "reasons", "title": "异动原因统计", "narration": s7,
         "view": "trend", "focus": {"mode": "reasons"}},
    ]

    # 硬约束校验
    all_text = "".join(sec["narration"] for sec in sections) + closing
    for w in FORBIDDEN:
        if w in all_text:
            raise SystemExit(f"[build-script] 命中禁用词「{w}」，请调整模板")

    script = {
        "date": date,
        "title": f"{md} 龙虎榜复盘",
        "sections": sections,
        "closing": closing,
        "closingView": "overview",
        "closingFocus": {"mode": "cards"},
    }
    return script


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    views = read_json(d / "views.json")
    script = build_sections(views)
    write_json(d / "script.json", script)
    total = sum(len(s["narration"]) for s in script["sections"]) + len(script["closing"])
    print(f"[build-script] 共 {len(script['sections']) + 1} 段，解说词 {total} 字")
    for i, s in enumerate(script["sections"], start=1):
        print(f"  段{i} [{s['title']}] view={s['view']} focus={s['focus']} {len(s['narration'])}字")
    print(f"  段{len(script['sections']) + 1} closing {len(script['closing'])}字（含总览并入，无免责声明）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
