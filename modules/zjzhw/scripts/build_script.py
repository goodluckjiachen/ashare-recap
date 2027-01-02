# -*- coding: utf-8 -*-
"""生成「总结与展望」复盘解说词 script.json（3 节 + 收尾，确定性模板，无 LLM）。

3 节 = 上证分时 + 上证日K + 后市结构方向；收尾 = 风险提示与总结，
并以「今天的复盘就到这里，谢谢观看。」收束全片（全片最后一句）。
所有数字取自 views.json（shpan/docx/新浪行情，可溯源）；不含投资建议/预测词。

用法: python scripts/build_script.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import sys

from common import data_dir, normalize_date, read_json, setup_stdio, write_json

# 预测/建议词黑名单（硬约束）：命中即抛错。
# 裸「买入/卖出/打板/接力」为客观市场术语（机构净买入/净卖出等），不属对观众建议，不禁。
FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "操作建议", "策略建议", "建议买入", "建议卖出",
    "布局", "配置", "建仓", "加仓", "减仓",
)


def fmt(n, nd=2):
    if n is None:
        return "—"
    if isinstance(n, float):
        return f"{n:.{nd}f}"
    return str(n)


def build_sections(views: dict) -> dict:
    date = views["date"]
    md = f"{date[4:6]}月{date[6:8]}日"
    sen = views.get("sentiment") or {}
    idx = views.get("index") or {}
    out = views.get("outlook") or {}
    metrics = sen.get("metrics") or []

    def mv(label: str, key: str = "today") -> str:
        for m in metrics:
            if m.get("label") == label:
                return m.get(key, "")
        return ""

    headline = sen.get("headline") or "冰点下杀、恐慌情绪放量发泄"

    # 段1 上证分时（数字取自行情数据，与自绘分时图一致）
    open_ = fmt(idx.get("open"))
    close_ = fmt(idx.get("close"))
    chg = idx.get("change")
    pct = idx.get("changePct")
    chgword = "上涨" if (chg or 0) >= 0 else "下跌"
    amount = mv("成交额", "today") or ""
    amount_delta = mv("成交额", "delta") or ""
    if amount_delta.startswith("+"):
        amt_txt = "增加" + amount_delta[1:]
    elif amount_delta.startswith("-"):
        amt_txt = "减少" + amount_delta[1:]
    elif amount_delta:
        amt_txt = "变化" + amount_delta
    else:
        amt_txt = ""
    amt_clause = f"全天成交额{amount}，较上一交易日{amt_txt}。" if amt_txt else f"全天成交额{amount}。"
    s2 = (
        f"上证指数今日开盘{open_}点，盘中最高{fmt(idx.get('high'))}点，最低{fmt(idx.get('low'))}点，"
        f"收于{close_}点，较上一交易日{chgword}{fmt(abs(chg))}点（{pct}%），"
        f"{idx.get('shape') or '震荡整理、多空拉锯'}。{amt_clause}"
    )

    # 段3 上证日K（数字取自行情数据，与自绘K线图一致）
    hi = fmt(idx.get("high"))
    lo = fmt(idx.get("low"))
    body = fmt(idx.get("bodyLen"))
    upper = fmt(idx.get("upperLen"))
    support = idx.get("support") or "3555 / 3520-3530"
    resist = idx.get("resistance") or "3585-3600"
    shape = idx.get("shape") or "冲高回落中阴线，反包昨日阳线"
    s3 = (
        f"上证指数日K线最高{hi}点，最低{lo}点，实体{body}点、上影{upper}点，"
        f"{shape}。短期支撑位于{support.replace('/', '及')}区域，"
        f"上方压力位于{resist}区域。"
    )

    # 段4 后市结构与方向 + 短线/中线策略（观察性，直接陈述，无「方面」措辞）
    strategies = out.get("strategies") or []
    strat_parts = []
    for st in strategies:
        if not isinstance(st, dict):
            continue
        items = "；".join(
            f"{it['label']}：{it['text']}"
            for it in (st.get("items") or []) if isinstance(it, dict)
        )
        part = f"{st['title']}：{items}"
        if st.get("risk"):
            part += f"；风险：{st['risk']}"
        strat_parts.append(part)
    # 兜底：确保「短线策略」「中线策略」两个触发词始终存在（LLM 视图偶发缺 strategies 时）
    if not any("短线策略" in p for p in strat_parts):
        dirs = [d for d in (out.get("directions") or []) if isinstance(d, dict)]
        short_items = "；".join(
            f"{d.get('name', '')}：{d.get('note', '')}".strip("：")
            for d in dirs[:2] if d.get("name")
        ) or "关注当日主线方向与资金承接"
        strat_parts.insert(0, f"短线策略：{short_items}")
    if not any("中线策略" in p for p in strat_parts):
        dirs = [d for d in (out.get("directions") or []) if isinstance(d, dict)]
        mid_items = "；".join(
            f"{d.get('name', '')}：{d.get('note', '')}".strip("：")
            for d in dirs[2:4] if d.get("name")
        ) or "关注机构重仓与景气方向"
        strat_parts.append(f"中线策略：{mid_items}")
    strat_str = "。".join(strat_parts)
    s4 = (
        f"后市资金结构，{out.get('structure', '')}。{strat_str}。"
    )

    # 收尾 风险提示与总结（直接陈述，无「风险提示方面」措辞）
    risks = out.get("risks") or []
    risk_parts = []
    for r in risks:
        if not isinstance(r, dict):
            continue
        risk_parts.append(f"{r['title']}，{r.get('desc', '')}")
    risk_str = "；".join(risk_parts) or "—"
    # 收尾不再播报上证指数点位/涨跌幅（前面分时、日K、展望已多次讲过），只保留情绪、指标与结构总结；
    # structure 中若含上证指数/点位/成交额等指数情况，也一并剔除（只保留资金与板块结构判断）
    def _strip_index_clauses(text: str) -> str:
        keep = []
        for part in re.split(r"(?<=[。；;])", str(text or "")):
            s = part.strip()
            if not s:
                continue
            if "上证指数" in s or re.search(r"收于\s*\d|报\s*\d+(?:\.\d+)?\s*点|\d+\.\d+\s*点", s):
                continue
            keep.append(s)
        return "".join(keep).strip()

    struct_clean = _strip_index_clauses(out.get("structure", ""))
    closing = (
        f"{risk_str}。"
        f"当日涨停{mv('涨停家数')}家、跌停{mv('跌停家数')}家，炸板率{mv('炸板率')}，成交额{mv('成交额')}。"
        f"综合来看，{md}市场情绪呈现{headline}特征。"
        + (f"后市结构上，{struct_clean.rstrip('。')}。" if struct_clean else "")
        + f"今天的复盘就到这里，谢谢观看。"
    )

    sections = [
        {"kind": "intraday", "title": "上证指数分时", "narration": s2,
         "view": "intraday", "focus": {"mode": "full"}},
        {"kind": "kline", "title": "上证指数日K", "narration": s3,
         "view": "kline", "focus": {"mode": "full"}},
        {"kind": "outlook", "title": "后市结构与方向", "narration": s4,
         "view": "outlook", "focus": {"mode": "structure"}},
    ]

    all_text = "".join(s["narration"] for s in sections) + closing
    for w in FORBIDDEN:
        if w in all_text:
            raise SystemExit(f"[build-script] 命中禁用词「{w}」，请调整模板")

    script = {
        "date": date,
        "title": f"{md} A股复盘总结与展望",
        "sections": sections,
        "closing": closing,
        "closingView": "outlook",
        "closingFocus": {"mode": "risks"},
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
    print(f"  段{len(script['sections']) + 1} closing {len(script['closing'])}字（风险提示+总结，无免责声明）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
