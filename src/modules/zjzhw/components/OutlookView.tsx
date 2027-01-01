import React from 'react';
import type { ZjData } from '../types';

export type OutlookFocus = { mode: 'structure' } | { mode: 'risks' };

interface Props {
  data: ZjData;
  focus: OutlookFocus;
  progress?: number;
}

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

const LEVEL_COLOR: Record<string, string> = {
  high: '#dc2626',
  mid: '#f59e0b',
  low: '#16a34a',
};

function StructureMode({ data, progress }: { data: ZjData; progress: number }) {
  const out = data.outlook;
  const reveal = (t: number) => clamp((progress - (t ?? 0)) / 0.07, 0, 1);
  const structureOp = reveal(out.structureReveal ?? 0.1);
  const strategies = out.strategies || [];
  const rv = (i: number) => (strategies[i]?.reveal ?? 0.25 + i * 0.3);

  return (
    <div className="zj-view zj-outlook">
      <div className="zj-header">
        <div className="zj-header-left">
          <h2>🧭 后市结构与方向</h2>
          <span className="zj-date-badge">📅 {data.dateText}</span>
        </div>
        <div className="zj-header-right">
          <span className="refresh-indicator active" />
          <span className="update-time">短线 / 中线策略</span>
        </div>
      </div>

      <div
        className="zj-structure-banner"
        style={{
          opacity: structureOp,
          transform: `translateY(${(1 - structureOp) * 12}px)`,
        }}
      >
        <span className="zj-banner-tag">资金结构</span>
        <span className="zj-banner-text">{out.structure}</span>
      </div>

      <div className="zj-strategy-grid">
        {strategies.map((st, i) => {
          const op = reveal(rv(i));
          return (
            <div
              key={st.title}
              className={`zj-strategy-card zj-strategy-${st.kind}`}
              style={{
                opacity: op,
                transform: `translateY(${(1 - op) * 14}px) scale(${0.95 + 0.05 * op})`,
              }}
            >
              <div className="zj-strategy-head">
                <span className="zj-strategy-kind">{st.kind === 'short' ? '短线' : '中线'}</span>
                <span className="zj-strategy-title">{st.title}</span>
                <span className="zj-strategy-tagline">{st.tagline}</span>
              </div>
              <div className="zj-strategy-items">
                {st.items.map((it) => (
                  <div key={it.label} className="zj-strategy-item">
                    <span className="zj-strategy-item-label">{it.label}</span>
                    <span className="zj-strategy-item-text">{it.text}</span>
                  </div>
                ))}
              </div>
              {st.risk ? (
                <div className="zj-strategy-risk">
                  <span className="zj-strategy-risk-label">风险</span>
                  <span className="zj-strategy-risk-text">{st.risk}</span>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>

      <div className="zj-sr-strip">
        <span className="zj-sr-item">短期支撑 <b style={{ color: '#16a34a' }}>{out.support}</b></span>
        <span className="zj-sr-item">短期压力 <b style={{ color: '#dc2626' }}>{out.resistance}</b></span>
      </div>
    </div>
  );
}

function RisksMode({ data, progress }: { data: ZjData; progress: number }) {
  const out = data.outlook;
  const reveal = (t: number) => clamp((progress - (t ?? 0)) / 0.07, 0, 1);
  const risks = out.risks || [];
  const rv = (i: number) => (risks[i]?.reveal ?? 0.3 + i * 0.16);
  const summaryOp = reveal(out.riskSummaryReveal ?? 0.85);

  return (
    <div className="zj-view zj-outlook">
      <div className="zj-header">
        <div className="zj-header-left">
          <h2>⚠️ 风险提示与总结</h2>
          <span className="zj-date-badge">📅 {data.dateText}</span>
        </div>
        <div className="zj-header-right">
          <span className="refresh-indicator active" />
          <span className="update-time">复盘收尾</span>
        </div>
      </div>

      <div className="zj-risk-list">
        {risks.map((r, i) => {
          const op = reveal(rv(i));
          return (
            <div
              key={r.title}
              className="zj-risk-row"
              style={{
                opacity: op,
                transform: `translateX(${(1 - op) * -14}px)`,
                borderLeftColor: LEVEL_COLOR[r.level] ?? '#f59e0b',
              }}
            >
              <span className="zj-risk-level" style={{ background: LEVEL_COLOR[r.level] ?? '#f59e0b' }}>
                {r.level === 'high' ? '高' : r.level === 'mid' ? '中' : '低'}
              </span>
              <div className="zj-risk-content">
                <div className="zj-risk-title">{r.title}</div>
                <div className="zj-risk-desc">{r.desc}</div>
              </div>
            </div>
          );
        })}
      </div>

      <div
        className="zj-closing-summary"
        style={{
          opacity: summaryOp,
          transform: `translateY(${(1 - summaryOp) * 14}px)`,
        }}
      >
        <span className="zj-banner-tag">综合总结</span>
        <span className="zj-banner-text">
          {data.outlook.summary || data.outlook.structure || ''}
        </span>
      </div>
    </div>
  );
}

export const OutlookView: React.FC<Props> = ({ data, focus, progress = 1 }) => {
  if (focus.mode === 'risks') {
    return <RisksMode data={data} progress={progress} />;
  }
  return <StructureMode data={data} progress={progress} />;
};
