# -*- coding: utf-8 -*-
"""把 盘中表现(panzh.txt) + 收盘分析(shpan.txt) 解析为结构化 panmian.json。

视图（盯盘时间轴/异动股票/涨停晋级）与解说词生成都从这里取数据。

用法: python scripts/extract_panmian.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import sys

from common import data_dir, normalize_date, read_json, setup_stdio, write_json


def strip_md(s: str) -> str:
    """去掉 markdown 强调/链接标记，保留纯文本。"""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"\*(.+?)\*", r"\1", s)
    s = re.sub(r"`(.+?)`", r"\1", s)
    s = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1", s)
    s = re.sub(r"#+\s*", "", s)
    return s.strip()


def find_section(lines: list[str], keyword: str, start: int = 0) -> int:
    """找到以 keyword 开头（含"一、二、"等序号前缀）的标题行索引。"""
    for i in range(start, len(lines)):
        ln = strip_md(lines[i])
        if ln.startswith(keyword) and len(ln) < 40:
            return i
    return -1


def parse_table(lines: list[str], start: int) -> list[list[str]]:
    """从 start 行开始解析一个 markdown 表格，返回行列表（跳过分隔行）。"""
    rows: list[list[str]] = []
    i = start
    while i < len(lines) and not lines[i].strip().startswith("|"):
        i += 1
    if i >= len(lines):
        return rows
    while i < len(lines) and lines[i].strip().startswith("|"):
        row = [strip_md(c.strip()) for c in lines[i].strip().strip("|").split("|")]
        # 跳过分隔行 | --- | --- |
        if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in row if c):
            i += 1
            continue
        rows.append(row)
        i += 1
    return rows


def table_after(lines: list[str], section: tuple[int, int], keyword: str) -> list[list[str]]:
    """在 section 区间内，找 keyword 之后的第一个表格。"""
    s, e = section
    for i in range(s, e):
        if keyword in lines[i]:
            rows = parse_table(lines, i + 1)
            if rows:
                return rows
    return []


def kv_table(rows: list[list[str]]) -> dict[str, str]:
    """两列表格 → {col0: col1}。"""
    return {r[0].strip(): (r[1].strip() if len(r) > 1 else "") for r in rows if r}


def split_axis_time(t: str) -> str:
    """'09:30-09:39' -> 保留原样。"""
    return t.strip()


HEADER_TOKENS = {"指标", "位置", "波段", "板块", "排名", "高度", "风险项", "个股", "时间", "项目", "维度", "情景"}


def drop_header(rows: list) -> list:
    """去掉表格表头行（首列是列名）。"""
    return [r for r in rows if not (isinstance(r, dict) and r.get("label") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("name") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("item") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("pos") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("no") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("height") in HEADER_TOKENS)
            and not (isinstance(r, dict) and r.get("rank") in HEADER_TOKENS)]


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    panzh = (d / "panzh.txt").read_text(encoding="utf-8").splitlines()
    shpan = (d / "shpan.txt").read_text(encoding="utf-8").splitlines()

    # ---------------- panzh：盘中表现 ----------------
    # 一、上证指数日内波段
    s1 = find_section(panzh, "一、上证指数")
    s2 = find_section(panzh, "二、板块轮动")
    sec1 = (s1, s2 if s2 > 0 else len(panzh))
    waves_rows = table_after(panzh, sec1, "日内波段结构")
    waves = []
    for r in waves_rows:
        if len(r) < 5:
            continue
        waves.append({
            "no": r[0].strip(),
            "time": r[1].strip(),
            "direction": r[2].strip(),
            "range": r[3].strip(),
            "volume": r[4].strip() if len(r) > 4 else "",
        })
    overview_rows = table_after(panzh, sec1, "指数全天数据概览")
    overview = kv_table(overview_rows)

    # 关键点位量能 + 形态定性（panzh.txt「一、上证指数」段内正文）
    sec1_text = "\n".join(panzh[sec1[0]:sec1[1]])
    key_points = []
    for m in re.finditer(
        r"(最高点|最低点)[（(]([01]\d:\d{2})\s*[，,]\s*([\d.]+)[）)]\s*[：:]\s*"
        r"该分钟成交额约([\d.]+)亿元[，,]此前5分钟[（(][^）)]*[）)]均成交约([\d.]+)亿元"
        r"[，,]日内量比\s*[≈=~]*\s*([\d.]+)",
        sec1_text,
    ):
        key_points.append({
            "kind": "high" if m.group(1) == "最高点" else "low",
            "time": m.group(2),
            "level": m.group(3),
            "minuteVol": m.group(4),
            "prev5Vol": m.group(5),
            "volRatio": m.group(6),
        })
    mshape = re.search(r"上证指数形态定性[：:]\s*(?:典型的?)?[“\"]([^“”\"]+)[”\"](.*)", sec1_text)
    if mshape:
        _desc = (mshape.group(2) or "").strip()
        _desc = re.sub(r"^形态[。.]?\s*", "", _desc).strip("，。. ")
        shape = {"label": mshape.group(1).strip(), "desc": _desc}
    else:
        shape = {"label": "", "desc": ""}

    # 二、板块联动（强势/弱势）
    s3 = find_section(panzh, "三、板块内代表性异动")
    sec2 = (s2, s3 if s3 > 0 else len(panzh))
    strong_rows = table_after(panzh, sec2, "强势板块")
    weak_rows = table_after(panzh, sec2, "弱势板块")
    def sector_rows(rows: list[list[str]], cols: int) -> list[dict]:
        out = []
        for r in rows:
            if len(r) < 3:
                continue
            out.append({
                "name": r[0].strip(),
                "link": r[1].strip() if len(r) > 1 else "",
                "logic": r[2].strip() if len(r) > 2 else "",
                "strength": r[3].strip() if len(r) > 3 else "",
            })
        return out
    resonance = {"strong": sector_rows(strong_rows, 4), "weak": sector_rows(weak_rows, 4)}

    # 三、异动个股
    s4 = find_section(panzh, "四、盘中新闻")
    sec3 = (s3, s4 if s4 > 0 else len(panzh))
    lianban_rows = table_after(panzh, sec3, "一字板/连板")
    dieting_rows = table_after(panzh, sec3, "跌停/触及跌停")
    zhaban_rows = table_after(panzh, sec3, "大幅冲高回落")
    def stock_rows(rows: list[list[str]], fields: list[str]) -> list[dict]:
        out = []
        for r in rows:
            if not r or not r[0].strip():
                continue
            item = {}
            for j, f in enumerate(fields):
                item[f] = r[j].strip() if j < len(r) else ""
            out.append(item)
        return out
    movers = {
        "lianban": stock_rows(lianban_rows, ["name", "board", "theme", "feature"]),
        "dieting": stock_rows(dieting_rows, ["name", "time", "theme", "feature"]),
        "zhaban": stock_rows(zhaban_rows, ["name", "theme", "time"]),
    }
    # 20cm 提取
    cm20_text = "\n".join(panzh[s3:s4])
    cm20 = []
    m = re.search(r"20cm涨停[：:]\s*([^\n。]+)", cm20_text)
    if m:
        cm20.append(m.group(1).strip())

    # 四、盘中新闻
    s5 = find_section(panzh, "五、全天总结")
    sec4 = (s4, s5 if s5 > 0 else len(panzh))
    news_rows = table_after(panzh, sec4, "时间")
    news = []
    for r in news_rows:
        if len(r) < 3 or not r[0].strip():
            continue
        news.append({"time": r[0].strip(), "title": r[1].strip(), "impact": r[2].strip()})
    # 全天总结关键数据
    summary_text = "\n".join(panzh[s5:])
    summary = {"chain": "", "key": []}
    mchain = re.search(r"核心逻辑链条[：:]\s*([^\n]+)", summary_text)
    if mchain:
        summary["chain"] = mchain.group(1).strip()

    # ---------------- shpan：收盘分析 ----------------
    # 一、市场整体情绪
    k1 = find_section(shpan, "一、市场整体情绪")
    k2 = find_section(shpan, "二、指数技术形态")
    sec_k1 = (k1, k2 if k2 > 0 else len(shpan))
    stat_rows = table_after(shpan, sec_k1, "核心数据解读")
    stats = []
    for r in stat_rows:
        if len(r) < 5:
            continue
        stats.append({
            "label": r[0].strip(),
            "today": r[1].strip(),
            "yesterday": r[2].strip(),
            "change": r[3].strip(),
            "eval": r[4].strip(),
        })

    # 二、指数技术形态
    k3 = find_section(shpan, "三、热点板块")
    sec_k2 = (k2, k3 if k3 > 0 else len(shpan))
    kline_rows = table_after(shpan, sec_k2, "今日关键")
    kline = kv_table(kline_rows)
    point_rows = table_after(shpan, sec_k2, "关键点位")
    points = []
    for r in point_rows:
        if len(r) < 3:
            continue
        points.append({"pos": r[0].strip(), "level": r[1].strip(), "meaning": r[2].strip()})

    # 三、热点板块
    k4 = find_section(shpan, "四、连板股表现")
    sec_k3 = (k3, k4 if k4 > 0 else len(shpan))
    sector_rank_rows = table_after(shpan, sec_k3, "强势板块排序")
    sectors = []
    for r in sector_rank_rows:
        if len(r) < 5:
            continue
        sectors.append({
            "rank": r[0].strip(),
            "name": r[1].strip(),
            "limitUpCount": r[2].strip(),
            "height": r[3].strip(),
            "rating": r[4].strip(),
        })

    # 四、连板结构
    k5 = find_section(shpan, "五、风险提示")
    sec_k4 = (k4, k5 if k5 > 0 else len(shpan))
    ladder_rows = table_after(shpan, sec_k4, "连板结构")
    ladder = []
    for r in ladder_rows:
        if len(r) < 4:
            continue
        ladder.append({
            "height": r[0].strip(),
            "count": r[1].strip(),
            "stocks": r[2].strip(),
            "direction": r[3].strip(),
        })

    # 五、风险提示
    k6 = find_section(shpan, "六、明日展望")
    sec_k5 = (k5, k6 if k6 > 0 else len(shpan))
    risk_rows = table_after(shpan, sec_k5, "负面指标汇总")
    risk = []
    for r in risk_rows:
        if len(r) < 3:
            continue
        risk.append({"item": r[0].strip(), "status": r[1].strip(), "level": r[2].strip()})

    data = {
        "date": date,
        "overview": {"stats": drop_header(stats)},
        "indexTech": {
            "kline": {k: v for k, v in kline.items() if k not in ("指标",)},
            "points": drop_header(points),
            "waves": drop_header(waves),
            "overview": {k: v for k, v in overview.items() if k not in ("项目",)},
            "keyPoints": key_points,
            "shape": shape,
        },
        "news": news,
        "resonance": {
            "strong": drop_header(resonance["strong"]),
            "weak": drop_header(resonance["weak"]),
        },
        "sectors": drop_header(sectors),
        "ladder": drop_header(ladder),
        "movers": {
            "lianban": drop_header(movers["lianban"]),
            "dieting": drop_header(movers["dieting"]),
            "zhaban": drop_header(movers["zhaban"]),
        },
        "cm20": cm20,
        "risk": drop_header(risk),
        "summary": summary,
    }
    write_json(d / "panmian.json", data)
    print(f"[extract] 完成：{date}")
    print(f"  六段波段 {len(waves)} | 新闻 {len(news)} | 强势板块 {len(resonance['strong'])} | "
          f"弱势板块 {len(resonance['weak'])} | 热点板块 {len(sectors)} | 连板梯队 {len(ladder)}")
    print(f"  异动：连板 {len(movers['lianban'])} / 跌停 {len(movers['dieting'])} / 炸板 {len(movers['zhaban'])} | "
          f"统计 {len(stats)} | 关键点位 {len(points)} | 风险 {len(risk)}")
    print(f"  指数量能点 {len(key_points)} | 形态定性 '{shape['label']}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
