# -*- coding: utf-8 -*-
"""解析龙虎榜分析文档（txt）→ data/<date>/views.json（LhbData）。

文档 8 节：整体概况 / 净买入卖出前十 / 机构动向 / 游资席位 / 资金共振 /
三日趋势 / 异动原因统计 / 总结。数字、金额、占比全部由原文提取，可溯源。

用法: python scripts/parse_lhb.py --date 20261225
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from common import data_dir, normalize_date, setup_stdio, write_json

AMOUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(亿|万)(?:元)?")
CHANGE_RE = re.compile(r"([+-]?[0-9]+(?:\.[0-9]+)?)%")


def net_yi(text: str) -> float:
    """金额文字 → 亿元数值（净买入/卖出条形归一）。"""
    m = AMOUNT_RE.search(text or "")
    if not m:
        return 0.0
    val = float(m.group(1))
    return val if m.group(2) == "亿" else round(val / 10000, 6)


def change_pct(text: str) -> float:
    m = CHANGE_RE.search(text or "")
    return float(m.group(1)) if m else 0.0


def parse_tables(text: str) -> list[list[list[str]]]:
    """提取所有表格（markdown `|` 管道表（首尾可不带 `|`）或 TSV 制表符表）。"""
    lines = text.splitlines()
    tables: list[list[list[str]]] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if "|" in line and "\t" not in line:
            block: list[list[str]] = []
            while i < len(lines) and "|" in lines[i] and "\t" not in lines[i]:
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if len(cells) >= 2 and not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                    block.append(cells)
                i += 1
            if block:
                tables.append(block)
        elif "\t" in line:
            block: list[list[str]] = []
            while i < len(lines) and "\t" in lines[i]:
                cells = [c.strip() for c in lines[i].split("\t")]
                if len(cells) >= 2 and not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                    block.append(cells)
                i += 1
            if block:
                tables.append(block)
        else:
            i += 1
    return tables


def find_table(tables: list[list[list[str]]], header: list[str]) -> tuple[list[list[str]] | None, dict[str, int]]:
    """匹配表头包含 header 各列名（顺序无关、含包容差），返回 (table, 全部列名→索引)。

    返回的 idx 覆盖该表全部表头列（含「涨跌幅/异动原因/备注」等），供 parse_rank_rows
    按名取列。源文表格列可能插入「板块」列（净买入额从索引2移到索引3），因此按列名定位。
    """
    for t in tables:
        if not t or len(t[0]) < 3:
            continue
        hdr = t[0]
        idx: dict[str, int] = {}
        for i, c in enumerate(hdr):
            if c:
                idx[c] = i
        # 必需列：精确存在或互为子串（如「净买入额(万元)」）
        ok = True
        for name in header:
            if name in idx:
                continue
            alias = next((c for c in idx if name in c or c in name), None)
            if alias is None:
                ok = False
                break
            idx[name] = idx[alias]
        if ok:
            return t, idx
    return None, {}


def _is_date_cell(c: str) -> bool:
    return bool(re.search(r"\d+月\d+日", c) or re.search(r"\d{4}-\d{2}-\d{2}", c))


def find_trend_table(tables: list[list[list[str]]]) -> list[list[str]] | None:
    """三日趋势表：表头「维度 | 12月X日 | 12月X日 | 12月X日」（日期随文档变化）。"""
    for t in tables:
        if t and len(t[0]) >= 4 and t[0][0] == "维度":
            if all(_is_date_cell(c) for c in t[0][1:4]):
                return t
    return None


def parse_rank_rows(table: list[list[str]], idx: dict[str, int], net_name: str) -> list[dict]:
    """按列名索引解析榜单行（兼容有无「板块」列、列序变化）。net_name 指定金额列名。"""
    seq_i = idx.get("序号", 0)
    name_i = idx.get("股票名称", 1)
    net_i = idx.get(net_name, 2)
    chg_i = idx.get("涨跌幅", None)
    reason_i = idx.get("异动原因", None) or idx.get("备注", None)
    rows = []
    for r in table[1:]:
        if len(r) <= max(seq_i, name_i, net_i):
            continue
        net = r[net_i]
        change = r[chg_i] if (chg_i is not None and chg_i < len(r)) else ""
        reason = r[reason_i] if (reason_i is not None and reason_i < len(r)) else ""
        rows.append(
            {
                "rank": int(r[seq_i]) if r[seq_i].isdigit() else len(rows) + 1,
                "name": r[name_i],
                "net": net,
                "netYi": net_yi(net),
                "change": change,
                "changePct": change_pct(change),
                "reason": reason,
            }
        )
    return rows


def short_seat_name(full: str) -> str:
    s = full
    s = s.replace("证券股份有限公司", "·").replace("证券营业部", "").replace("营业部", "")
    s = s.replace("股份有限公司", "·")
    return s.strip(" &") or full


def clean_stock(s: str) -> str:
    for p in (
        "同时杀入", "深度买入", "大举买入", "主导买入", "分别买入", "协同介入",
        "积极买入", "同时", "杀入", "抢筹", "扫货", "买入", "介入", "卖出",
        "联手", "参与", "主导", "协同", "大举", "积极", "发力", "砸盘",
    ):
        if s.startswith(p):
            s = s[len(p):]
            break
    return s.strip("，。；、 ")


def parse_seats(text: str) -> list[dict]:
    """解析「活跃席位：」块：每行「营业部： 描述」，提取（股名, 净买入额）。"""
    start = text.find("活跃席位：")
    if start < 0:
        return []
    end_markers = ["协同作战：", "游资卖出案例："]
    ends = [text.find(m, start) for m in end_markers]
    ends = [e for e in ends if e >= 0]
    end = min(ends) if ends else len(text)
    block = text[start:end]
    seats: list[dict] = []
    primary = re.compile(r"([\u4e00-\u9fa5]{2,6})（净买入([0-9.]+[万亿]元)）")
    fallback = re.compile(r"([\u4e00-\u9fa5]{2,6})[，、]分别买入([0-9.]+[万亿]元)与([0-9.]+[万亿]元)")
    for line in block.splitlines():
        line = line.strip()
        if not line or "：" not in line:
            continue
        name, desc = line.split("：", 1)
        if len(name) > 80 or not re.search(r"证券|营业部", name):
            continue
        buys: list[dict] = []
        # 「名称（净买入金额）」 / 「名称（买入金额）」 / 「名称（卖出金额）」
        for stock, amt in re.findall(r"([\u4e00-\u9fa5A-Za-z0-9*]{2,8})（(?:净)?(?:买入|卖出)([0-9.]+[万亿]元?)）", desc):
            buys.append({"stock": clean_stock(stock), "net": f"{amt}"})
        if not buys:
            # 「分别买入A与B」 / 「狂买名称金额」
            for stock, a1, a2 in re.findall(
                r"([\u4e00-\u9fa5A-Za-z0-9*]{2,8})[，、]?(?:分别|协同)?(?:净)?买入([0-9.]+[万亿]元?)与([0-9.]+[万亿]元?)", desc
            ):
                buys.append({"stock": clean_stock(stock), "net": f"{a1}"})
                buys.append({"stock": clean_stock(stock), "net": f"{a2}"})
        if not buys:
            for stock, amt in re.findall(
                r"(?:狂买|买入|净买入|杀入|主导买入|深度买入|大举买入|抢筹)([\u4e00-\u9fa5A-Z*]{2,8})([0-9.]+[万亿]元?)", desc
            ):
                buys.append({"stock": clean_stock(stock), "net": f"{amt}"})
        seats.append({"name": name.strip(), "short": short_seat_name(name), "buys": buys})
    return seats


def parse_coop(text: str) -> list[dict]:
    start = text.find("协同作战：")
    if start < 0:
        return []
    end_markers = ["游资卖出案例：", "5. 资金共振方向"]
    ends = [text.find(m, start) for m in end_markers]
    ends = [e for e in ends if e >= 0]
    end = min(ends) if ends else len(text)
    block = text[start:end]
    coop: list[dict] = []
    for line in block.splitlines():
        line = line.strip()
        m = re.search(r"在([\u4e00-\u9fa5]{2,6})的买方席位中，(.+?)(?:五家|多家|数家)?游资席位(.+)", line)
        if not m:
            continue
        target = m.group(1)
        seats_raw = m.group(2)
        seats = [s.replace("以及", "").strip() for s in re.split(r"[、]|以及", seats_raw) if s.strip()]
        note = re.sub(r"[\u4e00-\u9fa5]+游资席位", "", m.group(3)).strip("，。 ") or "多家游资席位协同合力"
        coop.append({"target": target, "seats": seats, "note": note})
    return coop


def parse_resonance(text: str) -> list[dict]:
    start = text.find("5. 资金共振方向")
    if start < 0:
        return []
    end = text.find("6. 三日趋势对比", start)
    if end < 0:
        end = len(text)
    block = text[start:end]
    res: list[dict] = []
    direction = ""
    stocks: list[str] = []
    for line in block.splitlines():
        line = line.strip()
        if not line:
            continue
        if "代表个股" in line:
            _, _, rest = line.partition("：")
            stocks = [s.strip("，。；、 ") for s in re.split(r"[、，]", rest) if s.strip()]
        elif "共振表现" in line:
            note = line.partition("：")[2].strip()
            if direction and stocks:
                res.append({"direction": direction, "stocks": stocks, "note": note})
                stocks = []
        elif line.endswith("：") and len(line) < 30:
            direction = line[:-1].strip()
    return res


def parse_trend(table: list[list[str]]) -> list[dict]:
    rows = []
    for r in table[1:]:
        if len(r) < 4:
            continue
        rows.append({"dim": r[0], "d1": r[1], "d2": r[2], "d3": r[3]})
    return rows


def parse_reasons_rest(rest: str, name: str) -> list[dict]:
    """从「N 次」/「N次（说明）」/「X（N次）」/「涨幅达20%累计N次」解析异动原因条目。"""
    out: list[dict] = []
    rest = rest.strip()
    if "涨幅达20%累计" in rest or "跌幅达20%累计" in rest:
        for side, label in (("涨幅", "累计涨幅偏离达20%"), ("跌幅", "累计跌幅偏离达20%")):
            mm = re.search(rf"{side}达20%累计(\d+)次", rest)
            if mm:
                out.append({"name": label, "count": int(mm.group(1)), "note": "连续三个交易日累计偏离达20%"})
        return out
    subs = re.findall(r"([^，。；]+?)（(\d+)次）", rest)
    if subs:
        for sub_name, cnt in subs:
            out.append({"name": _clean_reason_name(sub_name), "count": int(cnt), "note": sub_name.strip()})
        return out
    mm = re.match(r"^(\d+)\s*次(?:（(.+?)）)?$", rest)
    if mm:
        out.append({"name": _clean_reason_name(name), "count": int(mm.group(1)), "note": mm.group(2) or name})
        return out
    mm = re.search(r"(\d+)\s*次", rest)
    if mm:
        out.append({"name": _clean_reason_name(name), "count": int(mm.group(1)), "note": rest})
    return out


def _clean_reason_name(name: str) -> str:
    name = name.replace("有价格涨跌幅限制的", "").replace("的证券", "").replace("证券", "")
    return name.strip()


def parse_reasons(text: str) -> list[dict]:
    start = text.find("7. 异动原因统计分类")
    if start < 0:
        return []
    end = text.find("8. 龙虎榜总结", start)
    if end < 0:
        end = len(text)
    block = text[start:end]
    reasons: list[dict] = []
    # 百分比格式（20261229 起）：- **原因名（28%）：** 说明 → count 存百分比整数
    pct_re = re.compile(r"^[-*]\s*\*\*(.+?)\s*（(\d+(?:\.\d+)?)%）\s*[：:]\s*(.+)$")
    for line in block.splitlines():
        line = line.strip()
        if not line:
            continue
        mp = pct_re.match(line)
        if mp:
            note = mp.group(3).strip().lstrip("*").strip()
            reasons.append({"name": mp.group(1).strip(), "count": int(float(mp.group(2))), "note": note})
            continue
        m = re.match(r"^\d+[.、]\s*(.+?)[：:]\s*(.+)$", line)
        if m:
            name, rest = m.group(1), m.group(2).strip()
            reasons.extend(parse_reasons_rest(rest, name))
            continue
        # 非编号行（历史日期模板）：「名称： N 次」
        m2 = re.match(r"^([^：:]{2,40}?)[：:]\s*(.+)$", line)
        if m2:
            name, rest = m2.group(1).strip(), m2.group(2).strip()
            if re.search(r"\d+\s*次", rest):
                reasons.extend(parse_reasons_rest(rest, name))
    return reasons


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    raw_path = d / "lhb_raw.txt"
    if not raw_path.exists():
        raise SystemExit(f"缺少 {raw_path}，请先运行 scripts/fetch_lhb.py --date {date}")
    text = raw_path.read_text(encoding="utf-8")

    tables = parse_tables(text)

    # 1. 整体概况
    sentiment_m = re.search(r"市场情绪[：:]\s*(.+)", text)
    structure_m = re.search(r"资金结构[：:]\s*(.+)", text)
    battlefield_m = re.search(r"主要战场[：:]\s*(.+)", text)
    sentiment = sentiment_m.group(1).strip() if sentiment_m else ""
    structure = structure_m.group(1).strip() if structure_m else ""
    battlefield = battlefield_m.group(1).strip() if battlefield_m else ""
    leaders_m = re.search(r"以(.+?)为代表的龙头个股受到资金大力追捧", sentiment)
    leaders = [s.strip() for s in leaders_m.group(1).split("、")] if leaders_m else []
    exits_m = re.search(r"前期强势股如(.+?)等遭遇资金剧烈出逃", sentiment)
    exits = [s.strip() for s in exits_m.group(1).split("、")] if exits_m else []

    # 2-4. 榜单
    net_buy_t, ni = find_table(tables, ["序号", "股票名称", "净买入额"])
    net_sell_t, si = find_table(tables, ["序号", "股票名称", "净卖出额"])
    org_buy_t, ob = find_table(tables, ["序号", "股票名称", "机构净额"])
    org_sell_t, osi = find_table(tables, ["序号", "股票名称", "机构净卖出额"])
    trend_t = find_trend_table(tables)

    net_buy = parse_rank_rows(net_buy_t, ni, "净买入额") if net_buy_t else []
    net_sell = parse_rank_rows(net_sell_t, si, "净卖出额") if net_sell_t else []
    org_buy = parse_rank_rows(org_buy_t, ob, "机构净额") if org_buy_t else []
    org_sell = parse_rank_rows(org_sell_t, osi, "机构净卖出额") if org_sell_t else []
    trend = parse_trend(trend_t) if trend_t else []
    # 三日趋势表头日期（如 ["12月29日","12月30日","12月31日"]），供画面表头动态显示
    trend_dates = [c.strip() for c in trend_t[0][1:4]] if trend_t else []

    # 龙头/出逃兜底：源文未显式给出时，取净买入/净卖出前三名
    if not leaders:
        leaders = [r["name"] for r in net_buy[:3] if r.get("name")]
    if not exits:
        exits = [r["name"] for r in net_sell[:3] if r.get("name")]

    date_text = f"{date[0:4]}-{date[4:6]}-{date[6:8]}"
    first_line = text.splitlines()[0].strip() if text.strip() else ""
    title = re.sub(r"^\s*\d+月\d+日\s*", "", first_line).strip() or "龙虎榜数据分析报告"

    views = {
        "date": date,
        "dateText": date_text,
        "title": title,
        "overview": {
            "sentiment": sentiment,
            "structure": structure,
            "battlefield": battlefield,
            "leaders": leaders,
            "exits": exits,
        },
        "netBuy": net_buy,
        "netSell": net_sell,
        "orgBuy": org_buy,
        "orgSell": org_sell,
        "seats": parse_seats(text),
        "coop": parse_coop(text),
        "resonance": parse_resonance(text),
        "trend": trend,
        "trendDates": trend_dates,
        "reasons": parse_reasons(text),
    }
    write_json(d / "views.json", views)

    # 打印核对摘要
    print(f"[parse-lhb] 日期 {date_text} | {title}")
    print(f"  净买入 {len(net_buy)} 净卖出 {len(net_sell)} | 机构买 {len(org_buy)} 卖 {len(org_sell)}")
    print(f"  席位 {len(views['seats'])} 协同 {len(views['coop'])} 共振 {len(views['resonance'])}")
    print(f"  趋势 {len(trend)} 异动原因 {len(views['reasons'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
