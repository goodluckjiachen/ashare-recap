import React, { useLayoutEffect, useRef, useState } from 'react';
import { useCurrentFrame, useVideoConfig } from 'remotion';
import type { MonitorData, MonitorEvent, MonitorLegend, MonitorNews, MonitorSectorCard, MonitorBoard } from '../types';

/* ============================================================
   盯盘时间轴（StockMonitorTab.vue）1:1 静态复刻。
   - canvas 复刻 drawBackground/drawGrid/drawAxes/drawHorizontalLine/
     drawMarketLine/drawEventPoints（坐标均为 CSS 像素，dpr=1）。
   - 注释框/时间标签为绝对定位 DOM（annotation-container 内）。
   - focus.zoom 用 ease 插值 viewport（40 帧）；focus.news 叠加新闻卡片。
   ============================================================ */

export type MonitorFocus =
  | { mode: 'full' }
  | { mode: 'zoom'; zoom: string }
  | { mode: 'interact' }
  | { mode: 'news' }
  | { mode: 'index' }
  | { mode: 'resonance' }
  | { mode: 'logic' }
  | { mode: 'board' }
  | { mode: 'close' };

interface MonitorViewProps {
  data: MonitorData;
  /** 盘中消息（panzh.txt「四、盘中新闻」）——仅 focus.news/logic 时锚定显示 */
  news: MonitorNews[];
  focus: MonitorFocus;
  /** 段内进度 0—1（zoom / interact 动画用） */
  progress?: number;
}

/** 盘中新闻卡片宽度（消息逻辑复盘段；px 水平夹取用 NEWS_CARD_W/2 余量） */
const NEWS_CARD_W = 252;

const EVENT_COLORS: Record<string, string> = {
  '板块异动': '#1f77b4',
  '个股涨停': '#e63946',
  '个股跌停': '#2a9d8f',
  '炸板个股': '#ff9f1c',
  '翘板个股': '#7c4dff',
};
const LUNCH_END = 46800;
const LUNCH_GAP = 5400;
const FIXED_DISTANCE = 35;
const CHAR_H = 20;

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}
function easeInOut(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}
/** 折叠秒 → HH:MM:SS（轴刻度用，与 convertTimeToDisplay 一致） */
function foldToHMS(x: number): string {
  let s = x;
  if (s >= LUNCH_END - LUNCH_GAP) s += LUNCH_GAP; // 折叠反推真实时钟
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = Math.floor(s % 60);
  const p = (n: number) => n.toString().padStart(2, '0');
  return `${p(h)}:${p(m)}:${p(sec)}`;
}
/** 折叠秒 → HH:MM（事件点时间标签） */
function foldToHM(x: number): string {
  return foldToHMS(x).slice(0, 5);
}
function calculateOptimalInterval(range: number, targetDivisions: number): number {
  const rough = range / targetDivisions;
  const mag = Math.pow(10, Math.floor(Math.log10(rough)));
  let interval = rough / mag;
  if (interval < 1.5) interval = 1;
  else if (interval < 3) interval = 2;
  else if (interval < 7) interval = 5;
  else interval = 10;
  return interval * mag;
}

type VP = { minX: number; maxX: number; minY: number; maxY: number };

function fitYToWindow(data: MonitorData, minX: number, maxX: number): VP {
  const changes = data.market.points
    .filter((p) => p.x >= minX && p.x <= maxX)
    .map((p) => p.change);
  if (changes.length === 0) {
    return { minX, maxX, minY: -2, maxY: 2 };
  }
  // 源程序 initializeViewport：min/max ± 10% 区间 padding
  const minC = Math.min(...changes);
  const maxC = Math.max(...changes);
  let lo = minC;
  let hi = maxC;
  if (minC === maxC) {
    lo = -2;
    hi = 2;
  } else {
    const pad = (maxC - minC) * 0.1;
    lo -= pad;
    hi += pad;
  }
  return { minX, maxX, minY: lo, maxY: hi };
}

function getEventTypeColor(t: string): string {
  return EVENT_COLORS[t] || '#888';
}

interface Marker {
  x: number;
  y: number;
  time: string;
  name: string;
  color: string;
  eventType: string;
  idx: number;
}

function drawChart(
  canvas: HTMLCanvasElement,
  w: number,
  h: number,
  data: MonitorData,
  vp: VP,
  eventFilter: string,
  showEvents: boolean,
  /** 板块复盘段：只显示该板块个股的事件点（概念板块下拉选中板块后的画面） */
  stockFilter?: Set<string>
): Marker[] {
  const ctx = canvas.getContext('2d');
  if (!ctx || w <= 0 || h <= 0) return [];
  canvas.width = w;
  canvas.height = h;

  const { minX, maxX, minY, maxY } = vp;
  const xOf = (x: number) => ((x - minX) / (maxX - minX)) * w;
  const yOf = (y: number) => h - ((y - minY) / (maxY - minY)) * h;

  // 背景
  ctx.fillStyle = '#f8f9fa';
  ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = '#ddd';
  ctx.lineWidth = 1;
  ctx.strokeRect(0.5, 0.5, w - 1, h - 1);

  // 网格（10×10，#eee）
  ctx.strokeStyle = '#eee';
  ctx.lineWidth = 1;
  const GRID = 10;
  for (let i = 1; i < GRID; i++) {
    const gx = xOf(minX + ((maxX - minX) * i) / GRID);
    ctx.beginPath();
    ctx.moveTo(gx, 0);
    ctx.lineTo(gx, h);
    ctx.stroke();
    const gy = yOf(minY + ((maxY - minY) * i) / GRID);
    ctx.beginPath();
    ctx.moveTo(0, gy);
    ctx.lineTo(w, gy);
    ctx.stroke();
  }

  // 坐标轴（黑 2px）：X 底 + Y 左
  ctx.strokeStyle = 'black';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, h);
  ctx.lineTo(w, h);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(0, h);
  ctx.stroke();

  // 轴标签
  ctx.fillStyle = 'black';
  ctx.font = '12px "Microsoft YaHei", "SimHei", sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  const numTicks = 8;
  for (let i = 0; i <= numTicks; i++) {
    const tv = minX + ((maxX - minX) * i) / numTicks;
    const x = xOf(tv);
    ctx.beginPath();
    ctx.moveTo(x, h);
    ctx.lineTo(x, h + 5);
    ctx.stroke();
    ctx.fillText(foldToHMS(tv), x, h + 10);
  }
  // Y 轴标签
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  const priceRange = maxY - minY;
  const interval = calculateOptimalInterval(priceRange, 5);
  for (let yv = Math.ceil(minY / interval) * interval; yv <= maxY; yv += interval) {
    const y = yOf(yv);
    ctx.beginPath();
    ctx.moveTo(15, y);
    ctx.lineTo(10, y);
    ctx.stroke();
    ctx.fillText(yv.toFixed(2) + '%', 5, y);
  }

  // 0% 水平线
  const y0 = yOf(0);
  if (y0 >= 0 && y0 <= h) {
    ctx.strokeStyle = 'black';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, y0);
    ctx.lineTo(w, y0);
    ctx.stroke();
    ctx.fillStyle = 'black';
    ctx.font = '12px "Microsoft YaHei", "SimHei", sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText('0%', 10, y0);
  }

  // 上证分时线（#007bff 3px + 圆点每 10 点）
  ctx.strokeStyle = '#007bff';
  ctx.lineWidth = 3;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.beginPath();
  let first = true;
  for (const p of data.market.points) {
    if (p.x < minX || p.x > maxX) continue;
    const x = xOf(p.x);
    const y = yOf(p.change);
    if (first) {
      ctx.moveTo(x, y);
      first = false;
    } else {
      ctx.lineTo(x, y);
    }
  }
  ctx.stroke();
  ctx.fillStyle = '#007bff';
  for (let i = 0; i < data.market.points.length; i += 10) {
    const p = data.market.points[i];
    if (p.x < minX || p.x > maxX) continue;
    ctx.beginPath();
    ctx.arc(xOf(p.x), yOf(p.change), 3, 0, Math.PI * 2);
    ctx.fill();
  }

  // 事件点（锚定 0% 线，灰色虚线连接）——focus.news 时只显示分时线，不画异动事件
  const markers: Marker[] = [];
  const baseY = y0;
  if (showEvents) {
    for (const [evType, list] of Object.entries(data.events)) {
      if (eventFilter !== '全部显示' && eventFilter !== evType) continue;
      list.forEach((ev: MonitorEvent, idx: number) => {
        if (ev.x < minX || ev.x > maxX) return;
        if (stockFilter && !stockFilter.has(ev.stockName)) return;
        const x = xOf(ev.x);
        const color = getEventTypeColor(evType);
        markers.push({
          x,
          y: baseY,
          time: ev.time,
          name: ev.stockName,
          color,
          eventType: evType,
          idx,
        });
      });
    }
    markers.sort((a, b) => a.x - b.x);

    // 按 x 聚类（±10px 容差）做纵向散开
    const TOL = 10;
    const VSP = 35;
    const groups: Record<string, Marker[]> = {};
    for (const m of markers) {
      const key = String(Math.round(m.x / TOL) * TOL);
      if (!groups[key]) groups[key] = [];
      groups[key].push(m);
    }
    for (const g of Object.values(groups)) {
      if (g.length === 1) continue;
      g.forEach((m, i) => {
        m.y = baseY + (i - (g.length - 1) / 2) * VSP;
        m.y = clamp(m.y, 20, h - 20);
      });
    }

    for (const m of markers) {
      // 连接线
      if (Math.abs(m.y - baseY) > 2) {
        ctx.strokeStyle = 'gray';
        ctx.lineWidth = 1;
        ctx.setLineDash([5, 5]);
        ctx.beginPath();
        ctx.moveTo(m.x, baseY);
        ctx.lineTo(m.x, m.y);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      // 事件点（6px，白描边 2px）
      ctx.fillStyle = m.color;
      ctx.beginPath();
      ctx.arc(m.x, m.y, 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = 'white';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(m.x, m.y, 6, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  return markers;
}

export const MonitorView: React.FC<MonitorViewProps> = ({ data, news, focus, progress = 1 }) => {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  // box = 浮层 DOM 布局坐标（offsetWidth/Height），与画布 CSS 100% 的布局一致；
  // cw/ch = 画布缓冲像素（getBoundingClientRect，含 Remotion 1.2× 显示缩放），保证线稿清晰。
  const [box, setBox] = useState<{ w: number; h: number; cw: number; ch: number }>({ w: 0, h: 0, cw: 0, ch: 0 });
  const [markers, setMarkers] = useState<Marker[]>([]);

  // 视口计算
  const full = data.viewport;
  let vp: VP = full;
  let zoomT = 1;
  let interactHint = '';
  const isNews = focus.mode === 'news';
  const isIndex = focus.mode === 'index';
  const isResonance = focus.mode === 'resonance';
  const isLogic = focus.mode === 'logic';
  const isBoard = focus.mode === 'board';
  const showInteract = focus.mode === 'interact' || focus.mode === 'zoom';
  if (focus.mode === 'zoom') {
    const wave = data.waves.find((wd) => wd.no === focus.zoom) || data.waves[3];
    const zoomTarget: VP = wave
      ? fitYToWindow(data, wave.x0, wave.x1)
      : { minX: full.minX, maxX: full.maxX, minY: full.minY, maxY: full.maxY };
    const dur = Math.max(20, Math.min(60, fps * 1.2));
    zoomT = easeInOut(clamp(progress, 0, 1));
    vp = {
      minX: full.minX + (zoomTarget.minX - full.minX) * zoomT,
      maxX: full.maxX + (zoomTarget.maxX - full.maxX) * zoomT,
      minY: full.minY + (zoomTarget.minY - full.minY) * zoomT,
      maxY: full.maxY + (zoomTarget.maxY - full.maxY) * zoomT,
    };
  } else if (focus.mode === 'interact') {
    // 缩放/拖动交互序列：按 progress 在关键帧间插值（minY/maxY 随窗口 fit）
    const steps = data.interactions || [];
    if (steps.length > 0) {
      const t = clamp(progress, 0, 1);
      let a = steps[0];
      let b = steps[steps.length - 1];
      for (let i = 0; i < steps.length - 1; i++) {
        if (t >= steps[i].at && t <= steps[i + 1].at) {
          a = steps[i];
          b = steps[i + 1];
          break;
        }
      }
      const span = Math.max(1e-6, b.at - a.at);
      const k = easeInOut(clamp((t - a.at) / span, 0, 1));
      const minX = a.minX + (b.minX - a.minX) * k;
      const maxX = a.maxX + (b.maxX - a.maxX) * k;
      vp = fitYToWindow(data, minX, maxX);
      vp.minX = minX;
      vp.maxX = maxX;
      // 提示跟随正在进行的过渡（起点文案优先，空则用终点文案）
      interactHint = k < 1 ? (a.hint || b.hint) : b.hint;
    }
  }

  // 板块复盘段：按段内进度推导当前选中的概念板块（最后一个 start ≤ progress），
  // drawChart 只显示该板块个股事件点（概念板块下拉选中板块后的画面）。
  const defBoardStart = (i: number, n: number) => (n > 1 ? 0.02 + (0.88 - 0.02) * (i / (n - 1)) : 0.02);
  let boardIdx = 0;
  let boardNow: MonitorBoard | undefined;
  let boardFilter: Set<string> | undefined;
  if (isBoard) {
    const boards = data.boards || [];
    if (boards.length > 0) {
      for (let i = 0; i < boards.length; i++) {
        if (progress >= (boards[i].start ?? defBoardStart(i, boards.length))) boardIdx = i;
      }
      boardNow = boards[boardIdx];
      boardFilter = new Set(boardNow.stocks.map((s) => s.name));
    }
  }

  // 测量容器
  useLayoutEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      setBox({ w: el.offsetWidth, h: el.offsetHeight, cw: Math.round(r.width), ch: Math.round(r.height) });
    };
    measure();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => { ro?.disconnect(); };
  }, []);

  // 绘制（画布缓冲用 cw/ch：含 1.2× 显示缩放，线稿更清晰；浮层坐标用布局 w/h）
  useLayoutEffect(() => {
    const c = canvasRef.current;
    if (!c || box.cw <= 0 || box.ch <= 0) return;
    const ms = drawChart(
      c, box.cw, box.ch, data, vp, '全部显示',
      !(isNews || isIndex || isResonance || isLogic), boardFilter
    );
    // 空数组复用同一引用，避免每帧多余重渲染
    setMarkers((prev) => (prev.length === 0 && ms.length === 0 ? prev : ms));
  }, [box, data, vp.minX, vp.maxX, vp.minY, vp.maxY, isNews, isIndex, isResonance, isLogic, isBoard, boardIdx, news, frame]);

  // focus.news/logic（画面1）：盘中消息锚定到分时图对应时间位置（卡片 DOM，竖线连接 0% 线）
  const y0Px = box.h > 0
    ? box.h - ((0 - vp.minY) / (vp.maxY - vp.minY)) * box.h
    : 0;
  const logicSplit = data.logic?.chainSplit ?? 0.62;
  // 画面1→画面2 切换：新闻卡在切换点淡出，链路图在切换点淡入
  const chainFade = isLogic ? clamp((progress - logicSplit) / 0.05, 0, 1) : 0;
  const newsCards = (isNews || isLogic) && box.w > 0
    ? news
        .map((n, i) => {
          const x = clamp(n.x, vp.minX, vp.maxX);
          const px = ((x - vp.minX) / (vp.maxX - vp.minX)) * box.w;
          return { n, i, px: clamp(px, NEWS_CARD_W / 2 + 8, Math.max(NEWS_CARD_W / 2 + 8, box.w - NEWS_CARD_W / 2 - 8)) };
        })
        .filter((c) => c.px >= 0 && c.px <= box.w)
    : [];

  // 指标栏值
  const ind = data.indicators;
  const indicatorItems = [
    { label: '成交额', value: ind.turnover || '--', cls: '' },
    { label: '较昨日', value: ind.turnoverChange || '--', cls: '' },
    { label: '上涨', value: ind.riseCount || '--', cls: 'rise' },
    { label: '下跌', value: ind.fallCount || '--', cls: 'fall' },
    { label: '涨停', value: ind.limitUp || '--', cls: 'rise' },
    { label: '跌停', value: ind.limitDown || '--', cls: 'fall' },
    { label: '炸板', value: ind.broken || '--', cls: 'broken' },
    { label: '炸板率', value: ind.brokenRatio || '--', cls: 'broken' },
  ];

  // drawChart 的 marker 坐标是画布缓冲像素（box.cw/ch，含 Remotion 1.2× 显示缩放），
  // 浮层 DOM 用布局像素（box.w/h）定位，须按缓冲/布局比例折算（≈1.2）。
  const pxScale = box.w > 0 ? box.cw / box.w : 1;

  // range slider 位置
  const fullMin = data.viewport.minX;
  const fullMax = data.viewport.maxX;
  const rangeLeft = ((vp.minX - fullMin) / (fullMax - fullMin)) * 100;
  const rangeRight = ((vp.maxX - fullMin) / (fullMax - fullMin)) * 100;

  return (
    <div className="monitor-view">
      {/* 控制面板 */}
      <div className="control-panel">
        <div className="controls-container">
          <div className="button-group">
            {data.eventTypes.map((t) => (
              <button
                key={t}
                className={'event-button' + (t === '全部显示' ? ' active' : '')}
              >
                {t}
              </button>
            ))}
            <button className="event-button" style={{ marginLeft: 10, backgroundColor: '#409eff', color: '#fff' }}>
              重置视图
            </button>
            <button className="event-button replay-toggle" style={{ marginLeft: 10 }}>
              回放
            </button>
            <button
              className="event-button"
              style={{ marginLeft: 10, backgroundColor: '#ea580c', color: '#fff' }}
            >
              重新载入
            </button>
            <button className="event-button" style={{ marginLeft: 10, backgroundColor: '#409eff', color: '#fff' }}>
              一键导出
            </button>
          </div>
          <span className="title-inline">{data.title}</span>

          <div className="date-selector">
            <button className="date-nav-btn" disabled>◀</button>
            <div className="rv-date-display">{data.dateText || '2026-12-25'}</div>
            <button className="date-nav-btn" disabled>▶</button>
            <span className="date-mode-tag live">实时</span>
          </div>

          <div className="filter-checkbox">
            <label>
              <input type="checkbox" readOnly />
              剔除ST
            </label>
          </div>

          <div className="dropdown">
            <button
              className={'dropdown-button' + (isBoard && boardNow ? ' board-active' : '')}
            >
              {isBoard && boardNow ? `${boardNow.display}▼` : '概念板块▼'}
            </button>
            <div className="dropdown-content">
              <div className="dropdown-item">全部概念板块</div>
              {data.plates.map((p) => (
                <div
                  className="dropdown-item"
                  key={p.name}
                  style={isBoard && boardNow?.plate === p.name ? { background: '#409eff', color: '#fff' } : undefined}
                >
                  {p.name} ({p.count})
                </div>
              ))}
            </div>
          </div>

          <div className="update-info">
            最后更新: <span>{data.updateTime || '--:--:--'}</span>
          </div>
        </div>
      </div>

      <div className="main-container">
        <div className="chart-section">
          <div className="chart-container">
            <div className="chart-toolbar">
              {focus.mode === 'interact' ? (
                <div className="zoom-info">{interactHint || '拖动滑块或滚动鼠标缩放'}</div>
              ) : null}
            </div>
            <div
              ref={containerRef}
              className="annotation-container"
              style={{ width: 'calc(100% - 20px)', height: 'calc(100% - 20px)' }}
            >
              <canvas
                ref={canvasRef}
                style={{ width: '100%', height: '100%' }}
              />
              {/* 注释框（竖排文字）——marker 坐标为画布缓冲像素，换算成布局像素后定位 */}
              {markers.map((m, i) => {
                const mx = m.x / pxScale;
                const my = m.y / pxScale;
                const boxH = m.name.length * CHAR_H;
                const top =
                  m.idx % 2 === 0
                    ? my - FIXED_DISTANCE - boxH
                    : my + FIXED_DISTANCE;
                const clampedTop = top < 0 ? 10 : top + boxH > box.h ? box.h - boxH - 10 : top;
                return (
                  <div
                    key={i}
                    className="annotation-box"
                    style={{
                      position: 'absolute',
                      left: mx,
                      top: clampedTop,
                      transform: 'translateX(-50%)',
                      color: m.color,
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      height: boxH,
                      justifyContent: m.idx % 2 === 0 ? 'flex-end' : 'flex-start',
                      pointerEvents: 'auto',
                    }}
                  >
                    {m.name.split('').map((ch, ci) => (
                      <span
                        key={ci}
                        className="annotation-char"
                        style={{
                          color: m.color,
                          lineHeight: CHAR_H + 'px',
                          height: CHAR_H + 'px',
                          textAlign: 'center',
                          fontSize: '14px',
                          fontWeight: 'bold',
                        }}
                      >
                        {ch}
                      </span>
                    ))}
                  </div>
                );
              })}

              {/* focus.news / focus.logic 画面1：盘中消息卡片锚定在分时图对应时间位置（与 canvas 同坐标系） */}
              {(focus.mode === 'news' || focus.mode === 'logic') ? (
                <NewsOverlay cards={newsCards} y0={y0Px} boxH={box.h} progress={progress} split={logicSplit} dim={1 - chainFade} />
              ) : null}

              {/* focus.index：只显示上证分时线，叠加六段波段 + 关键点位量能 + 形态定性 */}
              {focus.mode === 'index' ? (
                <IndexOverlay data={data} vp={vp} box={box} progress={progress} />
              ) : null}

              {/* focus.resonance：只显示上证分时线，左右两栏叠加强/弱势板块 */}
              {focus.mode === 'resonance' ? (
                <ResonanceOverlay data={data} vp={vp} box={box} progress={progress} />
              ) : null}

              {/* focus.logic 画面2：全天核心逻辑链链路图（切换点后淡入，节点按解说词 cue 逐节点揭示） */}
              {focus.mode === 'logic' ? (
                <ChainOverlay data={data} box={box} progress={progress} split={logicSplit} />
              ) : null}

              {/* focus.board：概念板块下拉选中板块后的画面 + 解说词点名个股的闪动小三角 */}
              {focus.mode === 'board' ? (
                <BoardOverlay board={boardNow} markers={markers} box={box} y0={y0Px} progress={progress} frame={frame} pxScale={pxScale} />
              ) : null}
            </div>

            {showInteract ? (
              <div className="range-slider">
                <div
                  className="range-slider-inner"
                  style={{ left: rangeLeft + '%', right: 100 - rangeRight + '%' }}
                >
                  <div className="range-slider-handle left" />
                  <div className="range-slider-handle right" />
                </div>
              </div>
            ) : null}
          </div>

          {/* 指标栏 */}
          <div className="indicators-bar">
            {indicatorItems.map((it) => (
              <span className="indicator-item" key={it.label}>
                {it.label}{' '}
                <span className={'value' + (it.cls ? ' ' + it.cls : '')}>{it.value}</span>
              </span>
            ))}
          </div>
        </div>

        {/* 图例 */}
        <div className="legend-section">
          <div className="legend-container">
            <div className="legend-title">图例</div>
            <div className="legend-search-container">
              <input
                type="text"
                className="legend-search"
                placeholder="搜索股票名称或代码..."
                readOnly
              />
            </div>
            <div className="legend-items-container">
              {data.legend.map((item: MonitorLegend) => (
                <div className="legend-item" key={item.id}>
                  <span className="legend-color" style={{ backgroundColor: item.color }} />
                  <span className="legend-name">{item.name}</span>
                  {item.code ? <span className="legend-code">{item.code}</span> : null}
                  {item.type === 'stock' ? (
                    <button className="focus-star" title="加入聚焦（只显示这几支）">
                      ★
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

/* 消息逻辑复盘段：盘中消息（panzh.txt「四、盘中新闻」，真实 5 条）
   卡片锚定在上证分时线对应时间位置：偶数条在 0% 轴之上、奇数条在轴之下，上下交错；
   竖虚线 + 轴上锚点标出发生时刻，标题精简、下方附影响描述。
   focus.logic 时按解说词 cue 逐条揭示，并在画面1→画面2 切换点淡出。 */
const NEWS_GAP = 14;   // 卡片与 0% 轴的距离
const NewsOverlay: React.FC<{
  cards: { n: MonitorNews; i: number; px: number }[];
  y0: number;
  boxH: number;
  progress: number;
  /** 画面1→画面2 切换点（段内进度 0-1）；用于兜底揭示区间 */
  split: number;
  /** 可见度：画面1 为 1，进入画面2 后渐变为 0 */
  dim: number;
}> = ({ cards, y0, boxH, progress, split, dim }) => {
  const cnt = cards.length;
  const defReveal = (i: number) =>
    cnt > 1 ? 0.05 + Math.max(0.2, split - 0.1) * (i / (cnt - 1)) : 0.05;
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);
  return (
    <div style={{ position: 'absolute', inset: 0, zIndex: 80, pointerEvents: 'none' }}>
      {cards.map(({ n, i, px }) => {
        const t = Math.min(n.reveal ?? defReveal(i), Math.max(0.05, split - 0.02));
        const op = reveal(t) * dim;
        if (op <= 0) return null;
        const above = i % 2 === 0;
        const accent = above ? '#1f77b4' : '#ff9f1c';
        return (
          <React.Fragment key={i}>
            {/* 0% 轴上的锚点圆点（发生时刻） */}
            <div
              style={{
                position: 'absolute',
                left: px - 3,
                top: y0 - 3,
                width: 6,
                height: 6,
                borderRadius: '50%',
                background: accent,
                border: '1.5px solid #fff',
                boxShadow: '0 0 0 1px rgba(0,0,0,0.12)',
                opacity: op,
              }}
            />
            {/* 连接线：0% 轴 → 卡片 */}
            <div
              style={{
                position: 'absolute',
                left: px,
                top: above ? y0 - NEWS_GAP : y0,
                height: NEWS_GAP,
                borderLeft: '1px dashed #e63946',
                opacity: op,
              }}
            />
            {/* 卡片（上方：bottom 锚定贴轴；下方：top 锚定贴轴） */}
            <div
              style={{
                position: 'absolute',
                left: px - NEWS_CARD_W / 2,
                ...(above ? { bottom: boxH - y0 + NEWS_GAP } : { top: y0 + NEWS_GAP }),
                width: NEWS_CARD_W,
                boxSizing: 'border-box',
                background: 'rgba(255,255,255,0.97)',
                border: '1px solid #f0c0c0',
                borderLeft: `3px solid ${accent}`,
                borderRadius: 6,
                boxShadow: '0 3px 12px rgba(0,0,0,0.10)',
                padding: '6px 9px',
                display: 'flex',
                flexDirection: 'column',
                gap: 2,
                opacity: op,
                transform: `translateY(${(1 - op) * 6}px)`,
              }}
            >
              <span style={{ fontSize: 11, fontWeight: 700, color: '#e63946', lineHeight: 1.2 }}>
                {n.time}
              </span>
              <span style={{ fontSize: 13, fontWeight: 600, color: '#333', lineHeight: 1.35 }}>
                {n.short}
              </span>
              <span
                style={{
                  fontSize: 11,
                  color: '#777',
                  lineHeight: 1.4,
                  display: '-webkit-box',
                  WebkitBoxOrient: 'vertical',
                  WebkitLineClamp: 4,
                  overflow: 'hidden',
                }}
              >
                {n.impact}
              </span>
            </div>
          </React.Fragment>
        );
      })}
    </div>
  );
};

/* 链路图连接箭头：进入目标节点（i=0 无箭头），随目标节点同步揭示。
   蛇形布局：第 1 行向右 → 末端向下 → 第 2 行向左。 */
const ChainArrow: React.FC<{
  i: number;
  left: number;
  top: number;
  cardW: number;
  cardH: number;
  gapX: number;
  gapY: number;
  col: number;
  row: number;
  rowStart: boolean;
  color: string;
  op: number;
}> = ({ i, left, top, cardW, cardH, gapX, gapY, row, rowStart, color, op }) => {
  if (i <= 0) return null;
  const y = top + cardH / 2 - 1;
  let x = 0;
  let len = 0;
  let dir: 'right' | 'left' | 'down' = 'right';
  if (rowStart) {
    // 换行首节点：从上一行末尾垂直向下进入
    dir = 'down';
    x = left + cardW / 2 - 1;
    len = gapY;
  } else if (row % 2 === 0) {
    dir = 'right';
    x = left - gapX;
    len = gapX;
  } else {
    dir = 'left';
    x = left + cardW;
    len = gapX;
  }
  const horiz = dir !== 'down';
  const style: React.CSSProperties = { position: 'absolute', opacity: op, background: color };
  if (horiz) {
    style.left = x;
    style.top = y;
    style.width = len;
    style.height = 2;
  } else {
    style.left = x;
    style.top = top - gapY;
    style.width = 2;
    style.height = len;
  }
  const head: React.CSSProperties = { position: 'absolute', width: 0, height: 0 };
  if (dir === 'right') {
    head.right = -1; head.top = -4;
    head.borderLeft = `8px solid ${color}`;
    head.borderTop = '5px solid transparent';
    head.borderBottom = '5px solid transparent';
  } else if (dir === 'left') {
    head.left = -1; head.top = -4;
    head.borderRight = `8px solid ${color}`;
    head.borderTop = '5px solid transparent';
    head.borderBottom = '5px solid transparent';
  } else {
    head.left = -4; head.top = gapY - 8;
    head.borderTop = `8px solid ${color}`;
    head.borderLeft = '5px solid transparent';
    head.borderRight = '5px solid transparent';
  }
  return <div style={style}><div style={head} /></div>;
};

/* 消息逻辑复盘段 · 画面2：全天核心逻辑链链路图（panzh.txt「五、全天总结 · 核心逻辑链条」）。
   6 节点按 → 拆成 2 行蛇形布局，节点按解说词 cue 逐节点揭示（已出现的保留），
   箭头随目标节点同步出现；链路图整体在画面1→画面2 切换点淡入。 */
const ChainOverlay: React.FC<{
  data: MonitorData;
  box: { w: number; h: number };
  progress: number;
  split: number;
}> = ({ data, box, progress, split }) => {
  const chain = data.logic?.chain;
  if (!chain || chain.length === 0 || box.w <= 0 || box.h <= 0) return null;
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);
  const n = chain.length;
  const defReveal = (i: number) =>
    n > 1 ? split + 0.03 + (0.97 - split - 0.06) * (i / (n - 1)) : split + 0.03;

  // 节点语义色：冲高/反抽（上行）=红，下杀/回落（下行）=绿（A股红涨绿跌惯例）
  const ACCENT = ['#d6303d', '#1e8070', '#1e8070', '#1e8070', '#d6303d', '#1e8070'];

  const PAD = 18;
  const TITLE_H = 44;
  const GAP_X = 46;
  const GAP_Y = 48;
  // 按节点数量动态选列数/行数：≤4 个 2 列，5–6 个 3 列，7–8 个 4 列，更多最多 4 列多行；
  // 卡片宽高随行数自动缩放，保证所有节点都完整落在画布内（如 7 个节点 → 4 列 2 行）。
  const COLS = n <= 2 ? n : Math.min(4, Math.ceil(n / 2));
  const ROWS = Math.ceil(n / COLS);
  const cardW = (box.w - PAD * 2 - GAP_X * (COLS - 1)) / COLS;
  const rowsH = box.h - PAD * 2 - TITLE_H;
  const cardH = (rowsH - GAP_Y * (ROWS - 1)) / ROWS;
  const titleFont = cardH < 150 ? 15 : 17;
  const detailFont = cardH < 150 ? 12.5 : 13.5;

  const nodePos = (i: number) => {
    const row = Math.floor(i / COLS);
    const col0 = i % COLS;
    const col = row % 2 === 0 ? col0 : COLS - 1 - col0;
    return {
      left: PAD + col * (cardW + GAP_X),
      top: PAD + TITLE_H + row * (cardH + GAP_Y),
      col,
      row,
    };
  };

  const backdropOp = reveal(split);
  const headOp = reveal(split + 0.005);

  return (
    <div style={{ position: 'absolute', inset: 0, zIndex: 70, pointerEvents: 'none' }}>
      {/* 半透明白底：压暗分时线，突出链路图（画面2） */}
      <div style={{ position: 'absolute', inset: 0, background: 'rgba(247,248,250,0.88)', opacity: backdropOp }} />
      {/* 标题 */}
      {headOp > 0 ? (
        <div
          style={{
            position: 'absolute',
            left: PAD,
            top: PAD,
            opacity: headOp,
            transform: `translateY(${(1 - headOp) * 6}px)`,
            fontSize: 15,
            fontWeight: 800,
            color: '#fff',
            letterSpacing: 0.5,
            background: '#2f3a4f',
            borderRadius: 7,
            padding: '7px 14px',
            boxShadow: '0 2px 10px rgba(0,0,0,0.18)',
            whiteSpace: 'nowrap',
          }}
        >
          全天核心逻辑链
        </div>
      ) : null}

      {chain.map((nd, i) => {
        const t = Math.max(nd.reveal ?? defReveal(i), split + 0.02);
        const op = reveal(t);
        if (op <= 0) return null;
        const { left, top, col, row } = nodePos(i);
        const rowStart = row > 0 && i % COLS === 0;
        const accent = ACCENT[i % ACCENT.length];
        return (
          <React.Fragment key={i}>
            <ChainArrow
              i={i}
              left={left}
              top={top}
              cardW={cardW}
              cardH={cardH}
              gapX={GAP_X}
              gapY={GAP_Y}
              col={col}
              row={row}
              rowStart={rowStart}
              color={accent}
              op={op}
            />
            {/* 节点卡 */}
            <div
              style={{
                position: 'absolute',
                left,
                top,
                width: cardW,
                height: cardH,
                boxSizing: 'border-box',
                background: 'rgba(255,255,255,0.99)',
                border: `1px solid ${accent}44`,
                borderLeft: `5px solid ${accent}`,
                borderRadius: 9,
                boxShadow: '0 4px 16px rgba(0,0,0,0.10)',
                padding: '10px 12px',
                display: 'flex',
                flexDirection: 'column',
                gap: 5,
                opacity: op,
                transform: `translateY(${(1 - op) * 10}px)`,
                overflow: 'hidden',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span
                  style={{
                    width: 22,
                    height: 22,
                    borderRadius: '50%',
                    background: accent,
                    color: '#fff',
                    fontSize: 12,
                    fontWeight: 800,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0,
                  }}
                >
                  {i + 1}
                </span>
                <span style={{ fontSize: titleFont, fontWeight: 800, color: '#1a1a1a', lineHeight: 1.2 }}>{nd.title}</span>
              </div>
              <div style={{ fontSize: detailFont, fontWeight: 600, color: '#444', lineHeight: 1.4, paddingLeft: 30 }}>
                {nd.detail}
              </div>
            </div>
          </React.Fragment>
        );
      })}
    </div>
  );
};

/* 共振复盘段（第二部分）：只显示上证分时线，屏幕左右两栏 —— 左=强势板块（抗跌/逆势），右=弱势板块（共振杀跌）。
   数据全部来自 panzh.txt「二、板块轮动与指数联动分析」（真实数据源），按解说词 cue 逐卡揭示。 */
const ResonanceOverlay: React.FC<{
  data: MonitorData;
  vp: VP;
  box: { w: number; h: number };
  progress: number;
}> = ({ data, box, progress }) => {
  const res = data.resonance;
  if (!res || box.w <= 0 || box.h <= 0) return null;
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);
  const defReveal = (len: number, i: number) =>
    len > 1 ? 0.06 + (0.92 - 0.06) * (i / (len - 1)) : 0.06;

  const renderColumn = (
    title: string,
    accent: string,
    items: MonitorSectorCard[],
    left: boolean,
  ) => {
    const PANEL_W = 300;
    const HEAD_REVEAL = 0.02;
    const headOp = reveal(HEAD_REVEAL);
    return (
      <div
        style={{
          position: 'absolute',
          top: 10,
          ...(left ? { left: 10 } : { right: 10 }),
          width: PANEL_W,
          maxHeight: box.h - 20,
          boxSizing: 'border-box',
          padding: '8px 8px 10px',
          background: 'rgba(255,255,255,0.84)',
          border: '1px solid rgba(0,0,0,0.06)',
          borderRadius: 10,
          boxShadow: '0 4px 16px rgba(0,0,0,0.08)',
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
        }}
      >
        {headOp > 0 ? (
          <div
            style={{
              opacity: headOp,
              fontSize: 14,
              fontWeight: 800,
              color: '#fff',
              letterSpacing: 0.5,
              background: accent,
              borderRadius: 6,
              padding: '6px 11px',
              boxShadow: '0 2px 8px rgba(0,0,0,0.16)',
              whiteSpace: 'nowrap',
            }}
          >
            {title}
          </div>
        ) : null}
        {items.map((s, i) => {
          const op = reveal(s.reveal ?? defReveal(items.length, i));
          if (op <= 0) return null;
          return (
            <div
              key={s.name}
              style={{
                opacity: op,
                transform: `translateY(${(1 - op) * 8}px)`,
                background: 'rgba(255,255,255,0.97)',
                border: `1px solid ${accent}44`,
                borderLeft: `4px solid ${accent}`,
                borderRadius: 7,
                boxShadow: '0 3px 12px rgba(0,0,0,0.12)',
                padding: '8px 10px',
                display: 'flex',
                flexDirection: 'column',
                gap: 3,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                <span style={{ fontSize: 15, fontWeight: 800, color: '#1a1a1a', lineHeight: 1.2 }}>{s.name}</span>
                <span style={{ fontSize: 11.5, fontWeight: 700, color: accent, whiteSpace: 'nowrap', flexShrink: 0 }}>
                  {s.strength}
                </span>
              </div>
              <div style={{ fontSize: 12, fontWeight: 600, color: '#444', lineHeight: 1.3 }}>{s.link}</div>
              <div style={{ fontSize: 11.5, color: '#777', lineHeight: 1.35 }}>{s.logic}</div>
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <div style={{ position: 'absolute', inset: 0, zIndex: 70, pointerEvents: 'none' }}>
      {renderColumn('强势板块 · 抗跌/逆势', '#d6303d', res.strong, true)}
      {renderColumn('弱势板块 · 共振杀跌', '#1e8070', res.weak, false)}
    </div>
  );
};

/* 板块复盘段（第四部分）：概念板块下拉选中某板块后的画面（只显示该板块个股事件点 + 竖排名称标签）。
   解说词点到某只个股时，在其名称标签位置闪动小三角（frame 驱动透明度脉冲）：
   名称在 0% 横轴上方 → 名称上方顶点向下的小三角；名称在轴下方 → 名称下方顶点向上的小三角。 */
const TRI_H = 13;    // 三角高（px）
const TRI_HALF = 9;  // 三角半宽（px）
const TRI_GAP = 6;   // 三角与名称标签的间距（px）
const FLASH_WIN = 0.06; // 闪动持续窗口（段内进度）：点名个股闪 ~3s 后淡出，避免累积
const BoardOverlay: React.FC<{
  board: MonitorBoard | undefined;
  markers: Marker[];
  box: { w: number; h: number };
  y0: number;
  progress: number;
  frame: number;
  /** marker 缓冲像素 → 布局像素折算比例（≈1.2） */
  pxScale: number;
}> = ({ board, markers, box, y0, progress, frame, pxScale }) => {
  if (!board || board.stocks.length === 0 || box.w <= 0 || box.h <= 0) return null;
  const flash = 0.35 + 0.65 * Math.abs(Math.sin(frame * 0.13));
  const items: React.ReactNode[] = [];
  for (const s of board.stocks) {
    if (!s.hl) continue;
    const t = s.reveal ?? 1;
    if (progress < t || progress >= t + FLASH_WIN) continue;
    const m = markers.find((mm) => mm.name === s.name);
    if (!m) continue;
    const mx = m.x / pxScale;
    const my = m.y / pxScale;
    const boxH = m.name.length * CHAR_H;
    const top = m.idx % 2 === 0 ? my - FIXED_DISTANCE - boxH : my + FIXED_DISTANCE;
    const clampedTop = top < 0 ? 10 : top + boxH > box.h ? box.h - boxH - 10 : top;
    const above = clampedTop + boxH / 2 < y0; // 名称中心在 0% 横轴上方
    items.push(
      <div
        key={s.name}
        style={{
          position: 'absolute',
          left: mx,
          top: above ? clampedTop - TRI_GAP - TRI_H : clampedTop + boxH + TRI_GAP,
          transform: 'translateX(-50%)',
          width: 0,
          height: 0,
          opacity: flash,
          ...(above
            ? // 顶点向下：名称上方
              { borderTop: `${TRI_H}px solid #f59e0b`, borderLeft: `${TRI_HALF}px solid transparent`, borderRight: `${TRI_HALF}px solid transparent` }
            : // 顶点向上：名称下方
              { borderBottom: `${TRI_H}px solid #f59e0b`, borderLeft: `${TRI_HALF}px solid transparent`, borderRight: `${TRI_HALF}px solid transparent` }),
        }}
      />
    );
  }
  if (items.length === 0) return null;
  return <div style={{ position: 'absolute', inset: 0, zIndex: 90, pointerEvents: 'none' }}>{items}</div>;
};

/* 指数复盘段（第一部分）：只显示上证分时线，叠加六段波段 + 关键点位量能 + 形态定性。
   数据全部来自 panzh.txt「一、上证指数」（真实数据源），按 progress 逐段揭示。 */
const IndexOverlay: React.FC<{
  data: MonitorData;
  vp: VP;
  box: { w: number; h: number };
  progress: number;
}> = ({ data, vp, box, progress }) => {
  const idx = data.index;
  if (!idx || idx.waves.length === 0 || box.w <= 0 || box.h <= 0) return null;
  const { minX, maxX, minY, maxY } = vp;
  const xOf = (x: number) => ((x - minX) / (maxX - minX)) * box.w;
  const yOf = (y: number) => box.h - ((y - minY) / (maxY - minY)) * box.h;

  // 揭示节奏：由 build_timeline.py 按解说词 cue 注入 reveal（解说到哪、文字就在哪出现，已出现的保留）。
  // 缺省回退旧硬编码值（无 reveal 字段的数据，向后兼容）。
  const waveReveal = (i: number) => idx.waves[i]?.reveal ?? (0.06 + i * 0.07);
  const kpReveal = (i: number) => idx.keyPoints[i]?.reveal ?? (0.56 + i * 0.10);
  const SHAPE_REVEAL = idx.shape?.reveal ?? 0.78;
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);

  // 方向色：冲高/反抽=红，下杀/下探/回落=绿，横盘=橙（均压深，保证条内白字对比度 ≥4.5:1）
  const waveColor = (d: string) =>
    d.includes('冲高') || d.includes('反抽') ? '#d6303d'
    : d.includes('横盘') ? '#bf7c08'
    : '#1e8070';

  // 波段色带：贴图表下部（分时线低谷之上、指标栏之下），不遮线上点位
  const CHIP_TOP = 340;
  const CHIP_H = 30;

  return (
    <div style={{ position: 'absolute', inset: 0, zIndex: 70, pointerEvents: 'none' }}>
      {/* 六段波段：按时段位置铺色带 + 波段号/方向 + 时段；
          窄波段（①⑥）色带不足容纳文字，改为色带上方浮动胶囊（号+方向+时段），避免被裁切 */}
      {idx.waves.map((w, i) => {
        const op = reveal(waveReveal(i));
        if (op <= 0) return null;
        const xs = xOf(w.x0);
        const xe = xOf(w.x1);
        const width = Math.max(2, xe - xs);
        const color = waveColor(w.direction);
        const short = w.direction.replace(/（.*?）/, '').replace(/宽基ETF托盘脉冲/, '托盘').replace(/跟风不足/, '').replace(/弱势/, '').replace(/单边/, '').replace(/震荡/, '');
        const isNarrow = width < 130;
        return (
          <React.Fragment key={w.no}>
            <div
              style={{
                position: 'absolute',
                left: xs,
                width,
                top: CHIP_TOP,
                height: CHIP_H,
                background: color,
                opacity: 0.95 * op,
                borderRadius: 4,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                overflow: 'hidden',
                boxShadow: '0 1px 3px rgba(0,0,0,0.25)',
              }}
            >
              {!isNarrow ? (
                <span style={{ fontSize: 17, fontWeight: 800, color: '#fff', lineHeight: 1, whiteSpace: 'nowrap', textShadow: '0 1px 2px rgba(0,0,0,0.35)' }}>
                  {w.no} {short}
                </span>
              ) : null}
            </div>
            {/* 窄波段：色带上方浮动胶囊，号+方向+时段全部可读（左右钳制防溢出） */}
            {isNarrow ? (
              <div
                style={{
                  position: 'absolute',
                  left: clamp(xe - 172, 4, Math.max(4, box.w - 176)),
                  top: CHIP_TOP - 31,
                  width: 172,
                  height: 27,
                  boxSizing: 'border-box',
                  background: color,
                  borderRadius: 12,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 5,
                  opacity: 0.97 * op,
                  boxShadow: '0 2px 5px rgba(0,0,0,0.28)',
                  whiteSpace: 'nowrap',
                  overflow: 'hidden',
                }}
              >
                <span style={{ fontSize: 16, fontWeight: 800, color: '#fff', textShadow: '0 1px 2px rgba(0,0,0,0.35)' }}>{w.no} {short}</span>
                <span style={{ fontSize: 13, fontWeight: 700, color: '#ffffffdd' }}>{w.time}</span>
              </div>
            ) : null}
            {/* 宽波段：时段（及起止点位）标在色带正下方 */}
            {!isNarrow ? (
              <div
                style={{
                  position: 'absolute',
                  left: (xs + xe) / 2,
                  top: CHIP_TOP + CHIP_H + 4,
                  transform: 'translateX(-50%)',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  lineHeight: 1.2,
                  whiteSpace: 'nowrap',
                  opacity: op,
                }}
              >
                <span style={{ fontSize: 14, fontWeight: 700, color: '#444' }}>{w.time}</span>
                {width >= 200 && w.range ? (
                  <span style={{ fontSize: 12.5, fontWeight: 600, color: '#666', marginTop: 1 }}>
                    {w.range}
                  </span>
                ) : null}
              </div>
            ) : null}
          </React.Fragment>
        );
      })}

      {/* 关键点位量能：最高/最低点锚定在分时线对应时刻 */}
      {idx.keyPoints.map((kp, i) => {
        const op = reveal(kpReveal(i));
        if (op <= 0) return null;
        // 分时线在该时刻的 change（取最接近的点）
        let change = 0;
        let best = Infinity;
        for (const p of data.market.points) {
          const d = Math.abs(p.x - kp.x);
          if (d < best) { best = d; change = p.change; }
        }
        const x = xOf(kp.x);
        const y = yOf(change);
        const isHigh = kp.kind === 'high';
        const color = isHigh ? '#d6303d' : '#1e8070';
        const CARD_W = 218;
        // 高点卡放点位右侧、低点卡放点位左侧；低点卡下移，避开右上角形态定性面板
        const top = isHigh ? 12 : 132;
        const cardLeft = isHigh
          ? clamp(x + 18, 8, Math.max(8, box.w - CARD_W - 12))
          : clamp(x - 18 - CARD_W, 8, Math.max(8, box.w - CARD_W - 12));
        const cardBottom = top + 88;
        return (
          <React.Fragment key={kp.kind}>
            {/* 竖向连线：分时线点位 ↔ 量能卡片 */}
            <div
              style={{
                position: 'absolute',
                left: x + (isHigh ? -3 : 3),
                top: Math.min(y, cardBottom),
                height: Math.abs(y - cardBottom),
                borderLeft: `1px dashed ${color}`,
                opacity: 0.65 * op,
                zIndex: 80,
              }}
            />
            {/* 点位标记（画在卡片之上，避免被卡片遮住） */}
            <div
              style={{
                position: 'absolute',
                left: x - 6,
                top: y - 6,
                width: 12,
                height: 12,
                borderRadius: '50%',
                background: color,
                border: '2px solid #fff',
                boxShadow: `0 0 0 1px ${color}`,
                opacity: op,
                zIndex: 90,
              }}
            />
            {/* 量能卡片 */}
            <div
              style={{
                position: 'absolute',
                left: cardLeft,
                top,
                width: CARD_W,
                boxSizing: 'border-box',
                background: 'rgba(255,255,255,0.98)',
                border: `1px solid ${color}55`,
                borderLeft: `4px solid ${color}`,
                borderRadius: 7,
                boxShadow: '0 4px 14px rgba(0,0,0,0.14)',
                padding: '8px 10px',
                display: 'flex',
                flexDirection: 'column',
                gap: 3,
                opacity: op,
              }}
            >
              <span style={{ fontSize: 14.5, fontWeight: 800, color, lineHeight: 1.2 }}>
                {isHigh ? '全天最高' : '全天最低'} · {kp.time}
              </span>
              <span style={{ fontSize: 18, fontWeight: 700, color: '#1a1a1a', lineHeight: 1.3 }}>
                {kp.level} · 量比 {kp.volRatio}
              </span>
              <span style={{ fontSize: 13.5, color: '#555', lineHeight: 1.3 }}>
                该分钟 {kp.minuteVol}亿 / 前5分钟均 {kp.prev5Vol}亿
              </span>
            </div>
          </React.Fragment>
        );
      })}

      {/* 形态定性：分时图上方浮动定性面板（最后揭示） */}
      {idx.shape && idx.shape.label ? (
        <div
          style={{
            position: 'absolute',
            right: 12,
            top: 12,
            width: 488,
            opacity: reveal(SHAPE_REVEAL),
            transform: `translateY(${(1 - reveal(SHAPE_REVEAL)) * -10}px)`,
            background: 'rgba(255,251,235,0.98)',
            border: '1px solid #e8b64a',
            borderLeft: '5px solid #bf7c08',
            borderRadius: 9,
            boxShadow: '0 7px 24px rgba(0,0,0,0.16)',
            padding: '11px 15px',
            zIndex: 90,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <span style={{ fontSize: 15, fontWeight: 800, color: '#a3620a' }}>形态定性</span>
            <span style={{ fontSize: 19, fontWeight: 800, color: '#1a1a1a' }}>{idx.shape.label}</span>
          </div>
          <div style={{ fontSize: 15, color: '#5a4a2a', marginTop: 5, lineHeight: 1.5 }}>
            {idx.shape.desc}
          </div>
        </div>
      ) : null}
    </div>
  );
};
