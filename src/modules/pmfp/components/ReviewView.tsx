import React from 'react';
import { Img, staticFile } from 'remotion';
import type { MoversReviewItem, ReviewData, ReviewRow } from '../types';

/* ============================================================
   异动股票（StockReviewTab.vue）1:1 静态复刻。
   - 顶部工具栏：4 个子标签（涨停板/炸板/跌停板/人气热榜）+ 复盘/导出 + 刷新 + 显示ST + 日期
   - 左侧表格（复刻 el-table 视觉）+ 右侧概念图例 aside（涨停/炸板/跌停）
   - 底部 120px 原因栏
   focus.legend 高亮概念行 + 表内高亮；focus.sort 连板降序（caret）。
   ============================================================ */

export type ReviewFocus =
  | { mode: 'stats' }
  | { mode: 'legend'; legend: string; plate?: string }
  | { mode: 'sort'; sort: string };

interface ReviewViewProps {
  data: ReviewData;
  focus: ReviewFocus;
  /** 个股复盘：按 6 条规则选出的个股（含分时/K线图路径与 reveal） */
  moversReview?: MoversReviewItem[];
  /** 段内进度 0-1（与 reveal 对齐） */
  progress?: number;
}

type Col = {
  key: string;
  label: string;
  width?: number;
  align?: 'left' | 'center' | 'right';
  sortable?: boolean;
  sortDir?: 'asc' | 'desc';
  redName?: boolean;
  headerTip?: string;
};

const TABS = ['涨停板', '炸板', '跌停板', '人气热榜'];

function ColsFor(page: string): Col[] {
  if (page === 'limitup') {
    return [
      { key: '_idx', label: '序号', width: 36, align: 'center' },
      { key: 'code', label: '股票代码', width: 78, sortable: true, redName: false },
      { key: 'name', label: '股票名称', width: 78, sortable: true, redName: true },
      { key: 'continuous', label: '连板', width: 58, align: 'center', sortable: true },
      { key: 'sealed', label: '封板时间', width: 78, sortable: true },
      { key: 'firstSeal', label: '首封', width: 60, sortable: true },
      { key: 'price', label: '现价', width: 58, align: 'right', sortable: true },
      { key: 'changePercent', label: '涨跌幅', width: 68, align: 'right', sortable: true },
      { key: 'turnoverRatio', label: '换手率', width: 68, align: 'right', sortable: true },
      { key: 'circMarketCap', label: '流通市值', width: 78, align: 'right', sortable: true },
      { key: 'sealRatio', label: '封成比', width: 68, align: 'right', sortable: true, headerTip: '封成比 = 封单额 ÷ 成交额 × 100%（封单越大、成交越小，封板越结实）' },
      { key: 'plateName', label: '概念', width: 90, sortable: true },
      { key: 'analysis', label: '异动原因', width: 200 },
    ];
  }
  if (page === 'broken') {
    return [
      { key: '_idx', label: '序号', width: 60, align: 'center' },
      { key: 'code', label: '股票代码', width: 100 },
      { key: 'name', label: '股票名称', width: 100, redName: true },
      { key: 'lastBroken', label: '最后炸板', width: 80, sortable: true },
      { key: 'firstSeal', label: '首封', width: 80, sortable: true },
      { key: 'currentPrice', label: '现价', width: 80, align: 'right' },
      { key: 'changePercent', label: '涨跌幅', width: 80, align: 'right' },
      { key: 'turnoverRatio', label: '换手率', width: 80, align: 'right' },
      { key: 'plateName', label: '概念', width: 120, sortable: true },
      { key: 'analysis', label: '异动原因', width: 200 },
    ];
  }
  if (page === 'down') {
    return [
      { key: '_idx', label: '序号', width: 60, align: 'center' },
      { key: 'code', label: '股票代码', width: 100 },
      { key: 'name', label: '股票名称', width: 100, redName: true },
      { key: 'firstLimitDown', label: '首跌停', width: 80, sortable: true },
      { key: 'lastLimitDown', label: '最后跌停', width: 80, sortable: true },
      { key: 'latestPrice', label: '现价', width: 80, align: 'right' },
      { key: 'changePercent', label: '涨跌幅', width: 80, align: 'right' },
      { key: 'turnoverRatio', label: '换手率', width: 80, align: 'right' },
      { key: 'circMarketCap', label: '流通市值', width: 100, align: 'right' },
      { key: 'plateName', label: '概念', width: 120, sortable: true },
    ];
  }
  return [
    { key: 'order', label: '排名', width: 60, align: 'center' },
    { key: 'code', label: '股票代码', width: 100 },
    { key: 'name', label: '股票名称', width: 100, redName: true },
    { key: 'risePercent', label: '涨跌幅', width: 80, align: 'right' },
    { key: 'conceptTag', label: '概念标签', width: 150 },
    { key: 'popularityTag', label: '人气标签', width: 120 },
  ];
}

function CellValue(row: ReviewRow, col: Col, idx: number): string {
  if (col.key === '_idx') return String(idx + 1);
  return row[col.key] ?? '--';
}

export const ReviewView: React.FC<ReviewViewProps> = ({ data, focus, moversReview, progress }) => {
  const page = 'limitup';
  // 个股复盘叠层：当前解说的个股（按 reveal 顺序；无图个股只解说，不显示叠层）
  const reviewItems = moversReview || [];
  const chartItems = reviewItems.filter((x) => !!x.chart);
  const prog = progress ?? 0;
  let activeIdx = -1;
  if (focus.mode === 'sort' && reviewItems.length > 0) {
    for (let i = 0; i < reviewItems.length; i++) {
      if (prog >= (reviewItems[i].reveal ?? 0)) activeIdx = i;
    }
  }
  const activeItem = activeIdx >= 0 ? reviewItems[activeIdx] : undefined;
  const activeChart = activeItem && activeItem.chart ? activeItem : undefined;
  const activeCode = activeItem?.code || '';
  let itemOpacity = 0;
  if (activeIdx >= 0) {
    const t0 = reviewItems[activeIdx].reveal ?? 0;
    const nextT = activeIdx + 1 < reviewItems.length ? (reviewItems[activeIdx + 1].reveal ?? null) : null;
    const fadeIn = Math.max(0, Math.min(1, (prog - t0) / 0.006));
    const fadeOut = nextT != null ? Math.max(0, Math.min(1, (nextT - prog) / 0.006)) : 1;
    itemOpacity = Math.min(fadeIn, fadeOut);
  }
  // 源程序默认按"封板时间"降序（sortField='sealed'）；点击"连板"表头才切到连板降序。
  const sortKey = focus.mode === 'sort' ? (focus.sort === 'board' ? 'continuous' : focus.sort) : 'sealed';
  const activeSortKey = sortKey;
  const cols: Col[] = ColsFor(page).map((c): Col => ({
    ...c,
    sortDir: c.sortable ? (c.key === activeSortKey ? ('desc' as const) : undefined) : undefined,
  }));
  let rows = data.limitUp;
  // 源程序默认按"封板时间"降序（sortField='sealed'）；点击"连板"表头才切到连板降序。
  // 数值列按去后缀数值比较，时间列按 HH:MM:SS 字符串降序，缺失('--'/空)恒排最后。
  const TIME_FIELDS = new Set(['sealed', 'firstSeal', 'lastBroken', 'lastLimitDown', 'firstLimitDown']);
  const sortDesc = (list: typeof data.limitUp, field: string) =>
    [...list].sort((a, b) => {
      const av = (a as Record<string, unknown>)[field];
      const bv = (b as Record<string, unknown>)[field];
      const am = av == null || av === '' || av === '--';
      const bm = bv == null || bv === '' || bv === '--';
      if (am || bm) {
        if (am && bm) return 0;
        return am ? 1 : -1;
      }
      if (TIME_FIELDS.has(field)) {
        return String(bv).localeCompare(String(av));
      }
      const af = parseFloat(String(av).replace(/[%亿万,\s]/g, '')) || 0;
      const bf = parseFloat(String(bv).replace(/[%亿万,\s]/g, '')) || 0;
      return bf - af;
    });
  const sortField =
    focus.mode === 'sort' && (focus.sort === 'board' || focus.sort === 'continuous')
      ? 'continuous'
      : 'sealed';
  rows = sortDesc(data.limitUp, sortField);
  const highlightPlate = focus.mode === 'legend'
    ? (focus.plate || data.plateStats[0]?.plateName || '')
    : '';
  // 源程序 handlePlateClick：单击概念图例行 → 高亮该行 + 底部原因栏显示【概念名】热点分析
  const hlStat = focus.mode === 'legend'
    ? data.plateStats.find((p) => p.plateName === highlightPlate)
    : undefined;
  const reasonText = hlStat ? `【${hlStat.plateName}】${hlStat.plateReason}` : data.reasonText;

  const isRedName = (code: string) => code.startsWith('30') || code.startsWith('68');

  return (
    <div className="review-view">
      {/* 顶部工具栏 */}
      <div className="rv-header">
        <div className="toolbar">
          <div className="rv-radio-group">
            {TABS.map((t, i) => {
              const counts = [rows.length, data.broken.length, data.down.length, data.hot.length];
              const cls = ['count-limitup', 'count-broken', 'count-down', 'count-hot'][i];
              return (
                <span
                  key={t}
                  className={'rv-radio-button' + (i === 0 ? ' active' : '')}
                >
                  {t} <span className={cls}>({counts[i]})</span>
                </span>
              );
            })}
          </div>

          <button className="review-btn">复盘</button>
          <button className="export-btn">一键导出</button>

          <div className="refresh-interval">
            <span>自动刷新：</span>
            <select className="rv-select" defaultValue="" style={{ width: 100 }}>
              <option value="">关闭</option>
              <option value="5">5秒</option>
              <option value="10">10秒</option>
              <option value="20">20秒</option>
              <option value="30">30秒</option>
              <option value="60">1分钟</option>
              <option value="120">2分钟</option>
              <option value="180">3分钟</option>
              <option value="300">5分钟</option>
            </select>
          </div>

          <label className="rv-checkbox">
            <input type="checkbox" readOnly />
            显示ST
          </label>

          <div className="date-picker">
            <span>日期：</span>
            <div className="rv-date-display" style={{ width: 117, height: 24 }}>
              {data.dateText || '2026-12-25'}
            </div>
            <div className="rv-radio-group">
              <button className="date-nav-btn" style={{ padding: '4px 8px', border: '1px solid #dcdfe6', borderRadius: '4px 0 0 4px', background: '#fff' }}>▲</button>
              <button className="date-nav-btn" style={{ padding: '4px 8px', border: '1px solid #dcdfe6', borderRadius: '0 4px 4px 0', background: '#fff', borderLeft: 0 }}>▼</button>
            </div>
          </div>
        </div>
      </div>

      {/* 主内容：表格 + 概念图例 */}
      <div className="main-container">
        <div className="main-content">
          <div className="table-wrapper">
            <table className="rv-table">
              <thead>
                <tr>
                  {cols.map((c, i) => (
                    <th
                      key={i}
                      className={
                        (c.align === 'center' ? 'align-center ' : '') +
                        (c.align === 'right' ? 'align-right ' : '') +
                        (c.sortable ? 'sortable' : '')
                      }
                      style={c.width ? { width: c.width, minWidth: c.width } : undefined}
                      title={c.headerTip}
                    >
                      {c.label}
                      {c.sortable ? (
                        <span className="rv-sort-caret">
                          <i className={'asc' + (c.sortDir === 'asc' ? ' on' : '')} />
                          <i className={'desc' + (c.sortDir === 'desc' ? ' on' : '')} />
                        </span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, ri) => {
                  const isHL = highlightPlate && row.plateName === highlightPlate;
                  const isActive = !!activeCode && row.code === activeCode;
                  return (
                    <tr
                      key={ri}
                      style={
                        isActive
                          ? { background: '#fde68a', boxShadow: 'inset 3px 0 0 #ea580c' }
                          : isHL
                            ? { background: '#fff9c4' }
                            : undefined
                      }
                    >
                      {cols.map((c, ci) => {
                        const v = CellValue(row, c, ri);
                        const nameCell = c.key === 'name';
                        const isRed = c.redName && isRedName(row.code || '');
                        return (
                          <td
                            key={ci}
                            className={
                              (c.align === 'center' ? 'align-center ' : '') +
                              (c.align === 'right' ? 'align-right ' : '')
                            }
                          >
                            {c.key === 'code' ? (
                              <span className="code-cell">{v}</span>
                            ) : nameCell && isRed ? (
                              <span className="red-name">{v}</span>
                            ) : (
                              v
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* 概念图例 aside */}
        <div className="legend-panel">
          <h3>概念图例</h3>
          <table className="rv-plate-table">
            <thead>
              <tr>
                <th>概念名称</th>
                <th className="align-center" style={{ width: 60 }}>数量</th>
                <th style={{ minWidth: 120 }}>热点分析</th>
              </tr>
            </thead>
            <tbody>
              {data.plateStats.map((p, i) => {
                const isHL = focus.mode === 'legend' && p.plateName === highlightPlate;
                return (
                  <tr key={i} className={isHL ? 'current' : ''}>
                    <td>
                      <span className={isHL ? 'highlighted' : ''}>{p.plateName}</span>
                    </td>
                    <td className="align-center">{p.count}</td>
                    <td style={{ color: '#606266' }}>{p.plateReason}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* 底部原因栏 */}
      <div className="rv-footer">
        <div className="reason-box">{reasonText}</div>
      </div>

      {/* 个股复盘叠层：背景异动股票界面之上显示当日分时图 + 近15日K线图 */}
      {activeChart ? (
        <div className="movers-chart-overlay">
          <div className="movers-chart-head">
            <span className="movers-chart-rule">规则{activeChart.rule} · {activeChart.ruleLabel}</span>
            <span className="movers-chart-name">{activeChart.name}</span>
            <span className="movers-chart-code">{activeChart.code}</span>
            {activeChart.note ? <span className="movers-chart-note">{activeChart.note}</span> : null}
          </div>
          <div className="movers-chart-body">
            {chartItems.map((it) => (
              <Img
                key={it.code}
                src={staticFile(it.chart || '')}
                className="movers-chart-img"
                style={{ opacity: it.code === activeChart.code ? itemOpacity : 0 }}
              />
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
};
