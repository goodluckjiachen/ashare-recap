# -*- coding: utf-8 -*-
"""个股复盘：按 6 条规则确定复盘个股名单（不含 ST），生成解说词与分时/K线图。

规则（不含 ST）：
  1. 当天市场最高连板的股票（可多只）
  2. 昨天市场最高连板今日断板的股票
  3. 创业板、科创板连续两天涨停的股票
  4. 龙虎榜净买入最多的股票
  5. 龙虎榜净卖出最多的股票
  6. 连续三天或三天以上跌停的股票

输出：
  data/<date>/movers.json                 选股名单（含规则、代码、题材、图表路径）
  data/<date>/views.json  -> moversReview 供画面叠层使用（build_timeline 注入 reveal）
  data/<date>/script.json -> 个股复盘段解说词（按规则顺序逐只点名）
  public/data/<date>/charts/movers_<code>.png  当日分时 + 近15日K（参考 ashare-tucao-remotion-auto）

用法: python scripts/build_movers.py --date 20261225 [--force] [--no-charts]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

DARK = "#0b1020"; CARD = "#131a2e"
UP = "#ff4d5e"; DOWN = "#25e08a"
TEXT = "#eef3ff"; MUTED = "#9fb2d8"; GRID = "#2a3552"; ACCENT = "#ffb02e"

GEM_STAR_PREFIX = ("300", "301", "688", "689")


def is_st(name: str) -> bool:
    return "ST" in (name or "").upper()


def http_json(url: str, retries: int = 3, timeout: int = 20):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.6 * (i + 1))
    raise RuntimeError(f"fetch failed {url}: {last}")


def market_prefix(code: str) -> str:
    return "sh" if code.startswith(("6", "9")) else "sz"


def parse_stage(stage: str) -> tuple[int | None, int | None]:
    if stage == "首板":
        return 0, 1
    m = re.search(r"(\d+)\s*进\s*(\d+)", stage or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def board_label(y: int) -> str:
    return "首板" if y <= 1 else f"{y}板"


def load_code_map() -> dict[str, str]:
    """股票名称 -> 6位代码（archive + 本地 A_stock_list.csv 兜底）。"""
    mp: dict[str, str] = {}
    base = Path(__file__).resolve().parents[2]
    for p in (base / "pmfp" / "data" / "A_stock_list.csv", Path(__file__).resolve().parents[1] / "data" / "A_stock_list.csv"):
        if not p.exists():
            continue
        for enc in ("utf-8-sig", "gbk", "utf-8"):
            try:
                with open(p, encoding=enc, newline="") as f:
                    for row in csv.DictReader(f):
                        code = str(row.get("code") or row.get("代码") or "").strip().zfill(6)
                        name = str(row.get("name") or row.get("名称") or "").strip()
                        if code and name:
                            mp.setdefault(name, code)
                break
            except Exception:  # noqa: BLE001
                continue
    return mp


def load_lhbfp_views(date: str) -> dict:
    p = Path(__file__).resolve().parents[2] / "lhbfp" / "data" / date / "views.json"
    return read_json(p) or {}


def select_movers(date: str) -> list[dict]:
    d = data_dir(date)
    arc = read_json(d / "archive.json") or {}
    details = ((arc.get("jinji") or {}).get("details") or {})
    review_stocks = ((arc.get("review") or {}).get("stocks") or [])
    lhb = load_lhbfp_views(date)
    code_map = load_code_map()
    rev_by_code = {str(s.get("symbol", "")).zfill(6): s for s in review_stocks}
    rev_by_name = {str(s.get("stock_chi_name", "")): s for s in review_stocks}

    # 今日涨停晋级明细
    entries: list[dict] = []
    for stage, lst in details.items():
        x, y = parse_stage(stage)
        for e in lst or []:
            code = str(e.get("code", "")).zfill(6)
            name = str(e.get("name", "")).strip()
            rs = rev_by_code.get(code) or rev_by_name.get(name) or {}
            plates = (((rs.get("surge_reason") or {}).get("related_plates")) or [])
            theme = str(e.get("concept") or (plates[0].get("plate_name") if plates else "") or "").strip()
            entries.append({
                "code": code, "name": name, "stage": stage, "x": x, "y": y,
                "status": str(e.get("status", "")), "change": str(e.get("change", "")),
                "theme": theme, "market": e.get("market", ""),
            })

    def add_theme(code: str, name: str) -> tuple[str, dict]:
        rs = rev_by_code.get(code) or rev_by_name.get(name) or {}
        plates = (((rs.get("surge_reason") or {}).get("related_plates")) or [])
        return (str(plates[0].get("plate_name") if plates else "") or "").strip(), rs

    selected: list[dict] = []
    seen: dict[str, dict] = {}

    def push(item: dict) -> None:
        if not item.get("code") or not item.get("name") or is_st(item["name"]):
            return
        key = item["code"]
        if key in seen:
            if item["rule"] not in seen[key].setdefault("rules", [seen[key]["rule"]]):
                seen[key]["rules"].append(item["rule"])
            return
        item.setdefault("rules", [item["rule"]])
        seen[key] = item
        selected.append(item)

    # 规则1：当天市场最高连板（今日晋级成功，最高板数）
    succ = [e for e in entries if e["status"] == "成" and e.get("y") and not is_st(e["name"])]
    if succ:
        max_y = max(e["y"] for e in succ)
        for e in succ:
            if e["y"] == max_y:
                push({"rule": 1, "ruleLabel": "当日最高连板", "code": e["code"], "name": e["name"],
                      "board": board_label(max_y), "theme": e["theme"],
                      "note": f"{board_label(max_y)} · {e['theme']}".strip(" ·"), "change": e["change"]})

    # 规则2：昨天市场最高连板今日断板（今日晋级明细中昨日板数最高一档里 炸/败）
    xs = [e["x"] for e in entries if e.get("x") is not None]
    if xs:
        max_x = max(xs)
        for e in entries:
            if e.get("x") == max_x and e["status"] != "成" and not is_st(e["name"]):
                push({"rule": 2, "ruleLabel": "昨日最高连板今日断板", "code": e["code"], "name": e["name"],
                      "board": f"昨日{max_x}板", "theme": e["theme"],
                      "note": f"昨日{max_x}板 · 今日断板", "change": e["change"]})

    # 规则3：创业板、科创板连续两天涨停（今日晋级成功且连板数>=2）
    for e in succ:
        if e["code"].startswith(GEM_STAR_PREFIX) and e["y"] >= 2:
            push({"rule": 3, "ruleLabel": "创业板/科创板连续两天涨停", "code": e["code"], "name": e["name"],
                  "board": board_label(e["y"]), "theme": e["theme"],
                  "note": f"{board_label(e['y'])} · {e['theme']}".strip(" ·"), "change": e["change"]})

    # 规则4/5：龙虎榜净买入/净卖出最多（取第一条非 ST）
    for rule, key, label in ((4, "netBuy", "龙虎榜净买入最多"), (5, "netSell", "龙虎榜净卖出最多")):
        rows = lhb.get(key) or []
        for r in rows:
            name = str(r.get("name", "")).strip()
            if not name or is_st(name):
                continue
            code = code_map.get(name, "")
            if not code:
                for c, rs in rev_by_code.items():
                    if rs.get("stock_chi_name") == name:
                        code = c
                        break
            if not code:
                for c, rs in rev_by_name.items():
                    pass
            if not code:
                continue
            theme, rs = add_theme(code, name)
            net = str(r.get("net") or "")
            push({"rule": rule, "ruleLabel": label, "code": code, "name": name,
                  "board": "", "theme": theme,
                  "note": f"{'净买入' if rule == 4 else '净卖出'}{net}", "net": net,
                  "change": str(r.get("change") or "")})
            break

    # 规则6：连续三天或以上跌停
    down = [s for s in review_stocks if int(s.get("limit_down_days") or 0) >= 3
            and not is_st(str(s.get("stock_chi_name", "")))]
    down.sort(key=lambda s: (-int(s.get("limit_down_days") or 0), str(s.get("symbol", ""))))
    for s in down:
        code = str(s.get("symbol", "")).zfill(6)
        name = str(s.get("stock_chi_name", "")).strip()
        days = int(s.get("limit_down_days") or 0)
        theme, _ = add_theme(code, name)
        push({"rule": 6, "ruleLabel": "连续三天及以上跌停", "code": code, "name": name,
              "board": "", "theme": theme,
              "note": f"连续{days}天跌停", "days": days,
              "change": f"{float(s.get('change_percent') or 0) * 100:.2f}%"})

    for it in selected:
        it["market"] = market_prefix(it["code"])
    return selected


def _net_text(it: dict) -> str:
    """金额文案：去掉末尾「元」（如 4.01亿元 → 4.01亿），与解说模板一致。"""
    return re.sub(r"元$", "", str(it.get("net") or "").strip())


def build_narration(items: list[dict]) -> str:
    """个股复盘解说词模板（按规则顺序逐句，通用任意交易日）：

    规则1：{name}市场最高连板，{X}板。
    规则2：{name}昨天市场最高连板，今天断板。
    规则3：{name}{创业板/科创板}连续两天涨停，{X}板。
    规则4：{name}龙虎榜净买入{金额}。
    规则5：{name}龙虎榜净卖出{金额}。
    规则6：{name}连续{N}天跌停，其余…等亦连日跌停。
    """
    by_rule: dict[int, list[dict]] = {}
    for it in items:
        by_rule.setdefault(it["rule"], []).append(it)
    parts: list[str] = []
    for x in by_rule.get(1) or []:
        parts.append(f"{x['name']}市场最高连板，{x.get('board', '')}。")
    for x in by_rule.get(2) or []:
        parts.append(f"{x['name']}昨天市场最高连板，今天断板。")
    for x in by_rule.get(3) or []:
        code = str(x.get("code", ""))
        mkt = "科创板" if code.startswith(("688", "689")) else "创业板"
        parts.append(f"{x['name']}{mkt}连续两天涨停，{x.get('board', '')}。")
    if by_rule.get(4):
        x = by_rule[4][0]
        parts.append(f"{x['name']}龙虎榜净买入{_net_text(x)}。")
    if by_rule.get(5):
        x = by_rule[5][0]
        parts.append(f"{x['name']}龙虎榜净卖出{_net_text(x)}。")
    if by_rule.get(6):
        its = by_rule[6]
        first = its[0]
        days = first.get("days")
        if not days:
            m = re.search(r"(\d+)天", str(first.get("note") or ""))
            days = int(m.group(1)) if m else 0
        s = f"{first['name']}连续{days}天跌停"
        rest = [x["name"] for x in its[1:]]
        if rest:
            s += f"，{'、'.join(rest)}等亦连日跌停。"
        else:
            s += "。"
        parts.append(s)
    return "".join(parts)


# ---------------------------------------------------------------------------
# 图表数据：腾讯行情（当日分时 + 日K），参考 ashare-tucao-remotion-auto
# ---------------------------------------------------------------------------

def fetch_intraday(code: str, date: str) -> dict | None:
    sym = market_prefix(code) + code
    try:
        d = http_json(f"https://web.ifzq.gtimg.cn/appstock/app/day/query?code={sym}")
        days = (((d.get("data") or {}).get(sym) or {}).get("data")) or []
        for day in days:
            if str(day.get("date")) != date:
                continue
            rows = []
            for line in day.get("data") or []:
                p = line.split()
                if len(p) < 2:
                    continue
                t = p[0]
                if not ((t >= "0930" and t <= "1130") or (t >= "1300" and t <= "1500")):
                    continue
                rows.append({"time": f"{t[:2]}:{t[2:]}", "price": float(p[1])})
            if rows:
                return {"name": sym, "date": date, "prec": day.get("prec"), "trends": rows}
    except Exception as e:  # noqa: BLE001
        print(f"  [movers] 分时获取失败 {code}: {e}", flush=True)
    return None


def fetch_kline(code: str, date: str, n: int = 60) -> dict | None:
    sym = market_prefix(code) + code
    y, m, dd = int(date[:4]), int(date[4:6]), int(date[6:8])
    from datetime import date as _date, timedelta
    end = _date(y, m, dd)
    start = end - timedelta(days=140)
    try:
        url = (f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,"
               f"{start.isoformat()},{end.isoformat()},{n + 40},qfq")
        d = http_json(url)
        node = (d.get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day") or []
        out = []
        for r in rows:
            if len(r) < 6:
                continue
            dt = str(r[0])
            if dt > end.isoformat():
                continue
            out.append({"date": dt, "open": float(r[1]), "close": float(r[2]),
                        "high": float(r[3]), "low": float(r[4]), "volume": float(r[5])})
        if out:
            return {"name": sym, "kline": out}
    except Exception as e:  # noqa: BLE001
        print(f"  [movers] K线获取失败 {code}: {e}", flush=True)
    return None


def _find_font():
    cands = [
        r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyh.ttf", r"C:\Windows\Fonts\simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def plot_stock(item: dict, intraday: dict, kline: dict, out_path: Path, date: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    font_path = _find_font()
    if font_path:
        fp = font_manager.FontProperties(fname=font_path)
        plt.rcParams["font.family"] = fp.get_name()
    else:
        fp = font_manager.FontProperties(family="sans-serif")
    plt.rcParams["axes.unicode_minus"] = False

    date_label = f"{int(date[4:6])}月{int(date[6:8])}日"
    rows = kline["kline"][-15:]
    prev = float(intraday.get("prec") or (kline["kline"][-2]["close"] if len(kline["kline"]) >= 2 else rows[-1]["close"]))
    last = rows[-1]
    prices = [p["price"] for p in intraday["trends"]]
    times = [p["time"] for p in intraday["trends"]]
    xs = list(range(len(prices)))
    chg = (last["close"] / prev - 1) * 100 if prev else 0.0
    color = UP if chg >= 0 else DOWN

    fig = plt.figure(figsize=(13, 7.5))
    fig.patch.set_facecolor(DARK)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.15, 1], wspace=0.28)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1])
    for ax in (ax1, ax2):
        ax.set_facecolor(CARD)
        ax.grid(True, color=GRID, lw=0.6, alpha=0.5)
        ax.set_axisbelow(True)
        for sp in ax.spines.values():
            sp.set_color(GRID)
        ax.tick_params(colors=MUTED, labelsize=12)

    ax1.plot(xs, prices, color=color, lw=2)
    ax1.fill_between(xs, prev, prices, color=color, alpha=0.12)
    ax1.axhline(prev, color=MUTED, ls="--", lw=1.2)
    ax1.text(1, prev, f"昨收 {prev:.2f}", color=MUTED, fontsize=11, fontproperties=fp, va="bottom")
    ax1.set_title(f"{item['name']} {date_label}分时 {chg:+.2f}%", color=color,
                  fontsize=17, fontweight="bold", fontproperties=fp)
    step = max(1, len(prices) // 6)
    ax1.set_xticks(xs[::step])
    ax1.set_xticklabels([times[i] for i in xs[::step]], fontproperties=fp)
    lo_i = min(xs, key=lambda i: prices[i])
    hi_i = max(xs, key=lambda i: prices[i])
    ax1.scatter([lo_i], [prices[lo_i]], color=ACCENT, s=45, zorder=5)
    ax1.scatter([hi_i], [prices[hi_i]], color=UP, s=40, zorder=5)
    ax1.annotate(f"{prices[hi_i]:.2f}", (hi_i, prices[hi_i]), xytext=(0, 12),
                 textcoords="offset points", color=UP, fontsize=11, fontweight="bold",
                 ha="center", fontproperties=fp)
    ax1.annotate(f"{prices[lo_i]:.2f}", (lo_i, prices[lo_i]), xytext=(0, -18),
                 textcoords="offset points", color=ACCENT, fontsize=11, fontweight="bold",
                 ha="center", fontproperties=fp)

    kx = list(range(len(rows)))
    for i, r in enumerate(rows):
        c = UP if r["close"] >= r["open"] else DOWN
        ax2.plot([i, i], [r["low"], r["high"]], color=c, lw=1.5)
        y0, y1 = min(r["open"], r["close"]), max(r["open"], r["close"])
        ax2.add_patch(plt.Rectangle((i - 0.32, y0), 0.64, max(y1 - y0, 0.01),
                                    facecolor=c, edgecolor=c, lw=1))
    ax2.set_title(f"{item['name']} 近15日K", color=TEXT, fontsize=17, fontweight="bold", fontproperties=fp)
    ax2.set_xticks(kx[::3])
    ax2.set_xticklabels([r["date"][5:] for r in rows][::3], rotation=40, ha="right", fontproperties=fp)
    fig.text(0.5, 0.02, date_label, color="#6b7da3", fontsize=12, ha="center", fontproperties=fp)
    plt.tight_layout(rect=(0, 0.05, 1, 1))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_path), dpi=110, facecolor=DARK, bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-charts", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    pub = public_dir(date)

    items = select_movers(date)
    print(f"[movers] {date} 选中 {len(items)} 只：", flush=True)
    for it in items:
        print(f"   规则{it['rule']} {it['code']} {it['name']} | {it['ruleLabel']} | {it.get('note','')}", flush=True)

    # 规则6：连续≥3天跌停股票数量 > 2 时，仅连续跌停天数最多的股票显示分时/K线图，
    # 其余只在解说词中描述、不显示图。
    rule6_items = [it for it in items if it["rule"] == 6]
    if len(rule6_items) > 2:
        max_days = max(int(it.get("days") or 0) for it in rule6_items)
        for it in rule6_items:
            it["showChart"] = int(it.get("days") or 0) == max_days
        print(f"[movers] 规则6 共{len(rule6_items)}只，仅连续跌停最多({max_days}天)的股票显示图表："
              f"{[it['name'] for it in rule6_items if it.get('showChart')]}", flush=True)

    charts_dir = pub / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    for it in items:
        chart_rel = f"data/{date}/charts/movers_{it['code']}.png"
        out_png = charts_dir / f"movers_{it['code']}.png"
        if it.get("showChart") is False:
            it["chart"] = ""
            if out_png.exists():
                try:
                    out_png.unlink()
                except OSError:
                    pass
            continue
        it["chart"] = chart_rel
        if args.no_charts:
            continue
        if out_png.exists() and not args.force:
            print(f"  [movers] 图表已存在 {out_png.name}", flush=True)
            continue
        intraday = fetch_intraday(it["code"], date)
        kline = fetch_kline(it["code"], date)
        if not intraday or not kline or len(kline["kline"]) < 2:
            print(f"  [movers] 跳过图表 {it['code']}（数据缺失 分时={bool(intraday)} K线={bool(kline)}）", flush=True)
            it["chart"] = ""
            continue
        try:
            plot_stock(it, intraday, kline, out_png, date)
            print(f"  [movers] 图表 {out_png.name} <- 分时{len(intraday['trends'])}点 / K线{len(kline['kline'])}根", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  [movers] 绘图失败 {it['code']}: {e}", flush=True)
            it["chart"] = ""
        time.sleep(0.15)

    narration = build_narration(items)
    print(f"[movers] 解说词（{len(narration)}字）：{narration}", flush=True)

    if args.no_write:
        return 0
    write_json(d / "movers.json", {"date": date, "items": items, "narration": narration})

    # views.json -> moversReview（供画面叠层；reveal 由 build_timeline 注入）
    views_path = d / "views.json"
    views = read_json(views_path) or {}
    views["moversReview"] = [{**it, "reveal": None} for it in items]
    write_json(views_path, views)

    # script.json -> 个股复盘段解说词
    sp = d / "script.json"
    script = read_json(sp)
    if script:
        hit = False
        for sec in script.get("sections") or []:
            if isinstance(sec, dict) and sec.get("kind") == "movers":
                sec["narration"] = narration
                hit = True
        if not hit:
            for sec in script.get("sections") or []:
                if isinstance(sec, dict) and sec.get("title") == "个股复盘":
                    sec["narration"] = narration
        write_json(sp, script)
        print(f"[movers] script.json 个股复盘段已更新（{hit}）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
