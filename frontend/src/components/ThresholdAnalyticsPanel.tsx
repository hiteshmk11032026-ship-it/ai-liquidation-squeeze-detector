import React, { useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Check,
  Database,
  Play,
  ShieldCheck,
  Sliders,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { ThresholdConfigResponse, ThresholdOptimizationReport } from '../types';
import { formatShortDateTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface ThresholdAnalyticsPanelProps {
  report: ThresholdOptimizationReport | null;
  thresholdConfig: ThresholdConfigResponse | null;
  optimizing: boolean;
  approving: boolean;
  onRunOptimization: () => void;
  onApproveThreshold: (threshold: number) => void;
}

export const ThresholdAnalyticsPanel: React.FC<ThresholdAnalyticsPanelProps> = ({
  report,
  thresholdConfig,
  optimizing,
  approving,
  onRunOptimization,
  onApproveThreshold,
}) => {
  const [confirmOpen, setConfirmOpen] = useState(false);

  const approved = thresholdConfig?.approved_threshold ?? report?.current_approved_threshold ?? 65;
  const recommended = report?.recommended_threshold ?? null;
  const dist = report?.distribution;
  const wf = report?.walk_forward;
  const thresholdRows = report?.threshold_results ?? [];

  const comparisonChartData = thresholdRows.map((r) => ({
    threshold: `${r.threshold}`,
    precisionPct: r.precision !== null ? Number((r.precision * 100).toFixed(1)) : null,
    fprPct: r.false_positive_rate !== null ? Number((r.false_positive_rate * 100).toFixed(1)) : null,
    signals: r.total_qualifying_signals,
    robustness: r.composite_robustness_score,
  }));

  return (
    <section id="threshold-analytics" className="terminal-card p-4 lg:p-5">
      {/* Section Header */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-3">
        <div className="flex items-center gap-2">
          <Sliders className="h-4 w-4 text-[#00f5d4]" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-100">
              Historical Signal Strength Analytics &amp; Adaptive Threshold Optimizer
            </h3>
            <p className="text-[10px] text-slate-400">
              Chronological Event-Based Backtesting (50–95) • Walk-Forward Validation • Explicit User Approval Required
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={optimizing}
            onClick={onRunOptimization}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#00d4ff]/40 bg-[#00d4ff]/15 px-3 py-1.5 text-xs font-semibold text-[#00f5d4] transition hover:bg-[#00d4ff]/25 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {optimizing ? 'Running Optimizer...' : 'Run Adaptive Optimizer'}
          </button>
          <StatusBadge
            status={report?.status === 'READY' ? 'LIVE' : 'DELAYED'}
            labelOverride={report?.status || 'LOADING'}
            compact
          />
        </div>
      </div>

      {/* Insufficient Historical Data / Sample-Size Warning */}
      {(report?.sample_size_warning || report?.status === 'INSUFFICIENT_HISTORICAL_DATA') && (
        <div className="mb-4 flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <div className="font-bold">
              {report?.status === 'INSUFFICIENT_HISTORICAL_DATA'
                ? 'INSUFFICIENT HISTORICAL DATA'
                : 'Historical Sample Coverage Notice'}
            </div>
            <div className="mt-0.5 text-[11px] text-amber-100/90">
              {report?.sample_size_warning || report?.recommendation_explanation}
            </div>
          </div>
        </div>
      )}

      {/* Top Adaptive Threshold Control Strip */}
      <div className="mb-4 grid grid-cols-1 gap-3 lg:grid-cols-12">
        <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/5 p-3.5 lg:col-span-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
            Current Approved Threshold
          </div>
          <div className="mt-1 font-mono-num text-2xl font-extrabold text-slate-50">
            {approved.toFixed(0)}
            <span className="text-xs font-normal text-slate-400"> / 100</span>
          </div>
          <div className="mt-1 text-[10px] text-slate-400">
            Active live validation floor (never changed automatically)
          </div>
        </div>

        <div className="rounded-xl border border-violet-500/30 bg-violet-500/5 p-3.5 lg:col-span-5">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-violet-300">
              Optimizer Recommended Threshold
            </span>
            {report?.pending_user_approval && recommended !== null && (
              <span className="rounded border border-amber-400/40 bg-amber-500/15 px-1.5 py-0.5 text-[9px] font-bold text-amber-300">
                PENDING USER APPROVAL
              </span>
            )}
          </div>
          <div className="mt-1 flex flex-wrap items-baseline justify-between gap-2">
            <div className="font-mono-num text-2xl font-extrabold text-violet-200">
              {recommended !== null ? `${recommended.toFixed(0)} / 100` : 'NO RELIABLE TARGET'}
            </div>
            {recommended !== null && recommended !== approved && (
              <div>
                {!confirmOpen ? (
                  <button
                    type="button"
                    disabled={approving}
                    onClick={() => setConfirmOpen(true)}
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/45 bg-emerald-500/20 px-2.5 py-1 text-[11px] font-bold text-emerald-200 hover:bg-emerald-500/30"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" /> Approve {recommended.toFixed(0)}
                  </button>
                ) : (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={approving}
                      onClick={() => {
                        onApproveThreshold(recommended);
                        setConfirmOpen(false);
                      }}
                      className="inline-flex items-center gap-1 rounded bg-emerald-500 px-2 py-1 text-[10px] font-bold text-slate-950"
                    >
                      <Check className="h-3 w-3" /> Confirm {recommended.toFixed(0)}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmOpen(false)}
                      className="rounded border border-slate-700 px-2 py-1 text-[10px] text-slate-300"
                    >
                      Cancel
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
          <p className="mt-1.5 text-[10px] leading-relaxed text-slate-300">
            {report?.recommendation_explanation ||
              'Collect 6/6 events to run walk-forward out-of-sample discovery.'}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-[#0b0f17]/80 p-3.5 lg:col-span-4">
          <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            <span>Walk-Forward OOS Validation</span>
            <span className="font-mono-num text-cyan-300">{wf?.status || 'INSUFFICIENT_DATA'}</span>
          </div>
          <div className="mt-2 grid grid-cols-3 gap-2 font-mono-num text-[11px]">
            <div>
              <div className="text-[9px] text-slate-500">Train / Val / Test</div>
              <div className="text-slate-100">
                {wf?.train_count ?? 0}/{wf?.validation_count ?? 0}/{wf?.test_count ?? 0}
              </div>
            </div>
            <div>
              <div className="text-[9px] text-slate-500">OOS Precision / FPR</div>
              <div className="text-emerald-300">
                {wf?.out_of_sample_precision !== null && wf?.out_of_sample_precision !== undefined
                  ? `${(wf.out_of_sample_precision * 100).toFixed(0)}%`
                  : '—'}{' '}
                /{' '}
                <span className="text-amber-300">
                  {wf?.out_of_sample_fpr !== null && wf?.out_of_sample_fpr !== undefined
                    ? `${(wf.out_of_sample_fpr * 100).toFixed(0)}%`
                    : '—'}
                </span>
              </div>
            </div>
            <div>
              <div className="text-[9px] text-slate-500">Overfit Risk</div>
              <div className="text-slate-200">{wf?.overfitting_risk || 'UNKNOWN'}</div>
            </div>
          </div>
          <div className="mt-2 flex items-center justify-between text-[10px] text-slate-500">
            <span>
              No Look-Ahead: {wf?.no_lookahead_verified !== false ? 'VERIFIED' : 'CHECK'}
            </span>
            <span>Last Run: {formatShortDateTime(report?.optimization_timestamp)}</span>
          </div>
        </div>
      </div>

      {/* Historical 6/6 Distribution Metrics */}
      <div className="mb-4 rounded-xl border border-slate-800 bg-[#0b0f17]/70 p-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <span className="flex items-center gap-1.5 font-bold uppercase tracking-wider text-slate-200">
            <Database className="h-3.5 w-3.5 text-[#00d4ff]" />
            Historical 6/6 Score Distribution ({dist?.total_qualifying_events ?? 0} Events,{' '}
            {dist?.evaluated_outcomes_count ?? 0} Evaluated)
          </span>
          <span className="text-[10px] text-slate-400">{dist?.coverage_note}</span>
        </div>

        <div className="grid grid-cols-3 gap-2 font-mono-num text-[11px] sm:grid-cols-5 lg:grid-cols-9">
          {[
            ['Min', dist?.min_strength],
            ['P10', dist?.p10],
            ['P25', dist?.p25],
            ['Median (P50)', dist?.median_strength],
            ['Average', dist?.avg_strength],
            ['P75', dist?.p75],
            ['P90', dist?.p90],
            ['Max', dist?.max_strength],
            ['Total 6/6', dist?.total_qualifying_events],
          ].map(([lbl, val]) => (
            <div key={String(lbl)} className="rounded border border-slate-800/80 bg-[#111827]/70 px-2.5 py-1.5">
              <div className="text-[9px] uppercase text-slate-500">{lbl}</div>
              <div className="font-bold text-slate-100">
                {val !== null && val !== undefined ? Number(val).toFixed(lbl === 'Total 6/6' ? 0 : 1) : '—'}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Charts: Histogram Distribution + Threshold Comparison Chart */}
      <div className="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800/80 bg-[#0b0f17]/75 p-3.5">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase text-slate-200">
            <BarChart3 className="h-3.5 w-3.5 text-violet-400" />
            6/6 Signal Strength Distribution Histogram
          </div>
          <div className="h-[190px] w-full">
            {(dist?.total_qualifying_events ?? 0) === 0 ? (
              <div className="flex h-full items-center justify-center rounded border border-slate-800 text-xs text-slate-500">
                No historical 6/6 occurrences recorded yet to plot distribution.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={dist?.histogram ?? []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" />
                  <XAxis dataKey="bucket" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                  <YAxis tick={{ fill: '#64748b', fontSize: 10 }} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: 'rgba(139,92,246,0.35)',
                      fontSize: 11,
                    }}
                  />
                  <Bar dataKey="count" name="6/6 Events" fill="#8b5cf6" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-[#0b0f17]/75 p-3.5">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase text-slate-200">
            <Sliders className="h-3.5 w-3.5 text-[#00f5d4]" />
            Candidate Threshold Comparison (Precision % vs FPR % across 50–95)
          </div>
          <div className="h-[190px] w-full">
            {(dist?.evaluated_outcomes_count ?? 0) === 0 ? (
              <div className="flex h-full items-center justify-center rounded border border-slate-800 text-xs text-slate-500">
                Requires evaluated forward price outcomes (+60m) to compare threshold precision/FPR.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={comparisonChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" />
                  <XAxis dataKey="threshold" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                  <YAxis tick={{ fill: '#64748b', fontSize: 10 }} domain={[0, 100]} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: 'rgba(0,212,255,0.35)',
                      fontSize: 11,
                    }}
                  />
                  <Bar dataKey="precisionPct" name="Precision %" fill="#10b981" radius={[3, 3, 0, 0]} />
                  <Line type="monotone" dataKey="fprPct" name="False Positive %" stroke="#f59e0b" strokeWidth={2} />
                </ComposedChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      {/* Backtesting Candidate Table + Threshold Change History */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <div className="overflow-x-auto rounded-lg border border-slate-800/80 xl:col-span-8">
          <table className="w-full min-w-[680px] text-left text-[11px]">
            <thead className="bg-[#111827] text-[10px] uppercase text-slate-400">
              <tr>
                <th className="px-2.5 py-2">Thr</th>
                <th className="px-2.5 py-2 text-right">Signals</th>
                <th className="px-2.5 py-2 text-right">Win / Loss</th>
                <th className="px-2.5 py-2 text-right">Precision</th>
                <th className="px-2.5 py-2 text-right">FPR</th>
                <th className="px-2.5 py-2 text-right">Missed</th>
                <th className="px-2.5 py-2 text-right">Avg MFE / MAE</th>
                <th className="px-2.5 py-2 text-right">Robustness</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono-num">
              {thresholdRows.map((row) => {
                const isRec = recommended !== null && Number(recommended) === row.threshold;
                const isCurr = Number(approved) === row.threshold;
                return (
                  <tr
                    key={row.threshold}
                    className={isRec ? 'bg-violet-500/10' : isCurr ? 'bg-[#00d4ff]/5' : 'hover:bg-slate-800/30'}
                  >
                    <td className="px-2.5 py-1.5 font-bold text-slate-100">
                      ≥{row.threshold}
                      {isCurr && (
                        <span className="ml-1 rounded bg-emerald-500/20 px-1 text-[9px] text-emerald-300">
                          ACTIVE
                        </span>
                      )}
                      {isRec && (
                        <span className="ml-1 rounded bg-violet-500/25 px-1 text-[9px] text-violet-200">
                          REC
                        </span>
                      )}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-slate-300">
                      {row.total_qualifying_signals} ({row.evaluated_signals} eval)
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-slate-300">
                      {row.successful_outcomes} / {row.unsuccessful_outcomes}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-emerald-300">
                      {row.precision !== null ? `${(row.precision * 100).toFixed(1)}%` : '—'}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-amber-300">
                      {row.false_positive_rate !== null
                        ? `${(row.false_positive_rate * 100).toFixed(1)}%`
                        : '—'}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-slate-400">
                      {row.missed_qualifying_opportunities}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-slate-300">
                      {row.avg_mfe_pct !== null ? `+${row.avg_mfe_pct.toFixed(2)}%` : '—'} /{' '}
                      {row.avg_mae_pct !== null ? `${row.avg_mae_pct.toFixed(2)}%` : '—'}
                    </td>
                    <td className="px-2.5 py-1.5 text-right font-bold text-cyan-300">
                      {row.composite_robustness_score !== null
                        ? row.composite_robustness_score.toFixed(1)
                        : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Threshold Approval Audit History */}
        <div className="rounded-lg border border-slate-800/80 bg-[#0b0f17]/75 p-3 xl:col-span-4">
          <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-300">
            Threshold Approval History
          </div>
          {!thresholdConfig?.history || thresholdConfig.history.length === 0 ? (
            <div className="py-6 text-center text-[11px] text-slate-500">
              Retaining initial baseline threshold 65/100. No manual approvals applied yet.
            </div>
          ) : (
            <div className="max-h-[200px] space-y-1.5 overflow-y-auto text-[10px]">
              {thresholdConfig.history.map((h) => (
                <div
                  key={h.id}
                  className="rounded border border-slate-800 bg-[#111827]/70 px-2.5 py-1.5"
                >
                  <div className="flex items-center justify-between font-mono-num">
                    <span className="font-bold text-emerald-300">
                      {h.previous_threshold.toFixed(0)} → {h.new_threshold.toFixed(0)}
                    </span>
                    <span className="text-slate-400">{formatShortDateTime(h.timestamp)}</span>
                  </div>
                  <div className="mt-0.5 text-slate-400">
                    {h.approval_status} by {h.approved_by} ({h.backtest_version || 'v1'})
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="mt-2.5 border-t border-slate-800 pt-2 text-[9px] text-slate-500">
            {report?.causation_disclaimer}
          </div>
        </div>
      </div>
    </section>
  );
};

export default ThresholdAnalyticsPanel;
