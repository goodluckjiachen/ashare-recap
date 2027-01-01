import React, { useLayoutEffect, useMemo, useRef } from 'react';
import type { JjliveData, JjliveStock, TableLayout } from '../types';

export interface JjliveLayoutReady {
  tables: Record<string, TableLayout>;
}

export interface JjliveViewProps {
  data: JjliveData;
  /** table -> 该表格滚动容器的当前 scrollTop */
  scrollTops: Record<string, number>;
  /** 当前字幕要高亮的 jjlive 目标：'stats:<竞价统计key>' 或 'stock:<股票代码>'（无则空数组） */
  highlightTargets: string[];
  onLayoutReady: (layout: JjliveLayoutReady) => void;
}

const SORT_BUTTONS = [
  { key: 'seal', label: '封单' },
  { key: 'amount', label: '成交额' },
  { key: 'turnover', label: '换手' },
  { key: 'ratio', label: '竞昨比' },
  { key: 'change', label: '涨幅' },
];

const PANEL_HEADERS = [
  '',
  '股票代码',
  '股票名称',
  '概念',
  '连板',
  '撮合价',
  '预计/竞价成交额',
  '换手率',
  '竞昨比',
  '涨幅',
  '9:15',
  '9:20',
  '9:25',
];

/** 竞价统计左右两栏对应（严格对应源软件 updateDabanStatsUI 的 leftRightPairs） */
const STATS_PAIRS: [string, string | null][] = [
  ['竞价涨停家数', '上证开盘(%)'],
  ['竞价跌停家数', '深证开盘(%)'],
  ['竞价上涨', '创业板开盘(%)'],
  ['竞价涨停总封单(亿)', '科创50开盘(%)'],
  ['隔夜最大封单(亿)', '北证50开盘(%)'],
  // 全A指数开盘：解说词会念“全A指数开盘”，与“竞价最大封单”同排右栏，保持两栏版式并支持逐项高亮
  ['竞价最大封单(亿)', '全A指数开盘(%)'],
  ['竞价涨幅最大板块', null],
];

/** 复刻源软件 renderValue：把最内层括号（含数值）按涨跌着色 */
function renderStatsValue(raw: string): React.JSX.Element {
  const text = String(raw ?? '').replace(/([（(])昨日/g, '$1');
  const re = /[（(][^（）()]*[）)]/g;
  const nodes: React.ReactNode[] = [];
  let last = 0;
  let matched = false;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    matched = true;
    if (m.index > last) nodes.push(text.slice(last, m.index));
    const num = parseFloat(m[0].slice(1, -1));
    if (!Number.isNaN(num)) {
      nodes.push(
        <span key={nodes.length} className={'stats-diff ' + (num >= 0 ? 'pos' : 'neg')}>
          {m[0]}
        </span>
      );
    } else {
      nodes.push(m[0]);
    }
    last = m.index + m[0].length;
  }
  if (matched) {
    if (last < text.length) nodes.push(text.slice(last));
  } else {
    nodes.push(text);
  }
  return <span className="stats-value">{nodes}</span>;
}

function DabanStats({ stats }: { stats: Record<string, string> }): React.JSX.Element {
  const has = Object.keys(stats).length > 0;
  if (!has) {
    return <div className="stats-empty">统计数据暂无</div>;
  }
  // 左右两栏表格（与参考项目 updateDabanStatsUI 版式一致）：
  // 无右栏项（如“竞价涨幅最大板块”）跨两列整行显示。
  const renderCell = (key: string, cls: string, colSpan?: number): React.JSX.Element => (
    <td className={`stats-td ${cls}`} colSpan={colSpan} data-stats-key={key}>
      <span className="stats-label">{key}</span>
      {renderStatsValue(stats[key] ?? '')}
    </td>
  );
  const rows: React.JSX.Element[] = [];
  STATS_PAIRS.forEach(([leftKey, rightKey]) => {
    const hasLeft = stats[leftKey] !== undefined;
    const hasRight = rightKey !== null && stats[rightKey] !== undefined;
    if (!hasLeft && !hasRight) return;
    if (rightKey === null) {
      rows.push(
        <tr key={leftKey}>{renderCell(leftKey, 'stats-td-left stats-td-full', 2)}</tr>
      );
      return;
    }
    rows.push(
      <tr key={`${leftKey}|${rightKey}`}>
        {hasLeft ? renderCell(leftKey, 'stats-td-left') : <td className="stats-td stats-td-left" />}
        {hasRight ? renderCell(rightKey, 'stats-td-right') : <td className="stats-td stats-td-right" />}
      </tr>
    );
  });
  return (
    <table className="stats-table" cellSpacing="0" cellPadding="3">
      <tbody>{rows}</tbody>
    </table>
  );
}

/** 标题日期格式：竞价解析 - YYYY-MM-DD（与参考项目一致） */
function formatDabanTitle(title: string): string {
  return String(title || '竞价解析').replace(/(\d{4})(\d{2})(\d{2})/, '$1-$2-$3');
}

function AuctionPanel({ data }: { data: JjliveData['panel'] }): React.JSX.Element {
  const listRef = useRef<HTMLDivElement | null>(null);
  return (
    <div className="day-container auction-panel" id="day1">
      <div className="day-header auction-header-bar">
        <div className="auction-title-row">
          <h2 className="auction-title">
            竞价-{data.date}
            {data.phase ? <span className="phase-badge phase-closed">{data.phase}</span> : null}
          </h2>
          <div className="auction-sort" role="group" aria-label="排序方式">
            <label className="st-toggle" title="勾选后榜单包含 ST/*ST 股票，默认不含">
              <input type="checkbox" readOnly />
              <span>含ST</span>
            </label>
            {SORT_BUTTONS.map((b) => (
              <button key={b.key} type="button" className={'sort-btn' + (b.key === 'seal' ? ' active' : '')}>
                {b.label}
              </button>
            ))}
          </div>
          <div className="date-selector">
            <div className="date-input">
              <span>{data.date}</span>
            </div>
            <div className="el-button-group">
              <button className="el-button" type="button">↑</button>
              <button className="el-button" type="button">↓</button>
            </div>
          </div>
        </div>
      </div>
      <div className="day-info auction-info">
        <div className="info-row">
          <span className="info-label">总封单:</span>
          <span className="info-value red-number">{data.sealTotal}</span>
          <span className="info-separator">|</span>
          <span className="info-label">总成交额:</span>
          <span className="info-value red-number">{data.amountTotal}</span>
          <span className="info-separator">|</span>
          <span className="info-label">涨停数量:</span>
          <span className="info-value red-number">{data.limitUpCount}</span>
          <span className="info-separator">|</span>
          <span className="info-value auction-note">{data.note}</span>
        </div>
      </div>
      <div className="stock-header auction-header">
        {PANEL_HEADERS.map((h, i) => (
          <div key={i} className={'header-cell' + (i === 0 ? ' number-header' : '')}>
            {h}
          </div>
        ))}
      </div>
      <div ref={listRef} className="stock-list auction-stock-list">
        {data.rows.length > 0 ? (
          data.rows.map((r, i) => (
            <div key={r.code + i} className="stock-item auction-item" data-code={r.code}>
              <div className="stock-number">{i + 1}</div>
              <div className="stock-code">{r.code}</div>
              <div className="stock-name">{r.name}</div>
              <div className="stock-concept">{r.concept ?? '-'}</div>
              <div className="stock-time lianban-cell">{r.lianban ?? '-'}</div>
              <div className="stock-time">{r.price ?? '-'}</div>
              <div className="stock-time">{r.amount ?? '-'}</div>
              <div className="stock-time">{r.turnover ?? '-'}</div>
              <div className="stock-time">{r.ratio ?? '-'}</div>
              <div className="stock-time">{r.change ?? '-'}</div>
              <div className="stock-time slot-cell">{r.s0915 ?? '-'}</div>
              <div className="stock-time slot-cell">{r.s0920 ?? '-'}</div>
              <div className="stock-time slot-cell">{r.s0925 ?? '-'}</div>
            </div>
          ))
        ) : (
          <div className="empty">{data.note || '数据正在生成'}</div>
        )}
      </div>
    </div>
  );
}

function DaySealPanel({ data }: { data: JjliveData['day2'] }): React.JSX.Element {
  return (
    <div className="day-container" id="day2">
      <div className="day-header">
        <h2>{data.title}</h2>
      </div>
      <div className="day-info">
        <div className="info-row">
          <span className="info-label">竞价涨停数量:</span>
          <span className="info-value red-number">{data.yi_zi_count}</span>
          <span className="info-separator">|</span>
          <span className="info-label">总封单金额:</span>
          <span className="info-value red-number">{data.fengdan_amount}</span>
        </div>
      </div>
      <div className="stock-header">
        <div className="header-cell number-header">序号</div>
        <div className="header-cell code-header">股票代码</div>
        <div className="header-cell name-header">股票名称</div>
        <div className="header-cell lianban-header">连板数</div>
        <div className="header-cell seal-funds-header">封板资金</div>
        <div className="header-cell reason-header">涨停原因</div>
      </div>
      <div className="stock-list" id="day2-stocks">
        {data.stocks.length > 0 ? (
          data.stocks.map((s, i) => (
            <div key={s.code} className="stock-item" data-code={s.code}>
              <div className="stock-number">{i + 1}</div>
              <div className="stock-code">{s.code}</div>
              <div className="stock-name">{s.name}</div>
              <div className="stock-lianban">{s.lianban ?? '-'}</div>
              <div className="stock-seal-funds red-number">{s.seal_funds ?? '-'}</div>
              <div className="stock-reason" title={String(s.limit_up_reason ?? '-')}>
                {s.limit_up_reason ?? '-'}
              </div>
            </div>
          ))
        ) : (
          <div className="empty">数据正在生成</div>
        )}
      </div>
    </div>
  );
}

const DABAN_HEADERS = ['序号', '股票代码', '股票名称', '涨幅', '概念', '属性'];

function DabanSubList({
  subtitle,
  listId,
  stocks,
}: {
  subtitle: string;
  listId: string;
  stocks: JjliveStock[];
}): React.JSX.Element {
  return (
    <div className="analyz-section">
      <div className="analyz-subtitle">{subtitle}</div>
      <div className="stock-header">
        {DABAN_HEADERS.map((h, i) => (
          <div
            key={i}
            className={
              'header-cell' +
              (i === 0 ? ' number-header' : '') +
              (i === 1 ? ' code-header' : '') +
              (i === 2 ? ' name-header' : '') +
              (i === 3 ? ' time-header' : '') +
              (i === 4 ? ' reason-header' : '') +
              (i === 5 ? ' attr-header' : '')
            }
          >
            {h}
          </div>
        ))}
      </div>
      <div className="stock-list" id={listId}>
        {stocks.length > 0 ? (
          stocks.map((s, i) => (
            <div key={s.code} className="stock-item" data-code={s.code}>
              <div className="stock-number">{i + 1}</div>
              <div className="stock-code">{s.code}</div>
              <div className="stock-name">{s.name}</div>
              <div className="stock-time red-number">{s.change_percent ?? '-'}</div>
              <div className="stock-reason" title={String(s.concept ?? '-')}>
                {s.concept ?? '-'}
              </div>
              <div className={'stock-attribute' + (s.attribute ? '' : ' is-empty')}>
                {s.attribute || '-'}
              </div>
            </div>
          ))
        ) : (
          <div className="empty">数据正在生成</div>
        )}
      </div>
    </div>
  );
}

function DabanPanel({ data }: { data: JjliveData['daban'] }): React.JSX.Element {
  return (
    <div className="day-container" id="daban">
      <div className="day-header">
        <h2>{formatDabanTitle(data.title)}</h2>
      </div>
      <div className="daban-stats" id="daban-stats">
        <DabanStats stats={data.stats} />
      </div>
      <DabanSubList subtitle="竞价涨停" listId="daban-up-stocks" stocks={data.limitUpStocks} />
      <DabanSubList subtitle="竞价跌停" listId="daban-down-stocks" stocks={data.limitDownStocks} />
    </div>
  );
}

/** 表格 id → 滚动容器选择器 */
const TABLE_CONTAINERS: Record<string, string> = {
  panel: '#day1 .auction-stock-list',
  day2: '#day2-stocks',
  daban: '#daban',
};

export function JjliveView({
  data,
  scrollTops,
  highlightTargets,
  onLayoutReady,
}: JjliveViewProps): React.JSX.Element {
  const rootRef = useRef<HTMLDivElement | null>(null);

  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const tables: Record<string, TableLayout> = {};
    for (const [table, selector] of Object.entries(TABLE_CONTAINERS)) {
      const el = root.querySelector<HTMLElement>(selector);
      if (!el) continue;
      // 归一化回 1600×700 坐标系（祖先有 transform: scale）
      const rectH = el.getBoundingClientRect().height;
      const clientH = el.clientHeight;
      const k = rectH > 0 && clientH > 0 ? rectH / clientH : 1;
      const inv = 1 / k;
      const elTop = el.getBoundingClientRect().top;
      const rowTops: Record<string, number> = {};
      for (const item of el.querySelectorAll<HTMLElement>('.stock-item[data-code]')) {
        const code = item.getAttribute('data-code');
        if (!code) continue;
        rowTops[code] =
          (item.getBoundingClientRect().top - elTop) * inv + el.scrollTop;
      }
      tables[table] = {
        clientHeight: el.clientHeight,
        scrollHeight: el.scrollHeight,
        maxScroll: Math.max(0, el.scrollHeight - el.clientHeight),
        rowTops,
      };
    }
    onLayoutReady({ tables });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 应用各表格滚动位置
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    for (const [table, selector] of Object.entries(TABLE_CONTAINERS)) {
      const el = root.querySelector<HTMLElement>(selector);
      if (!el) continue;
      const top = scrollTops[table];
      if (typeof top === 'number' && Math.abs(el.scrollTop - top) > 0.01) {
        el.scrollTop = top;
      }
    }
  });

  // 高亮当前字幕对应的数据点：竞价统计行（stats:<key>）与个股行（stock:<code>）
  // 个股行仅作用在第三列“竞价分析”（#daban），避免同名代码在其它列误亮。
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const statsKeys = new Set<string>();
    const stockCodes = new Set<string>();
    for (const t of highlightTargets) {
      if (t.startsWith('stats:')) statsKeys.add(t.slice('stats:'.length));
      else if (t.startsWith('stock:')) stockCodes.add(t.slice('stock:'.length));
    }
    for (const td of root.querySelectorAll<HTMLElement>('#daban [data-stats-key]')) {
      const key = td.getAttribute('data-stats-key');
      td.classList.toggle('rv-highlight', key != null && statsKeys.has(key));
    }
    for (const item of root.querySelectorAll<HTMLElement>('#daban .stock-item[data-code]')) {
      const code = item.getAttribute('data-code');
      item.classList.toggle('rv-highlight', code != null && stockCodes.has(code));
    }
  }, [highlightTargets]);

  // 第一列“竞价-实时面板”无数据时（历史复盘常见），压缩第一列宽度，把空间让给竞价解析并放大字号
  const panelEmpty = !data.panel || !data.panel.available || !(data.panel.rows?.length);
  return (
    <div ref={rootRef} className={'jjlive-view' + (panelEmpty ? ' is-panel-empty' : '')}>
      <button className="export-btn-jjlive">一键导出</button>
      <div className="two-days-container">
        <AuctionPanel data={data.panel} />
        <DaySealPanel data={data.day2} />
        <DabanPanel data={data.daban} />
      </div>
    </div>
  );
}

export default JjliveView;
