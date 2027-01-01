import React from 'react';
import { ElIcon, ICON } from './Icons';
import { MonitorView, type MonitorFocus } from './MonitorView';
import { ReviewView, type ReviewFocus } from './ReviewView';
import { JinjiView, type JinjiFocus } from './JinjiView';
import type { Focus, ViewName, Views } from '../types';

const TABS: { label: string; icon: readonly string[]; view: ViewName | null }[] = [
  { label: '竞价封单', icon: ICON.Timer, view: null },
  { label: '盯盘时间轴', icon: ICON.TrendCharts, view: 'timeaxis' },
  { label: '异动股票', icon: ICON.Warning, view: 'yidong' },
  { label: '涨停晋级', icon: ICON.Trophy, view: 'jinji' },
  { label: '文档系统', icon: ICON.Document, view: null },
  { label: '常用分享', icon: ICON.Share, view: null },
];

export interface ViewLayer {
  view: ViewName;
  opacity: number;
  focus: Focus;
  progress: number;
}

function monitorFocus(f: Focus): MonitorFocus {
  if (f.mode === 'zoom') return { mode: 'zoom', zoom: f.zoom || 'wave4' };
  if (f.mode === 'interact') return { mode: 'interact' };
  if (f.mode === 'news') return { mode: 'news' };
  if (f.mode === 'index') return { mode: 'index' };
  if (f.mode === 'resonance') return { mode: 'resonance' };
  if (f.mode === 'logic') return { mode: 'logic' };
  if (f.mode === 'board') return { mode: 'board' };
  if (f.mode === 'close') return { mode: 'close' };
  return { mode: 'full' };
}
function reviewFocus(f: Focus): ReviewFocus {
  if (f.mode === 'legend') return { mode: 'legend', legend: f.legend || 'concept', plate: f.plate };
  if (f.mode === 'sort') return { mode: 'sort', sort: f.sort || 'board' };
  return { mode: 'stats' };
}
function jinjiFocus(f: Focus): JinjiFocus {
  if (f.mode === 'ladder') return { mode: 'ladder' };
  return { mode: 'sector' };
}

export function SoftwareShell({
  views,
  layers,
  activeView,
}: {
  views: Views;
  layers: ViewLayer[];
  activeView: ViewName;
}): React.JSX.Element {
  const activeTab = TABS.findIndex((t) => t.view === activeView);
  return (
    <div className="pqjy-software" data-v-app>
      <div className="app-container" data-v-app>
        <div className="layout el-container" data-v-app>
          <main className="main-content el-main" data-v-app>
            <div className="main-tabs el-tabs el-tabs--top el-tabs--border-card" data-v-app>
              <div className="el-tabs__header is-top">
                <div className="el-tabs__nav-wrap is-top">
                  <div className="el-tabs__nav-scroll">
                    <div className="el-tabs__nav is-top" role="tablist">
                      {TABS.map((tab, i) => (
                        <div
                          key={tab.label}
                          id={`tab-${i}`}
                          className={`el-tabs__item is-top${i === activeTab ? ' is-active' : ''}`}
                          role="tab"
                          aria-selected={i === activeTab ? 'true' : 'false'}
                          tabIndex={-1}
                        >
                          <span className="tab-label" data-v-app>
                            <ElIcon paths={tab.icon} />
                            {tab.label}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
              <div className="el-tabs__content" style={{ position: 'relative' }}>
                {layers.map((l, i) => (
                  <div
                    key={l.view + i}
                    className="el-tab-pane"
                    role="tabpanel"
                    style={{
                      position: layers.length > 1 ? 'absolute' : 'static',
                      inset: 0,
                      opacity: l.opacity,
                      pointerEvents: 'none',
                    }}
                  >
                    {l.view === 'timeaxis' && (
                      <MonitorView data={views.monitor} news={views.news} focus={monitorFocus(l.focus)} progress={l.progress} />
                    )}
                    {l.view === 'yidong' && (
                      <ReviewView
                        data={views.review}
                        focus={reviewFocus(l.focus)}
                        moversReview={views.moversReview}
                        progress={l.progress}
                      />
                    )}
                    {l.view === 'jinji' && (
                      <JinjiView data={views.jinji} focus={jinjiFocus(l.focus)} progress={l.progress} />
                    )}
                  </div>
                ))}
              </div>
            </div>
          </main>
        </div>
      </div>
    </div>
  );
}
