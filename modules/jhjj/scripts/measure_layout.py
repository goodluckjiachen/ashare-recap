# -*- coding: utf-8 -*-
"""在真实浏览器（系统 Chrome + Playwright）里测量集合竞价复刻界面的布局。

双视图（jjlive 竞价封单 三列 + jingjia 文档系统→竞价分析）常驻挂载，
探针把两个完整软件框同屏渲染（各自 1600×700），避免 display:none 导致几何为 0。

产出：
  public/data/<date>/doc.html        竞价分析 HTML（含 data-line 锚点）
  public/data/<date>/probe.html      独立可打开的界面探针（两个软件框，引用同款 CSS）
  data/<date>/layout_report.json     几何测量报告（jingjia 锚点 + jjlive 各表格行 top）
"""
from __future__ import annotations

import argparse
import html as html_lib
import os
import re
import sys
from pathlib import Path

from common import (
    DATA_DIR,
    StockLinker,
    build_panqian_html,
    data_dir,
    normalize_date,
    public_dir,
    read_json,
    setup_stdio,
    write_json,
)

CHROME = os.environ.get("CHROME_BIN") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"

# 与 JjliveView.tsx 的 STATS_PAIRS / PANEL_HEADERS / DABAN_HEADERS 严格一致
STATS_PAIRS: list[tuple[str, str | None]] = [
    ("竞价涨停家数", "上证开盘(%)"),
    ("竞价跌停家数", "深证开盘(%)"),
    ("竞价上涨", "创业板开盘(%)"),
    ("竞价涨停总封单(亿)", "科创50开盘(%)"),
    ("隔夜最大封单(亿)", "北证50开盘(%)"),
    ("竞价最大封单(亿)", "全A指数开盘(%)"),
    ("竞价涨幅最大板块", None),
]
PANEL_HEADERS = [
    "", "股票代码", "股票名称", "概念", "连板", "撮合价", "预计/竞价成交额",
    "换手率", "竞昨比", "涨幅", "9:15", "9:20", "9:25",
]
DABAN_HEADERS = ["序号", "股票代码", "股票名称", "涨幅", "概念", "属性"]
SORT_BUTTONS = ["封单", "成交额", "换手", "竞昨比", "涨幅"]


def _esc(s) -> str:
    return html_lib.escape(str(s), quote=False)


def _fmt_stats_value(raw: str) -> str:
    """镜像 JjliveView.renderStatsValue 的着色（仅生成 span，几何与文本一致）。"""
    text = str(raw or "").replace("（昨日", "(")
    re_paren = re.compile(r"[（(][^（）()]*[）)]")
    out: list[str] = []
    last = 0
    matched = False
    for m in re_paren.finditer(text):
        matched = True
        if m.start() > last:
            out.append(_esc(text[last:m.start()]))
        num_txt = m.group(0)[1:-1]
        try:
            num = float(num_txt)
            cls = "pos" if num >= 0 else "neg"
            out.append(f'<span class="stats-diff {cls}">{_esc(m.group(0))}</span>')
        except ValueError:
            out.append(_esc(m.group(0)))
        last = m.end()
    if matched:
        if last < len(text):
            out.append(_esc(text[last:]))
    else:
        out.append(_esc(text))
    return f'<span class="stats-value">{"".join(out)}</span>'


def build_daban_stats_html(stats: dict) -> str:
    if not stats:
        return '<div class="stats-empty">统计数据暂无</div>'
    # 左右两栏表格（与 React DabanStats / 参考项目一致）：无右栏项跨两列整行显示。
    def render_cell(key: str, cls: str, colspan: int | None = None) -> str:
        cs = f' colspan="{colspan}"' if colspan else ""
        return (
            f'<td class="stats-td {cls}"{cs} data-stats-key="{_esc(key)}">'
            f'<span class="stats-label">{_esc(key)}</span>'
            f'{_fmt_stats_value(stats.get(key, ""))}'
            "</td>"
        )
    rows: list[str] = []
    for left_key, right_key in STATS_PAIRS:
        has_left = stats.get(left_key) is not None
        has_right = right_key is not None and stats.get(right_key) is not None
        if not has_left and not has_right:
            continue
        if right_key is None:
            rows.append(f"<tr>{render_cell(left_key, 'stats-td-left stats-td-full', 2)}</tr>")
            continue
        left_td = render_cell(left_key, "stats-td-left") if has_left else '<td class="stats-td stats-td-left"></td>'
        right_td = render_cell(right_key, "stats-td-right") if has_right else '<td class="stats-td stats-td-right"></td>'
        rows.append(f"<tr>{left_td}{right_td}</tr>")
    return (
        '<table class="stats-table" cellspacing="0" cellpadding="3">'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def build_panel_html(panel: dict) -> str:
    rows_html: list[str] = []
    if panel.get("rows"):
        for i, r in enumerate(panel["rows"], start=1):
            rows_html.append(
                f'<div class="stock-item auction-item" data-code="{_esc(r.get("code",""))}">'
                f'<div class="stock-number">{i}</div>'
                f'<div class="stock-code">{_esc(r.get("code","-"))}</div>'
                f'<div class="stock-name">{_esc(r.get("name","-"))}</div>'
                f'<div class="stock-concept">{_esc(r.get("concept","-"))}</div>'
                f'<div class="stock-time lianban-cell">{_esc(r.get("lianban","-"))}</div>'
                f'<div class="stock-time">{_esc(r.get("price","-"))}</div>'
                f'<div class="stock-time">{_esc(r.get("amount","-"))}</div>'
                f'<div class="stock-time">{_esc(r.get("turnover","-"))}</div>'
                f'<div class="stock-time">{_esc(r.get("ratio","-"))}</div>'
                f'<div class="stock-time">{_esc(r.get("change","-"))}</div>'
                f'<div class="stock-time slot-cell">{_esc(r.get("s0915","-"))}</div>'
                f'<div class="stock-time slot-cell">{_esc(r.get("s0920","-"))}</div>'
                f'<div class="stock-time slot-cell">{_esc(r.get("s0925","-"))}</div>'
                "</div>"
            )
    else:
        rows_html.append(f'<div class="empty">{_esc(panel.get("note") or "数据正在生成")}</div>')
    header_cells = "".join(
        f'<div class="header-cell{" number-header" if i == 0 else ""}">{_esc(h)}</div>'
        for i, h in enumerate(PANEL_HEADERS)
    )
    return (
        f'<div class="day-container auction-panel" id="day1">'
        '<div class="day-header auction-header-bar">'
        '<div class="auction-title-row">'
        f'<h2 class="auction-title">竞价-{_esc(panel.get("date",""))}'
        f'<span class="phase-badge phase-closed">{_esc(panel.get("phase",""))}</span></h2>'
        '<div class="auction-sort" role="group" aria-label="排序方式">'
        '<label class="st-toggle" title="勾选后榜单包含 ST/*ST 股票，默认不含">'
        '<input type="checkbox"><span>含ST</span></label>'
        + "".join(
            f'<button type="button" class="sort-btn{" active" if b == "封单" else ""}">{_esc(b)}</button>'
            for b in SORT_BUTTONS
        )
        + "</div>"
        '<div class="date-selector"><div class="date-input">'
        f'<span>{_esc(panel.get("date",""))}</span></div>'
        '<div class="el-button-group"><button class="el-button" type="button">↑</button>'
        '<button class="el-button" type="button">↓</button></div></div>'
        "</div></div>"
        '<div class="day-info auction-info"><div class="info-row">'
        f'<span class="info-label">总封单:</span><span class="info-value red-number">{_esc(panel.get("sealTotal","--"))}</span>'
        '<span class="info-separator">|</span>'
        f'<span class="info-label">总成交额:</span><span class="info-value red-number">{_esc(panel.get("amountTotal","--"))}</span>'
        '<span class="info-separator">|</span>'
        f'<span class="info-label">涨停数量:</span><span class="info-value red-number">{_esc(panel.get("limitUpCount","--"))}</span>'
        '<span class="info-separator">|</span>'
        f'<span class="info-value auction-note">{_esc(panel.get("note",""))}</span>'
        "</div></div>"
        f'<div class="stock-header auction-header">{header_cells}</div>'
        f'<div class="stock-list auction-stock-list">{"".join(rows_html)}</div>'
        "</div>"
    )


def build_day2_html(day2: dict) -> str:
    rows_html: list[str] = []
    if day2.get("stocks"):
        for i, s in enumerate(day2["stocks"], start=1):
            rows_html.append(
                f'<div class="stock-item" data-code="{_esc(s.get("code",""))}">'
                f'<div class="stock-number">{i}</div>'
                f'<div class="stock-code">{_esc(s.get("code","-"))}</div>'
                f'<div class="stock-name">{_esc(s.get("name","-"))}</div>'
                f'<div class="stock-lianban">{_esc(s.get("lianban","-"))}</div>'
                f'<div class="stock-seal-funds red-number">{_esc(s.get("seal_funds","-"))}</div>'
                f'<div class="stock-reason">{_esc(s.get("limit_up_reason","-"))}</div>'
                "</div>"
            )
    else:
        rows_html.append('<div class="empty">数据正在生成</div>')
    header = (
        '<div class="stock-header">'
        '<div class="header-cell number-header">序号</div>'
        '<div class="header-cell code-header">股票代码</div>'
        '<div class="header-cell name-header">股票名称</div>'
        '<div class="header-cell lianban-header">连板数</div>'
        '<div class="header-cell seal-funds-header">封板资金</div>'
        '<div class="header-cell reason-header">涨停原因</div>'
        "</div>"
    )
    return (
        '<div class="day-container" id="day2">'
        f'<div class="day-header"><h2>{_esc(day2.get("title",""))}</h2></div>'
        '<div class="day-info"><div class="info-row">'
        f'<span class="info-label">竞价涨停数量:</span><span class="info-value red-number">{_esc(day2.get("yi_zi_count","--"))}</span>'
        '<span class="info-separator">|</span>'
        f'<span class="info-label">总封单金额:</span><span class="info-value red-number">{_esc(day2.get("fengdan_amount","--"))}</span>'
        "</div></div>"
        + header
        + f'<div class="stock-list" id="day2-stocks">{"".join(rows_html)}</div>'
        + "</div>"
    )


def build_daban_sublist(subtitle: str, list_id: str, stocks: list[dict]) -> str:
    rows: list[str] = []
    if stocks:
        for i, s in enumerate(stocks, start=1):
            attr = s.get("attribute") or ""
            rows.append(
                f'<div class="stock-item" data-code="{_esc(s.get("code",""))}">'
                f'<div class="stock-number">{i}</div>'
                f'<div class="stock-code">{_esc(s.get("code","-"))}</div>'
                f'<div class="stock-name">{_esc(s.get("name","-"))}</div>'
                f'<div class="stock-time red-number">{_esc(s.get("change_percent","-"))}</div>'
                f'<div class="stock-reason">{_esc(s.get("concept","-"))}</div>'
                f'<div class="stock-attribute{" is-empty" if not attr else ""}">{_esc(attr or "-")}</div>'
                "</div>"
            )
    else:
        rows.append('<div class="empty">数据正在生成</div>')
    headers = "".join(
        f'<div class="header-cell'
        f'{" number-header" if i == 0 else ""}'
        f'{" code-header" if i == 1 else ""}'
        f'{" name-header" if i == 2 else ""}'
        f'{" reason-header" if i == 4 else ""}'
        f'{" attr-header" if i == 5 else ""}'
        f'">{_esc(h)}</div>'
        for i, h in enumerate(DABAN_HEADERS)
    )
    return (
        '<div class="analyz-section">'
        f'<div class="analyz-subtitle">{_esc(subtitle)}</div>'
        f'<div class="stock-header">{headers}</div>'
        f'<div class="stock-list" id="{list_id}">{"".join(rows)}</div>'
        "</div>"
    )


def _daban_title(title: str) -> str:
    return re.sub(r"(\d{4})(\d{2})(\d{2})", r"\1-\2-\3", str(title or "竞价解析"))


def build_daban_html(daban: dict) -> str:
    return (
        '<div class="day-container" id="daban">'
        f'<div class="day-header"><h2>{_esc(_daban_title(daban.get("title","")))}</h2></div>'
        f'<div class="daban-stats" id="daban-stats">{build_daban_stats_html(daban.get("stats") or {})}</div>'
        + build_daban_sublist("竞价涨停", "daban-up-stocks", daban.get("limitUpStocks") or [])
        + build_daban_sublist("竞价跌停", "daban-down-stocks", daban.get("limitDownStocks") or [])
        + "</div>"
    )


def build_jjlive_html(jjlive: dict) -> str:
    panel = jjlive.get("panel") or {}
    panel_empty = (not panel.get("available")) or (not panel.get("rows"))
    return (
        '<div class="jjlive-view' + (' is-panel-empty' if panel_empty else '') + '">'
        '<button class="export-btn-jjlive">一键导出</button>'
        '<div class="two-days-container">'
        + build_panel_html(panel)
        + build_day2_html(jjlive["day2"])
        + build_daban_html(jjlive["daban"])
        + "</div></div>"
    )


def build_jingjia_html(doc_html: str, date_text: str) -> str:
    return (
        '<div class="doc-viewer-container" data-v-doc>'
        '<div class="doc-viewer-header" data-v-doc>'
        '<div class="header-right" data-v-doc>'
        '<div class="sub-tabs" data-v-doc>'
        '<button class="sub-tab-btn" data-v-doc>&#128203; 盘前纪要</button>'
        '<button class="sub-tab-btn active" data-v-doc>&#128202; 竞价分析</button>'
        '<button class="sub-tab-btn" data-v-doc>&#128196; 复盘文件</button>'
        '<button class="sub-tab-btn" data-v-doc>&#128194; 打开本地文件</button>'
        "</div>"
        '<div class="search-box" data-v-doc>'
        '<input type="text" class="search-input-header" placeholder="输入内容按回车搜索">'
        "</div>"
        '<div class="date-picker-box" data-v-doc>'
        '<button class="date-nav-btn" data-v-doc>&#9650;</button>'
        '<div class="date-input rv-date-custom" data-v-doc>'
        f'<span>{date_text}</span>'
        '<svg class="rv-date-cal" viewBox="0 0 24 24"><rect x="2.6" y="4.6" width="18.8" height="15.8" rx="2.4" fill="none" stroke="#fff" stroke-width="1.6"></rect><line x1="2.6" y1="9.6" x2="21.4" y2="9.6" stroke="#fff" stroke-width="1.6"></line><line x1="7.6" y1="1.8" x2="7.6" y2="5.4" stroke="#fff" stroke-width="1.6"></line><line x1="16.4" y1="1.8" x2="16.4" y2="5.4" stroke="#fff" stroke-width="1.6"></line></svg>'
        "</div>"
        '<button class="date-nav-btn" data-v-doc>&#9660;</button>'
        '<button class="download-btn" data-v-doc>&#128230; 载入竞价分析</button>'
        "</div>"
        '<button class="save-btn" data-v-doc>&#128190; 保存竞价分析</button>'
        "</div></div>"
        f'<div class="doc-viewer-main jingjia-main" data-v-doc>'
        '<div class="doc-container" data-v-doc>'
        f'<div class="doc-content" data-v-doc>{doc_html}</div>'
        "</div></div>"
        '<div class="doc-viewer-footer" data-v-doc>'
        '<div class="tips" data-v-doc>'
        '<span class="tip" data-v-doc>&#128161; 点击股票名称：查看分时图/K线图</span>'
        '<span class="tip" data-v-doc>&#9000;&#65039; Ctrl+点击：联动同花顺</span>'
        '<span class="tip" data-v-doc>&#128256; 双击股票名称右下角的小三角形：联动数据文件</span>'
        "</div></div></div>"
    )


# 主标签（与 SoftwareShell.tsx 的 TABS 一致；active 由 view 决定）
TABS_ITEMS = [
    ("竞价封单", "M512 896a320 320 0 1 0 0-640 320 320 0 0 0 0 640m0 64a384 384 0 1 1 0-768 384 384 0 0 1 0 768m-64-320a32 32 0 0 1 32 32l-.512 224a32 32 0 1 1-64 0l.512-224a32 32 0 0 1 32-32M448 576a64 64 0 1 0 128 0 64 64 0 1 0-128 0m96-448v128h-64V128h-96a32 32 0 0 1 0-64h256a32 32 0 1 1 0 64z"),
    ("盯盘时间轴", "M128 896V128h768v768zm291.712-327.296 128 102.4 180.16-201.792-47.744-42.624-139.84 156.608-128-102.4-180.16 201.792 47.744 42.624zM816 352a48 48 0 1 0-96 0 48 48 0 0 0 96 0"),
    ("异动股票", "M512 64a448 448 0 1 1 0 896 448 448 0 0 1 0-896m0 832a384 384 0 0 0 0-768 384 384 0 0 0 0 768m48-176a48 48 0 1 1-96 0 48 48 0 0 1 96 0m-48-464a32 32 0 0 1 32 32v288a32 32 0 0 1-64 0V288a32 32 0 0 1 32-32"),
    ("涨停晋级", "M480 896V702.08A256.26 256.26 0 0 1 264.064 512h-32.64a96 96 0 0 1-91.968-68.416L93.632 290.88a76.8 76.8 0 0 1 73.6-98.88H256V96a32 32 0 0 1 32-32h448a32 32 0 0 1 32 32v96h88.768a76.8 76.8 0 0 1 73.6 98.88L884.48 443.52A96 96 0 0 1 792.576 512h-32.64A256.26 256.26 0 0 1 544 702.08V896h128a32 32 0 1 1 0 64H352a32 32 0 1 1 0-64zm224-448V128H320v320a192 192 0 1 0 384 0m64 0h24.576a32 32 0 0 0 30.656-22.784l45.824-152.768A12.8 12.8 0 0 0 856.768 256H768zm-512 0V256h-88.768a12.8 12.8 0 0 0-12.288 16.448l45.824 152.768A32 32 0 0 0 231.424 448z"),
    ("文档系统", "M832 384H576V128H192v768h640zm-26.496-64L640 154.496V320zM160 64h480l256 256v608a32 32 0 0 1-32 32H160a32 32 0 0 1-32-32V96a32 32 0 0 1 32-32m160 448h384v64H320zm0-192h160v64H320zm0 384h384v64H320z"),
    ("常用分享", "m679.872 348.8-301.76 188.608a127.8 127.8 0 0 1 5.12 52.16l279.936 104.96a128 128 0 1 1-22.464 59.904l-279.872-104.96a128 128 0 1 1-16.64-166.272l301.696-188.608a128 128 0 1 1 33.92 54.272z"),
]
SETTING_PATH = "M600.704 64a32 32 0 0 1 30.464 22.208l35.2 109.376c14.784 7.232 28.928 15.36 42.432 24.512l112.384-24.192a32 32 0 0 1 34.432 15.36L944.32 364.8a32 32 0 0 1-4.032 37.504l-77.12 85.12a357 357 0 0 1 0 49.024l77.12 85.248a32 32 0 0 1 4.032 37.504l-88.704 153.6a32 32 0 0 1-34.432 15.296L708.8 803.904c-13.44 9.088-27.648 17.28-42.368 24.512l-35.264 109.376A32 32 0 0 1 600.704 960H423.296a32 32 0 0 1-30.464-22.208L357.696 828.48a352 352 0 0 1-42.56-24.64l-112.32 24.256a32 32 0 0 1-34.432-15.36L79.68 659.2a32 32 0 0 1 4.032-37.504l77.12-85.248a357 357 0 0 1 0-48.896l-77.12-85.248A32 32 0 0 1 79.68 364.8l88.704-153.6a32 32 0 0 1 34.432-15.296l112.32 24.256c13.568-9.152 27.776-17.408 42.56-24.64l35.2-109.312A32 32 0 0 1 423.232 64H600.64zm-23.424 64H446.72l-36.352 113.088-24.512 11.968a294 294 0 0 0-34.816 20.096l-22.656 15.36-116.224-25.088-65.28 113.152 79.68 88.192-1.92 27.136a293 293 0 0 0 0 40.192l1.92 27.136-79.808 88.192 65.344 113.152 116.224-25.024 22.656 15.296a294 294 0 0 0 34.816 20.096l24.512 11.968L446.72 896h130.688l36.48-113.152 24.448-11.904a288 288 0 0 0 34.752-20.096l22.592-15.296 116.288 25.024 65.28-113.152-79.744-88.192 1.92-27.136a293 293 0 0 0 0-40.256l-1.92-27.136 79.808-88.128-65.344-113.152-116.288 24.96-22.592-15.232a288 288 0 0 0-34.752-20.096l-24.448-11.904L577.344 128zM512 320a192 192 0 1 1 0 384 192 192 0 0 1 0-384m0 64a128 128 0 1 0 0 256 128 128 0 0 0 0-256"


def build_tabs_html(active_idx: int) -> str:
    return "".join(
        '<div class="el-tabs__item is-top'
        f'{" is-active" if i == active_idx else ""}"'
        f' id="tab-{i}" role="tab" aria-selected="{"true" if i == active_idx else "false"}" tabindex="-1">'
        '<span class="tab-label" data-v-app>'
        f'<i class="el-icon" style="font-size:14px"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        f'<path fill="currentColor" d="{path}"></path></svg></i>{label}</span></div>'
        for i, (label, path) in enumerate(TABS_ITEMS)
    )


def build_software_frame(frame_id: str, view: str, doc_html: str, jjlive: dict, date_text: str) -> str:
    active_idx = 0 if view == "jjlive" else 4
    jjlive_pane = build_jjlive_html(jjlive)
    jingjia_pane = build_jingjia_html(doc_html, date_text)
    return (
        f'<div class="jhjj-software" data-v-app id="{frame_id}">'
        '<div class="app-container" data-v-app>'
        '<div class="layout el-container" data-v-app>'
        '<main class="main-content el-main" data-v-app>'
        '<div class="main-tabs el-tabs el-tabs--top el-tabs--border-card" data-v-app>'
        '<div class="el-tabs__header is-top"><div class="el-tabs__nav-wrap is-top">'
        '<div class="el-tabs__nav-scroll"><div class="el-tabs__nav is-top" role="tablist">'
        f'{build_tabs_html(active_idx)}'
        "</div></div></div></div>"
        '<div class="el-tabs__content">'
        f'<div id="pane-jjlive" class="el-tab-pane" role="tabpanel" aria-hidden="{"false" if view == "jjlive" else "true"}" '
        f'style="display:{"block" if view == "jjlive" else "none"}">{jjlive_pane}</div>'
        f'<div id="pane-jingjia" class="el-tab-pane" role="tabpanel" aria-hidden="{"false" if view == "jingjia" else "true"}" '
        f'style="display:{"block" if view == "jingjia" else "none"}">{jingjia_pane}</div>'
        "</div></div></main></div></div></div>"
    )


PROBE_TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>probe</title>
<link rel="stylesheet" href="../../../../../src/modules/jhjj/styles/element-plus.css">
<link rel="stylesheet" href="../../../../../src/modules/jhjj/styles/software.css">
<link rel="stylesheet" href="../../../../../src/modules/jhjj/styles/jjlive.css">
<style>
  html,body{margin:0;padding:0;background:#2a1208}
  .jhjj-software{position:relative;width:1600px;height:700px;overflow:hidden;
    font-family:"Microsoft YaHei",Arial,sans-serif;background-color:#f5f5f5;color:#333;font-size:16px;line-height:normal}
  .jhjj-software{margin-bottom:12px}
</style>
</head>
<body>
__FRAME_JJLIVE__
__FRAME_JINGJIA__
</body>
</html>
"""


def build_doc_html(date: str) -> str:
    d = data_dir(date)
    text = (d / "jingjia.txt").read_text(encoding="utf-8")
    linker = StockLinker(DATA_DIR / "A_stock_list.csv")
    html, _ = build_panqian_html(text, linker)
    (public_dir(date) / "doc.html").write_text(html, encoding="utf-8")
    return html


def write_probe(date: str, doc_html: str, jjlive: dict, date_text: str) -> Path:
    frame_jjlive = build_software_frame("rv-jjlive", "jjlive", doc_html, jjlive, date_text)
    frame_jingjia = build_software_frame("rv-jingjia", "jingjia", doc_html, jjlive, date_text)
    html = PROBE_TPL.replace("__FRAME_JJLIVE__", frame_jjlive).replace("__FRAME_JINGJIA__", frame_jingjia)
    p = public_dir(date) / "probe.html"
    p.write_text(html, encoding="utf-8")
    return p


MEASURE_JS = r"""
() => {
  const measureTable = (root, containerSel, rowSel) => {
    const el = root.querySelector(containerSel);
    if (!el) return null;
    const elTop = el.getBoundingClientRect().top;
    const rowTops = {};
    for (const item of el.querySelectorAll(rowSel)) {
      const code = item.getAttribute('data-code');
      if (!code) continue;
      rowTops[code] = +(item.getBoundingClientRect().top - elTop + el.scrollTop).toFixed(2);
    }
    return {
      clientHeight: el.clientHeight,
      scrollHeight: el.scrollHeight,
      maxScroll: Math.max(0, el.scrollHeight - el.clientHeight),
      rowTops,
    };
  };
  const measureDoc = (root) => {
    const el = root.querySelector('.jingjia-main');
    if (!el) return null;
    const elTop = el.getBoundingClientRect().top;
    const anchorTops = {};
    for (const node of el.querySelectorAll('.doc-content [data-line]')) {
      const line = node.getAttribute('data-line');
      anchorTops[line] = +(node.getBoundingClientRect().top - elTop + el.scrollTop).toFixed(2);
    }
    return {
      clientHeight: el.clientHeight,
      scrollHeight: el.scrollHeight,
      maxScroll: Math.max(0, el.scrollHeight - el.clientHeight),
      anchorTops,
    };
  };
  const jjlive = document.getElementById('rv-jjlive');
  const jingjia = document.getElementById('rv-jingjia');
  return {
    jingjia: measureDoc(jingjia),
    jjlive: {
      tables: {
        panel: measureTable(jjlive, '#day1 .auction-stock-list', '.stock-item[data-code]'),
        day2: measureTable(jjlive, '#day2-stocks', '.stock-item[data-code]'),
        daban: measureTable(jjlive, '#daban', '.stock-item[data-code]'),
      },
    },
  };
}
"""


def measure(probe: Path) -> dict:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1600}, device_scale_factor=1)
        page.goto(probe.resolve().as_uri(), wait_until="load")
        page.wait_for_selector("#rv-jjlive #day1", state="attached")
        page.wait_for_selector("#rv-jingjia .jingjia-main [data-line]", state="attached")
        page.wait_for_timeout(250)
        data = page.evaluate(MEASURE_JS)
        browser.close()
    return data


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)

    doc_html = build_doc_html(date)
    jjlive = read_json(data_dir(date) / "jjlive.json")
    date_text = f"{date[0:4]}/{date[4:6]}/{date[6:8]}"
    probe = write_probe(date, doc_html, jjlive, date_text)
    print(f"[layout] 探针已生成 {probe}")

    if args.no_browser:
        return 0

    data = measure(probe)
    jingjia = data["jingjia"]
    tables = data["jjlive"]["tables"]

    def clean_tables() -> dict:
        out: dict = {}
        for key in ("panel", "day2", "daban"):
            t = tables.get(key)
            if not t:
                continue
            out[key] = {
                "clientHeight": t["clientHeight"],
                "scrollHeight": t["scrollHeight"],
                "maxScroll": round(float(t["maxScroll"]), 2),
                "rowTops": {str(k): round(float(v), 2) for k, v in t["rowTops"].items()},
            }
        return out

    report = {
        "date": date,
        "jingjia": {
            "clientHeight": jingjia["clientHeight"],
            "scrollHeight": jingjia["scrollHeight"],
            "maxScroll": round(float(jingjia["maxScroll"]), 2),
            "anchorTops": {str(k): round(float(v), 2) for k, v in jingjia["anchorTops"].items()},
        },
        "jjlive": {"tables": clean_tables()},
    }
    write_json(data_dir(date) / "layout_report.json", report)
    print(f"[layout] jingjia scrollHeight={jingjia['scrollHeight']} clientHeight={jingjia['clientHeight']} "
          f"maxScroll={report['jingjia']['maxScroll']} anchors={len(jingjia['anchorTops'])}")
    for key, t in report["jjlive"]["tables"].items():
        print(f"[layout] jjlive.{key}: scrollHeight={t['scrollHeight']} clientHeight={t['clientHeight']} "
              f"maxScroll={t['maxScroll']} rows={len(t['rowTops'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
