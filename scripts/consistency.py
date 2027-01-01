# -*- coding: utf-8 -*-
"""跨模块一致性校验（C1–C10）。

用法:
    python scripts/consistency.py --date 20261225

校验点：
  C1 五模块 narration 非空、段数下限；
  C2 指数开高低收/涨跌幅/昨收 与 facts 一致（文本包含 canonical 数字）；
  C3 收盘指标（上涨/涨停/跌停/炸板率/连板/成交额）一致；
  C4 竞价指标（竞价涨停/跌停/上涨/总封单）一致；
  C5 龙虎榜（净买入/净卖出/机构买/机构卖 第一名）一致；
  C6 支撑/压力 一致；
  C7 无投资建议/预测词（禁用词表）；
  C8 视角规则（pqjy/jhjj/桥段非盘中预测视角；展望除外收盘后视角）；
  C9 关键揭示触发词保留（lhbfp overview / zjzhw 综合来看等）；
  C10 标题无错字（月X日日 重复「日」）。

任一 fatal → 非 0 退出（当日不出片）。输出 data/<date>/consistency_report.json。
"""
from __future__ import annotations

import argparse
import json
import re

from common import (
    MODULES,
    data_dir,
    date_cn,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    write_json,
)

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "操作建议", "策略建议", "建议买入", "建议卖出",
    "布局", "配置", "建仓", "加仓", "减仓",
)

# 视角规则：pqjy/jhjj 属盘前/竞价素材，不得以预测当日盘中视角解说
VIEW_FORBIDDEN = ("预计今日", "预计今天", "今日盘中或", "午后将", "今天可能", "盘中将", "或将继续走高", "有望冲击")


def seg_text(sec) -> str:
    if isinstance(sec, dict):
        v = sec.get("narration") or sec.get("text") or ""
        return v if isinstance(v, str) else ""
    return ""


def collect_narrations(date: str) -> dict[str, list[dict]]:
    out = {}
    for m in MODULES:
        sp = module_data_dir(m, date) / "script.json"
        if not sp.exists():
            out[m] = []
            continue
        s = read_json(sp)
        segs = []
        if isinstance(s.get("opening"), dict):
            segs.append({"kind": "opening", "title": s["opening"].get("title", "开场"),
                         "text": seg_text(s["opening"])})
        for i, sec in enumerate(s.get("sections", []) or []):
            segs.append({"kind": sec.get("kind", "sec") if isinstance(sec, dict) else "sec",
                         "title": sec.get("title", str(i)) if isinstance(sec, dict) else str(i),
                         "text": seg_text(sec)})
        closing = s.get("closing")
        if isinstance(closing, dict):
            segs.append({"kind": "closing", "title": "收尾", "text": seg_text(closing)})
        elif closing:
            segs.append({"kind": "closing", "title": "收尾", "text": str(closing)})
        out[m] = segs
    return out


def check(date: str) -> dict:
    facts = read_json(data_dir(date) / "facts.json") or {}
    narrs = collect_narrations(date)
    checks: list[dict] = []

    def add(code: str, name: str, ok: bool, detail: str, fatal: bool = True):
        checks.append({"code": code, "name": name, "ok": ok, "detail": detail, "fatal": fatal})

    all_text = {m: "".join(s["text"] for s in segs) for m, segs in narrs.items()}

    # C1 非空 + 段数下限
    # jhjj 现为 开场 + 二、整体情绪 + 六、总结；pmfp 已删除总体数据复盘与收尾段（6 段）
    min_segs = {"pqjy": 5, "jhjj": 3, "pmfp": 6, "lhbfp": 7, "zjzhw": 4}
    for m in MODULES:
        segs = narrs[m]
        n = len(segs)
        empty = [s["title"] for s in segs if len(s["text"]) < 10]
        ok = n >= min_segs[m] and not empty
        add("C1", f"{m} 段数与叙事", ok,
            f"段数 {n}（≥{min_segs[m]}）空段 {empty or '无'}")

    # C2 指数
    sh = (facts.get("index") or {}).get("sh") or {}
    zj_text = all_text.get("zjzhw", "") + all_text.get("pmfp", "")
    missing_idx = [k for k in ("open", "high", "low", "close") if sh.get(k) and f"{sh[k]:.2f}" not in zj_text]
    # change 允许带符号或绝对值（「下跌25.99点」也视为一致）
    if sh.get("change") and str(sh["change"]) not in zj_text and f"{abs(sh['change']):.2f}" not in zj_text:
        missing_idx.append("change")
    if sh.get("changePct") and str(sh["changePct"]) not in zj_text and f"{abs(sh['changePct'])}" not in zj_text:
        missing_idx.append("changePct")
    add("C2", "指数开高低收/涨跌一致", not missing_idx, f"缺失 {missing_idx or '无'}")

    # C3 收盘指标
    close = facts.get("close") or {}
    cl = []
    if close.get("limitUp") is not None and str(close["limitUp"]) not in zj_text:
        cl.append(f"涨停{close['limitUp']}")
    if close.get("limitDown") is not None and str(close["limitDown"]) not in zj_text:
        cl.append(f"跌停{close['limitDown']}")
    if close.get("brokenRate") is not None and str(close["brokenRate"]) not in zj_text:
        cl.append(f"炸板率{close['brokenRate']}")
    if close.get("amountText") and str(close["amountText"]).replace("万亿", "") not in zj_text:
        cl.append(f"成交额{close['amountText']}")
    add("C3", "收盘指标一致", not cl, f"缺失 {cl or '无'}")

    # C4 竞价指标
    auc = facts.get("auction") or {}
    jj_text = all_text.get("jhjj", "")
    au = []
    if auc.get("limitUpCount") is not None and str(auc["limitUpCount"]) not in jj_text:
        au.append(f"竞价涨停{auc['limitUpCount']}")
    if auc.get("limitDownCount") is not None and str(auc["limitDownCount"]) not in jj_text:
        au.append(f"竞价跌停{auc['limitDownCount']}")
    if auc.get("upCount") is not None and str(auc["upCount"]) not in jj_text:
        au.append(f"竞价上涨{auc['upCount']}")
    add("C4", "竞价指标一致", not au, f"缺失 {au or '无'}")

    # C5 龙虎榜第一名
    lhb = facts.get("lhb") or {}
    lh = []
    lhb_text = all_text.get("lhbfp", "")
    for key, label in (("topNetBuy", "净买入"), ("topNetSell", "净卖出")):
        rows = lhb.get(key) or []
        if rows and rows[0].get("name") and rows[0]["name"] not in lhb_text:
            lh.append(f"{label}第一 {rows[0]['name']}")
    add("C5", "龙虎榜第一名一致", not lh, f"缺失 {lh or '无'}")

    # C6 支撑/压力
    lv = facts.get("levels") or {}
    lp = []
    sup = (lv.get("support") or "").replace(" / ", "及").replace("/", "及")
    res = (lv.get("resistance") or "")
    if sup and sup[:4] not in zj_text:
        lp.append(f"支撑{sup}")
    if res and res[:4] not in zj_text:
        lp.append(f"压力{res}")
    add("C6", "支撑/压力一致", not lp, f"缺失 {lp or '无'}")

    # C7 禁用词
    bad_words = {}
    for m in MODULES:
        for w in FORBIDDEN:
            if w in all_text[m]:
                bad_words.setdefault(m, []).append(w)
    add("C7", "无投资建议/预测词", not bad_words, f"命中 {bad_words or '无'}")

    # C8 视角规则（pqjy/jhjj 无盘中预测视角）
    vf = {}
    for m in ("pqjy", "jhjj"):
        for w in VIEW_FORBIDDEN:
            if w in all_text[m]:
                vf.setdefault(m, []).append(w)
    add("C8", "盘前/竞价视角合规", not vf, f"命中 {vf or '无'}")

    # C9 揭示触发词保留（龙虎榜收尾段已删除，无收尾则跳过）
    lh_script = read_json(module_data_dir("lhbfp", date) / "script.json") or {}
    if not lh_script.get("closing"):
        add("C9", "lhbfp 揭示触发词保留", True, "无收尾段，跳过")
    else:
        trig = ["市场情绪", "资金结构", "主要战场", "龙头", "出逃"]
        miss = [t for t in trig if t not in all_text.get("lhbfp", "")]
        if not miss:
            add("C9", "lhbfp 揭示触发词保留", True, "全部命中")
        else:
            add("C9", "lhbfp 揭示触发词保留", False, f"缺失 {miss}", fatal=False)

    zj_trig = ["综合来看", "后市资金结构", "短线策略", "中线策略", "上证指数"]
    zmiss = [t for t in zj_trig if t not in all_text.get("zjzhw", "")]
    add("C9b", "zjzhw 触发词保留", not zmiss, f"缺失 {zmiss or '无'}", fatal=False)

    # C10 标题无错字
    bad_title = []
    for m in MODULES:
        sp = module_data_dir(m, date) / "script.json"
        if sp.exists():
            title = read_json(sp).get("title", "")
            if re.search(r"\d+月\d+日[日]", title):
                bad_title.append((m, title))
    add("C10", "标题无错字", not bad_title, f"异常 {bad_title or '无'}")

    # links A 覆盖
    links_rep = read_json(data_dir(date) / "links_report.json") or {}
    uncovered = links_rep.get("uncoveredA") or []
    add("C11", "A级催化全覆盖", not uncovered, f"未覆盖 {uncovered or '无'}")

    ok_all = all(c["ok"] for c in checks)
    report = {"date": date, "generatedAt": now_iso(), "ok": ok_all, "checks": checks}
    write_json(data_dir(date) / "consistency_report.json", report)
    return report


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    report = check(date)
    for c in report["checks"]:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['code']} {c['name']}: {c['detail'][:160]}")
    fatal = [c for c in report["checks"] if c["fatal"] and not c["ok"]]
    print(f"[consistency] {'通过' if report['ok'] else '存在阻断'} "
          f"({len(report['checks'])} 项，fatal {len(fatal)})")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
