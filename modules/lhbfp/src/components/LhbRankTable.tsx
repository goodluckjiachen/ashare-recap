import React from 'react';
import type { LhbRankRow } from '../types';

/* ============================================================
   通用榜单表：横向条形 + 表格行（净买入/净卖出/机构净买入/机构净卖出共用）。
   - 每行：序号 / 股票名称 / 金额条形（宽度按最大净额归一）/ 金额文字 / 涨跌幅 / 异动原因
   - 条形渐变色与文字颜色由 accent 决定（buy=橙，sell=玫红）
   - 行揭示时机由 build_timeline 注入 row.reveal（解说到哪、哪行浮现并保留）
   ============================================================ */

export type RankAccent = 'buy' | 'sell';

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

function changeColor(pct: number): string {
  if (pct > 0.001) return '#ff4d4f';
  if (pct < -0.001) return '#52c41a';
  return '#909399';
}

interface LhbRankTableProps {
  rows: LhbRankRow[];
  accent: RankAccent;
  label: string;
  /** 段内交互进度 0-1 */
  progress?: number;
}

export const LhbRankTable: React.FC<LhbRankTableProps> = ({ rows, accent, label, progress = 1 }) => {
  const reveal = (t: number) => clamp((progress - t) / 0.05, 0, 1);
  const maxNet = Math.max(1, ...rows.map((r) => r.netYi));
  const barColor =
    accent === 'buy'
      ? { from: '#fdba74', to: '#ea580c', text: '#c2410c', ring: 'rgba(234,88,12,0.35)' }
      : { from: '#86efac', to: '#16a34a', text: '#15803d', ring: 'rgba(22,163,74,0.35)' };

  return (
    <div className="lhb-rank">
      <div className="lhb-rank-head">
        <h3 className={accent === 'buy' ? 'buy' : 'sell'}>{label}</h3>
        <span className="lhb-rank-note">
          {accent === 'buy' ? '净买入金额 · 单位自动' : '净卖出金额 · 单位自动'}
        </span>
      </div>
      <div className="lhb-rank-list">
        <div className="lhb-rank-cols">
          <span style={{ width: 40 }}>#</span>
          <span style={{ width: 120 }}>股票名称</span>
          <span style={{ flex: 1 }}>净{accent === 'buy' ? '买入' : '卖出'}额</span>
          <span style={{ width: 110, textAlign: 'right' }}>金额</span>
          <span style={{ width: 80, textAlign: 'right' }}>涨跌幅</span>
          <span style={{ width: 220, textAlign: 'right' }}>异动原因</span>
        </div>
        {rows.map((r, i) => {
          const op = reveal(r.reveal ?? 1);
          const w = Math.max(4, (r.netYi / maxNet) * 100);
          return (
            <div
              key={r.name + i}
              className="lhb-rank-row"
              style={{ opacity: op, transform: `translateY(${(1 - op) * 10}px)` }}
            >
              <span className="lhb-rank-idx">{r.rank || i + 1}</span>
              <span className="lhb-rank-name">{r.name}</span>
              <span className="lhb-rank-bar-cell">
                <span
                  className="lhb-rank-bar"
                  style={{
                    width: `${w}%`,
                    background: `linear-gradient(90deg, ${barColor.from} 0%, ${barColor.to} 100%)`,
                    boxShadow: `0 0 8px ${barColor.ring}`,
                  }}
                />
              </span>
              <span className="lhb-rank-net" style={{ color: barColor.text }}>
                {r.net}
              </span>
              <span className="lhb-rank-change" style={{ color: changeColor(r.changePct) }}>
                {r.change}
              </span>
              <span className="lhb-rank-reason">{r.reason}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
};