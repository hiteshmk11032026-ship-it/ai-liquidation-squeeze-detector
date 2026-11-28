import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  History,
  Layers,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sliders,
} from 'lucide-react';
import type {
  FullConfigStateResponse,
  FullOptimizationReport,
  LiveSqueezeParameters,
} from '../types';
import { parseUtcDate } from '../charts/chartUtils';

interface OptimizationCenterProps {
  report: FullOptimizationReport | null;
  configState: FullConfigStateResponse | null;
  reconstructing: boolean;
  backfilling?: boolean;
  optimizing: boolean;
  approving: boolean;
  rollingBack: boolean;
  actionFeedback?: { type: 'success' | 'error'; text: string } | null;
  onReconstruct: () => void;
  onBackfillOutcomes?: (dryRun: boolean) => void;
  onRunOptimization: () => void;
  onApproveConfig: (
    params: LiveSqueezeParameters,
    rationale: string,
    metadata?: {
      optimization_version?: string;
      backtest_summary?: Record<string, unknown>;
      validation_summary?: Record<string, unknown>;
    }
  ) => void;
  onRollback: (targetVersionTag?: string) => void;
}

const fmtPct = (v: number | null | undefined, digits = 1): string =>
  v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`;

const fmtSignedPct = (v: number | null | undefined, digits = 2): string =>
  v === null || v === undefined ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(digits)}%`;

const fmtUtcShort = (iso: string | null | undefined): string => {
  if (!iso) return 'Never';
  const d = parseUtcDate(iso);
  return !d ? String(iso) : d.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
};

const statusBadgeClass = (status: string): string => {
  switch (status) {
    case 'COMPLETED':
    case 'READY_FOR_APPROVAL':
    case 'READY':
    case 'OPTIMIZED':
    case 'APPROVED':
    case 'EVALUATED':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300';
    case 'NO_CHANGE_NEEDED':
    case 'RETAIN_CURRENT':
    case 'RETAINED_BASELINE':
    case 'BASELINE':
      return 'border-cyan-500/40 bg-cyan-500/10 text-cyan-300';
    case 'REJECTED_UNRELIABLE':
    case 'ROLLED_BACK':
    case 'INVALID_TIMESTAMP':
    case 'INVALID_ENTRY_PRICE':
    case 'INSUFFICIENT_CANDLE_COVERAGE':
    case 'GATE_BLOCKED_OOS_UNRELIABLE':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-300';
    default:
      return 'border-amber-500/40 bg-amber-500/10 text-amber-300';
  }
};

export const OptimizationCenter: React.FC<OptimizationCenterProps> = ({
  report,
  configState,
  reconstructing,
  backfilling = false,
  optimizing,
  approving,
  rollingBack,
  actionFeedback,
  onReconstruct,
  onBackfillOutcomes,
  onRunOptimization,
  onApproveConfig,
  onRollback,
}) => {
  const [activeTabIdx, setActiveTabIdx] = useState(0);
  const [showCompleteDiag, setShowCompleteDiag] = useState(true);

  const analyses = report?.condition_analyses ?? [];
  useEffect(() => {
    if (activeTabIdx >= analyses.length && analyses.length > 0) {
      setActiveTabIdx(0);
    }
  }, [activeTabIdx, analyses.length]);

  const activeCond = analyses[activeTabIdx] ?? null;
  const audit = report?.data_audit;
  const versions = configState?.versions ?? [];
  const activeVersionTag = configState?.active_version_tag ?? 'baseline-v1.0';
  const priorVersion = versions.find((v) => !v.is_active);
  const canApprove = Boolean(
    report?.pending_user_approval &&
      report?.recommended_parameters &&
      report.status === 'READY_FOR_APPROVAL'
  );

  const coverageBars = audit
    ? [
        { label: 'Funding Rate', pct: audit.funding_coverage_pct },
        { label: 'Price Move', pct: audit.price_coverage_pct },
        { label: 'Volume Spike', pct: audit.volume_coverage_pct },
        { label: 'Open Interest', pct: audit.oi_coverage_pct },
        { label: 'Order Book', pct: audit.orderbook_coverage_pct },
        { label: 'Short Liq', pct: audit.liquidation_coverage_pct },
      ]
    : [];

  return (
    <section
      id="parameter-optimization"
      className="scroll-mt-24 rounded-xl border border-slate-800/80 bg-[#111827] p-5 shadow-lg shadow-black/25 space-y-5"
    >
      {/* Header + Controls */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800/70 pb-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <Cpu className="h-5 w-5 text-[#00d4ff]" />
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-100">
              Advanced Parameter Optimization Center
            </h2>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusBadgeClass(
                report?.status ?? 'PENDING'
              )}`}
            >
              {report?.status ?? 'NOT RUN'}
            </span>
            <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 font-mono-num text-[11px] text-cyan-300">
              Live Config: {activeVersionTag}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Independent 8-phase historical optimizer for all 6 mandatory Short-Squeeze condition
            thresholds, Signal Strength component weights (sum = 1.00), and downstream minimum
            confirmation threshold. Recommendations never auto-apply without explicit approval.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={reconstructing || optimizing || backfilling}
            onClick={onReconstruct}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-1.5 text-xs font-semibold text-slate-200 transition hover:border-cyan-500/50 hover:text-cyan-200 disabled:opacity-50"
          >
            <Database className={`h-3.5 w-3.5 ${reconstructing ? 'animate-pulse text-cyan-300' : ''}`} />
            {reconstructing ? 'Reconstructing Bars…' : 'Reconstruct Public Bars'}
          </button>

          {onBackfillOutcomes && (
            <>
              <button
                type="button"
                disabled={backfilling || optimizing}
                onClick={() => onBackfillOutcomes(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/90 px-2.5 py-1.5 text-xs font-semibold text-slate-300 transition hover:border-amber-500/50 hover:text-amber-200 disabled:opacity-50"
              >
                Dry-Run Backfill
              </button>
              <button
                type="button"
                disabled={backfilling || optimizing}
                onClick={() => onBackfillOutcomes(false)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/20 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${backfilling ? 'animate-spin' : ''}`} />
                {backfilling ? 'Backfilling 60m…' : 'Backfill 60m Outcomes'}
              </button>
            </>
          )}

          <button
            type="button"
            disabled={optimizing || report?.is_running}
            onClick={onRunOptimization}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-50"
          >
            {optimizing || report?.is_running ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            {optimizing || report?.is_running ? 'Optimizing Phases 1–8…' : 'Run Full Optimization'}
          </button>

          {canApprove && report?.recommended_parameters && (
            <button
              type="button"
              disabled={approving}
              onClick={() => {
                const topJ = report.joint_results[0];
                const wf = report.threshold_report?.walk_forward;
                onApproveConfig(
                  report.recommended_parameters!,
                  `Explicit user approval (${report.optimization_version}): OOS verified across ${
                    report.data_audit.complete_all_6_conditions_count
                  } 6/6 setups.`,
                  {
                    optimization_version: report.optimization_version,
                    backtest_summary: topJ
                      ? {
                          evaluated_events: topJ.evaluated_events,
                          precision: topJ.precision,
                          false_positive_rate: topJ.false_positive_rate,
                          avg_mfe_pct: topJ.avg_mfe_pct,
                          avg_mae_pct: topJ.avg_mae_pct,
                        }
                      : undefined,
                    validation_summary: wf
                      ? {
                          status: wf.status,
                          train_count: wf.train_count,
                          validation_count: wf.validation_count,
                          test_count: wf.test_count,
                          out_of_sample_precision: wf.out_of_sample_precision,
                          out_of_sample_fpr: wf.out_of_sample_fpr,
                          overfitting_risk: wf.overfitting_risk,
                        }
                      : undefined,
                  }
                );
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/50 bg-emerald-500/20 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/30 disabled:opacity-50"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              {approving ? 'Applying…' : 'Approve & Apply Config'}
            </button>
          )}

          {priorVersion && (
            <button
              type="button"
              disabled={rollingBack}
              onClick={() => onRollback(priorVersion.version_tag)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/20 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {rollingBack ? 'Rolling Back…' : `Rollback (${priorVersion.version_tag})`}
            </button>
          )}
        </div>
      </div>

      {/* Action Feedback */}
      {actionFeedback && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-3.5 py-2 text-xs ${
            actionFeedback.type === 'error'
              ? 'border-rose-500/40 bg-rose-500/10 text-rose-200'
              : 'border-cyan-500/40 bg-cyan-500/10 text-cyan-200'
          }`}
        >
          {actionFeedback.type === 'error' ? (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          )}
          <span>{actionFeedback.text}</span>
        </div>
      )}

      {/* Reliability Note */}
      {report?.reliability_note && (
        <div
          className={`flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-xs ${
            report.status === 'REJECTED_UNRELIABLE'
              ? 'border-rose-500/30 bg-rose-500/10 text-rose-200'
              : report.status === 'READY_FOR_APPROVAL'
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                : 'border-amber-500/30 bg-amber-500/10 text-amber-200'
          }`}
        >
          {report.status === 'REJECTED_UNRELIABLE' ? (
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          ) : report.status === 'READY_FOR_APPROVAL' ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <div>{report.reliability_note}</div>
        </div>
      )}

      {/* 8-Phase Progress Pipeline */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 xl:grid-cols-8">
        {(report?.stages ?? []).map((st) => (
          <div
            key={st.phase}
            className="rounded-lg border border-slate-800 bg-[#0d1322] p-2.5 space-y-1"
          >
            <div className="flex items-center justify-between gap-1">
              <span className="font-mono-num text-[10px] font-bold text-slate-400">
                PHASE {st.phase}
              </span>
              <span
                className={`rounded px-1.5 py-0.5 text-[9px] font-semibold border ${statusBadgeClass(
                  st.status
                )}`}
              >
                {st.status === 'COMPLETED'
                  ? 'DONE'
                  : st.status === 'SKIPPED_INSUFFICIENT_DATA'
                    ? 'SKIPPED'
                    : st.status === 'REJECTED_UNRELIABLE'
                      ? 'REJECTED'
                      : st.status}
              </span>
            </div>
            <div className="text-[11px] font-semibold text-slate-200 leading-tight">{st.name}</div>
            <div className="text-[10px] text-slate-400 leading-snug line-clamp-2" title={st.detail}>
              {st.detail || 'Pending'}
            </div>
          </div>
        ))}
      </div>

      {/* Historical Coverage Audit + 60m Backfill Diagnostics + Honest Limitations */}
      {audit && (
        <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-200">
              <Layers className="h-4 w-4 text-cyan-400" />
              Historical Dataset Coverage &amp; 60m Outcome Backfill Audit
            </div>
            <div className="flex flex-wrap items-center gap-3 font-mono-num text-[11px] text-slate-300">
              <span>Last Eval: {fmtUtcShort(audit.last_successful_evaluation_at)}</span>
              <span className="text-cyan-300">
                Backfill Progress: {(audit.backfill_progress_pct ?? 0).toFixed(1)}%
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 font-mono-num text-[11px] sm:grid-cols-4 lg:grid-cols-8">
            {[
              ['Total Obs', audit.total_observations, 'text-slate-100'],
              ['60m Forward Cov', audit.observations_with_60m_coverage_count ?? audit.evaluated_outcomes_count, 'text-cyan-300'],
              ['Complete 6/6', audit.complete_all_6_conditions_count, 'text-emerald-300'],
              ['6/6 Evaluated', audit.complete_6_evaluated_count ?? 0, 'text-emerald-300'],
              ['6/6 Awaiting 60m', audit.complete_6_pending_forward_count ?? 0, 'text-amber-300'],
              ['Excl. Invalid TS', audit.excluded_invalid_timestamp_count ?? 0, 'text-rose-300'],
              ['Excl. Insuff Cov', audit.excluded_insufficient_coverage_count ?? 0, 'text-rose-300'],
              ['Live / Reconst', `${audit.live_collector_observations}/${audit.reconstructed_bar_observations}`, 'text-slate-300'],
            ].map(([label, val, cls]) => (
              <div key={String(label)} className="rounded border border-slate-800 bg-[#111827] px-2.5 py-1.5">
                <div className="text-[9px] uppercase text-slate-400">{label}</div>
                <div className={`font-semibold ${cls}`}>{val}</div>
              </div>
            ))}
          </div>

          <div className="space-y-1">
            <div className="flex items-center justify-between text-[10px] font-mono-num text-slate-400">
              <span>Overall Historical 60m Outcome Backfill Progress</span>
              <span>
                {audit.observations_with_60m_coverage_count ?? audit.evaluated_outcomes_count}/{audit.total_observations} (
                {(audit.backfill_progress_pct ?? 0).toFixed(1)}%)
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-cyan-400 transition-all"
                style={{ width: `${Math.min(100, Math.max(0, audit.backfill_progress_pct ?? 0))}%` }}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {coverageBars.map((b) => (
              <div key={b.label} className="space-y-1">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-slate-300">{b.label}</span>
                  <span className="font-mono-num font-semibold text-slate-200">
                    {b.pct.toFixed(1)}%
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full transition-all ${
                      b.pct >= 75
                        ? 'bg-emerald-400'
                        : b.pct >= 25
                          ? 'bg-amber-400'
                          : 'bg-rose-400'
                    }`}
                    style={{ width: `${Math.min(100, Math.max(0, b.pct))}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {audit.missing_data_limitations.length > 0 && (
            <div className="rounded border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-[11px] text-amber-200/90 space-y-1">
              {audit.missing_data_limitations.map((lim, idx) => (
                <div key={idx}>• {lim}</div>
              ))}
            </div>
          )}

          {(report?.complete_observations_diagnostics?.length ?? 0) > 0 && (
            <div className="pt-2 border-t border-slate-800/70 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-200">
                  Complete 6-Feed Observation Diagnostics &amp; NULL Explanations (
                  {report!.complete_observations_diagnostics!.length})
                </span>
                <button
                  type="button"
                  onClick={() => setShowCompleteDiag((v) => !v)}
                  className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-300 hover:text-cyan-200"
                >
                  {showCompleteDiag ? 'Hide Details' : 'Show Details'}
                </button>
              </div>
              {showCompleteDiag && (
                <div className="overflow-x-auto rounded border border-slate-800">
                  <table className="w-full text-left text-[11px] font-mono-num">
                    <thead className="bg-[#111827] text-[10px] uppercase text-slate-400">
                      <tr>
                        <th className="px-2.5 py-1.5">ID</th>
                        <th className="px-2.5 py-1.5">Symbol</th>
                        <th className="px-2.5 py-1.5">Origin</th>
                        <th className="px-2.5 py-1.5">Effective Eval UTC</th>
                        <th className="px-2.5 py-1.5">Entry Px</th>
                        <th className="px-2.5 py-1.5">Status</th>
                        <th className="px-2.5 py-1.5">15m / 30m / 60m</th>
                        <th className="px-2.5 py-1.5">MFE / MAE</th>
                        <th className="px-2.5 py-1.5">Diagnostic Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {report!.complete_observations_diagnostics!.map((d) => (
                        <tr key={d.id} className="hover:bg-slate-900/40">
                          <td className="px-2.5 py-1.5 text-slate-400">#{d.id}</td>
                          <td className="px-2.5 py-1.5 font-semibold text-slate-200">{d.symbol}</td>
                          <td className="px-2.5 py-1.5 text-slate-400">{d.origin === 'HIST_RECONSTRUCTED' ? 'HIST 15m' : 'LIVE'}</td>
                          <td className="px-2.5 py-1.5 text-slate-300">{fmtUtcShort(d.effective_eval_timestamp)}</td>
                          <td className="px-2.5 py-1.5 text-slate-200">{d.price}</td>
                          <td className="px-2.5 py-1.5">
                            <span className={`rounded border px-1.5 py-0.5 text-[9px] font-semibold ${statusBadgeClass(d.eval_status)}`}>
                              {d.eval_status}
                            </span>
                          </td>
                          <td className="px-2.5 py-1.5">
                            {fmtSignedPct(d.outcome_15m_pct)} / {fmtSignedPct(d.outcome_30m_pct)} /{' '}
                            <span className={d.outcome_60m_pct !== null ? 'font-bold text-cyan-300' : 'text-amber-300'}>
                              {fmtSignedPct(d.outcome_60m_pct)}
                            </span>
                          </td>
                          <td className="px-2.5 py-1.5">
                            {fmtSignedPct(d.mfe_pct)} / {fmtSignedPct(d.mae_pct)}
                          </td>
                          <td className="px-2.5 py-1.5 font-sans text-[10px] text-slate-400 max-w-sm">
                            {d.diagnostic_reason}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Full Current vs Research Candidate vs Approved Recommended Comparison Table */}
      {(report?.parameter_comparison?.length ?? 0) > 0 && (
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-200">
            <Sliders className="h-4 w-4 text-cyan-400" />
            Current Live vs Historical Research Candidate vs Approved Configuration
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-[#0d1322] text-[10px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-3 py-2">Parameter</th>
                  <th className="px-3 py-2">Current Live Value</th>
                  <th className="px-3 py-2">Best Historical Research Candidate</th>
                  <th className="px-3 py-2">Approved Recommended Value</th>
                  <th className="px-3 py-2">Approval Status</th>
                  <th className="px-3 py-2">Samples</th>
                  <th className="px-3 py-2">OOS Prec / FPR</th>
                  <th className="px-3 py-2">Limitations / Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono-num">
                {report!.parameter_comparison.map((row) => (
                  <tr key={row.parameter} className="hover:bg-slate-900/40">
                    <td className="px-3 py-2 font-sans font-semibold text-slate-200">
                      {row.parameter}
                    </td>
                    <td className="px-3 py-2 text-slate-300">{row.current_value}</td>
                    <td className="px-3 py-2 text-amber-300 font-semibold">
                      {row.research_candidate_value ?? row.recommended_value}
                    </td>
                    <td className="px-3 py-2 text-cyan-300 font-semibold">
                      {row.approved_recommended_value ?? row.recommended_value}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] font-semibold ${statusBadgeClass(
                          row.approval_status ?? 'RETAINED_BASELINE'
                        )}`}
                      >
                        {row.approval_status ?? 'RETAINED_BASELINE'}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-300">{row.events_evaluated}</td>
                    <td className="px-3 py-2">
                      <span className="text-emerald-300">{fmtPct(row.oos_precision)}</span> /{' '}
                      <span className="text-rose-300">{fmtPct(row.false_positive_rate)}</span>
                    </td>
                    <td className="px-3 py-2 font-sans text-[11px] text-slate-400 max-w-xs">
                      {row.limitations}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Phase 3 Interactive 6-Condition Individual Sweep Explorer */}
      {analyses.length > 0 && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Phase 3 — Individual 6-Condition Threshold Sweep
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {analyses.map((ana, idx) => (
                <button
                  key={ana.condition_name}
                  type="button"
                  onClick={() => setActiveTabIdx(idx)}
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition ${
                    idx === activeTabIdx
                      ? 'border-cyan-500/50 bg-cyan-500/20 text-cyan-200'
                      : 'border-slate-800 bg-[#0d1322] text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {ana.display_name}
                </button>
              ))}
            </div>
          </div>

          {activeCond && (
            <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-3.5 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-100">{activeCond.display_name}</span>
                  <span
                    className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${statusBadgeClass(
                      activeCond.status
                    )}`}
                  >
                    {activeCond.status}
                  </span>
                  <span className="text-slate-400">
                    Diagnosis:{' '}
                    <strong className="text-amber-300">{activeCond.is_too_strict_or_loose}</strong>
                  </span>
                </div>
                <div className="font-mono-num text-[11px] text-slate-300">
                  Current: {activeCond.current_value} | Best: {activeCond.recommended_value ?? '—'}
                </div>
              </div>
              <p className="text-[11px] text-slate-400">{activeCond.rationale}</p>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px] font-mono-num">
                  <thead className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
                    <tr>
                      <th className="px-2.5 py-1.5">Candidate</th>
                      <th className="px-2.5 py-1.5">Triggered</th>
                      <th className="px-2.5 py-1.5">Dedup Setups</th>
                      <th className="px-2.5 py-1.5">Wins</th>
                      <th className="px-2.5 py-1.5">Precision</th>
                      <th className="px-2.5 py-1.5">FPR</th>
                      <th className="px-2.5 py-1.5">Missed Wins</th>
                      <th className="px-2.5 py-1.5">Freq %</th>
                      <th className="px-2.5 py-1.5">Avg MFE / MAE</th>
                      <th className="px-2.5 py-1.5">Robustness</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/50">
                    {activeCond.candidates_tested.map((c) => {
                      const isRec = activeCond.recommended_value === c.candidate_label;
                      return (
                        <tr
                          key={c.candidate_label}
                          className={isRec ? 'bg-emerald-500/10 text-emerald-200' : 'text-slate-300'}
                        >
                          <td className="px-2.5 py-1.5 font-semibold">{c.candidate_label}</td>
                          <td className="px-2.5 py-1.5">{c.triggered_count}</td>
                          <td className="px-2.5 py-1.5">{c.evaluated_count}</td>
                          <td className="px-2.5 py-1.5">{c.successful_outcomes}</td>
                          <td className="px-2.5 py-1.5">{fmtPct(c.precision)}</td>
                          <td className="px-2.5 py-1.5">{fmtPct(c.false_positive_rate)}</td>
                          <td className="px-2.5 py-1.5">{c.missed_opportunities}</td>
                          <td className="px-2.5 py-1.5">{c.signal_frequency_pct.toFixed(1)}%</td>
                          <td className="px-2.5 py-1.5">
                            {fmtSignedPct(c.avg_mfe_pct)} / {fmtSignedPct(c.avg_mae_pct)}
                          </td>
                          <td className="px-2.5 py-1.5 font-bold">
                            {c.robustness_score?.toFixed(1) ?? '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Phase 4 Joint Results + Phase 5 Weight Schemes */}
      {((report?.joint_results?.length ?? 0) > 0 ||
        (report?.weight_scheme_results?.length ?? 0) > 0) && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          {(report?.joint_results?.length ?? 0) > 0 && (
            <div
              className={`${
                (report?.weight_scheme_results?.length ?? 0) > 0 ? 'xl:col-span-7' : 'xl:col-span-12'
              } space-y-2`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Phase 4 — Top Joint Parameter Combinations
                </h3>
                {report?.observable_substudy_note && (
                  <span className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                    4-Observable Research Sub-Study (Live 6/6 Still Accumulating)
                  </span>
                )}
              </div>
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-[11px] font-mono-num">
                  <thead className="bg-[#0d1322] text-[10px] uppercase text-slate-400">
                    <tr>
                      <th className="px-2.5 py-1.5">#</th>
                      <th className="px-2.5 py-1.5">Funding</th>
                      <th className="px-2.5 py-1.5">Price</th>
                      <th className="px-2.5 py-1.5">Vol</th>
                      <th className="px-2.5 py-1.5">OI</th>
                      <th className="px-2.5 py-1.5">Setups</th>
                      <th className="px-2.5 py-1.5">Full Prec</th>
                      <th className="px-2.5 py-1.5">OOS Prec / FPR</th>
                      <th className="px-2.5 py-1.5">MFE / MAE</th>
                      <th className="px-2.5 py-1.5">15m / 30m / 60m</th>
                      <th className="px-2.5 py-1.5">Score</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {report!.joint_results.slice(0, 6).map((jr) => {
                      const p = jr.params as Record<string, number | string>;
                      return (
                        <tr
                          key={jr.rank}
                          className={jr.rank === 1 ? 'bg-cyan-500/10 text-cyan-100' : 'text-slate-300'}
                        >
                          <td className="px-2.5 py-1.5 font-bold">{jr.rank}</td>
                          <td className="px-2.5 py-1.5">
                            {(Number(p.funding_threshold ?? 0) * 100).toFixed(3)}%
                          </td>
                          <td className="px-2.5 py-1.5">
                            +{Number(p.price_change_threshold_pct ?? 0).toFixed(1)}% ({p.price_timeframe})
                          </td>
                          <td className="px-2.5 py-1.5">{Number(p.volume_spike_threshold ?? 0).toFixed(2)}x</td>
                          <td className="px-2.5 py-1.5">
                            {p.oi_direction === 'NEGATIVE' ? '-' : '+'}
                            {Number(p.oi_change_threshold_pct ?? 0).toFixed(1)}%
                          </td>
                          <td className="px-2.5 py-1.5">{jr.evaluated_events}</td>
                          <td className="px-2.5 py-1.5">{fmtPct(jr.precision)}</td>
                          <td className="px-2.5 py-1.5">
                            <span className="text-emerald-300">{fmtPct(jr.oos_precision)}</span> /{' '}
                            <span className="text-rose-300">{fmtPct(jr.oos_fpr)}</span>
                          </td>
                          <td className="px-2.5 py-1.5">
                            {fmtSignedPct(jr.avg_mfe_pct)} / {fmtSignedPct(jr.avg_mae_pct)}
                          </td>
                          <td className="px-2.5 py-1.5 text-[10px]">
                            {fmtSignedPct(jr.avg_move_15m_pct)} / {fmtSignedPct(jr.avg_move_30m_pct)} /{' '}
                            {fmtSignedPct(jr.avg_move_60m_pct)}
                          </td>
                          <td className="px-2.5 py-1.5 font-bold">{jr.composite_score?.toFixed(1) ?? '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {(report?.weight_scheme_results?.length ?? 0) > 0 && (
            <div className="xl:col-span-5 space-y-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Phase 5 — Signal Strength Weight Optimization
              </h3>
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-[11px] font-mono-num">
                  <thead className="bg-[#0d1322] text-[10px] uppercase text-slate-400">
                    <tr>
                      <th className="px-2.5 py-1.5">Scheme</th>
                      <th className="px-2.5 py-1.5">Win Mean</th>
                      <th className="px-2.5 py-1.5">Loss Mean</th>
                      <th className="px-2.5 py-1.5">Sep</th>
                      <th className="px-2.5 py-1.5">Top Q Prec</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {report!.weight_scheme_results.map((ws) => (
                      <tr
                        key={ws.scheme_name}
                        className={ws.selected ? 'bg-emerald-500/10 text-emerald-200' : 'text-slate-300'}
                      >
                        <td className="px-2.5 py-1.5 font-sans font-semibold">
                          {ws.scheme_name} {ws.selected ? '★' : ''}
                        </td>
                        <td className="px-2.5 py-1.5">{ws.win_mean_strength?.toFixed(1) ?? '—'}</td>
                        <td className="px-2.5 py-1.5">{ws.loss_mean_strength?.toFixed(1) ?? '—'}</td>
                        <td className="px-2.5 py-1.5 font-bold">
                          {ws.strength_separation !== null
                            ? `${ws.strength_separation >= 0 ? '+' : ''}${ws.strength_separation.toFixed(1)}`
                            : '—'}
                        </td>
                        <td className="px-2.5 py-1.5">{fmtPct(ws.top_quartile_precision)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Phases 5, 6 & 7 Summary: Signal Strength Distribution, Weights & Walk-Forward Backtest */}
      {report && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Active vs Recommended Component Weights & Distribution */}
          <div className="lg:col-span-5 rounded-lg border border-slate-800 bg-[#0d1322] p-3.5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Signal Strength Formula &amp; Distribution
              </h3>
              <span className="font-mono-num text-[10px] text-cyan-300">
                Floor: {report.current_parameters.min_signal_strength.toFixed(0)} →{' '}
                {report.recommended_parameters
                  ? `${report.recommended_parameters.min_signal_strength.toFixed(0)}/100`
                  : `${report.current_parameters.min_signal_strength.toFixed(0)}/100 (retained)`}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2 font-mono-num text-[10px]">
              {[
                ['Funding Wt', report.current_parameters.weight_funding, report.recommended_parameters?.weight_funding],
                ['OI Wt', report.current_parameters.weight_oi, report.recommended_parameters?.weight_oi],
                ['Price Wt', report.current_parameters.weight_price, report.recommended_parameters?.weight_price],
                ['Volume Wt', report.current_parameters.weight_volume, report.recommended_parameters?.weight_volume],
                ['OrderBook Wt', report.current_parameters.weight_orderbook, report.recommended_parameters?.weight_orderbook],
                ['Short Liq Wt', report.current_parameters.weight_short_liq, report.recommended_parameters?.weight_short_liq],
              ].map(([lbl, curW, recW]) => (
                <div key={String(lbl)} className="rounded border border-slate-800 bg-[#111827] px-2 py-1.5">
                  <div className="text-[9px] text-slate-400">{lbl}</div>
                  <div className="font-semibold text-slate-200">
                    {(Number(curW) * 100).toFixed(0)}%
                    {recW !== undefined && Math.abs(Number(recW) - Number(curW)) > 1e-4 && (
                      <span className="text-emerald-300"> → {(Number(recW) * 100).toFixed(0)}%</span>
                    )}
                  </div>
                </div>
              ))}
            </div>

            {report.threshold_report?.distribution && (
              <div className="grid grid-cols-5 gap-1.5 font-mono-num text-[10px] pt-1 border-t border-slate-800/70">
                {[
                  ['6/6 Events', report.threshold_report.distribution.total_qualifying_events, 0],
                  ['Min', report.threshold_report.distribution.min_strength, 1],
                  ['Median', report.threshold_report.distribution.median_strength, 1],
                  ['Avg', report.threshold_report.distribution.avg_strength, 1],
                  ['Max', report.threshold_report.distribution.max_strength, 1],
                ].map(([lbl, val, digits]) => (
                  <div key={String(lbl)} className="rounded bg-[#111827]/70 px-2 py-1">
                    <div className="text-[9px] text-slate-500">{lbl}</div>
                    <div className="font-semibold text-slate-200">
                      {val !== null && val !== undefined ? Number(val).toFixed(Number(digits)) : '—'}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Phases 6 & 7: Backtesting Outcomes (5m/15m/30m/60m) & Walk-Forward Summary */}
          <div className="lg:col-span-7 rounded-lg border border-slate-800 bg-[#0d1322] p-3.5 space-y-3">
            {(() => {
              const wf = report.threshold_report?.walk_forward;
              const recThr = report.recommended_parameters?.min_signal_strength ?? report.current_parameters.min_signal_strength;
              const activeRow =
                report.threshold_report?.threshold_results?.find((r) => r.threshold === Math.round(recThr)) ??
                report.threshold_report?.threshold_results?.find((r) => r.evaluated_signals > 0) ??
                null;
              const topJoint = report.joint_results?.[0] ?? null;

              return (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                      Phases 6 &amp; 7 — Backtesting &amp; Walk-Forward Validation
                    </h3>
                    <span
                      className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${statusBadgeClass(
                        wf?.status ?? 'INSUFFICIENT_DATA'
                      )}`}
                    >
                      WF: {wf?.status ?? 'INSUFFICIENT_DATA'} | Overfit Risk: {wf?.overfitting_risk ?? 'UNKNOWN'}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-2 font-mono-num text-[11px] sm:grid-cols-4">
                    <div className="rounded border border-slate-800 bg-[#111827] px-2.5 py-1.5">
                      <div className="text-[9px] text-slate-400">Events (Win / Loss)</div>
                      <div className="font-semibold text-slate-100">
                        {activeRow
                          ? `${activeRow.evaluated_signals} (${activeRow.successful_outcomes}/${activeRow.unsuccessful_outcomes})`
                          : topJoint
                            ? `${topJoint.evaluated_events} (${topJoint.successful_outcomes}/${topJoint.unsuccessful_outcomes})*`
                            : '0 (0/0)'}
                      </div>
                    </div>
                    <div className="rounded border border-slate-800 bg-[#111827] px-2.5 py-1.5">
                      <div className="text-[9px] text-slate-400">Precision / FPR</div>
                      <div className="font-semibold">
                        <span className="text-emerald-300">
                          {fmtPct(activeRow?.precision ?? topJoint?.precision)}
                        </span>{' '}
                        /{' '}
                        <span className="text-rose-300">
                          {fmtPct(activeRow?.false_positive_rate ?? topJoint?.false_positive_rate)}
                        </span>
                      </div>
                    </div>
                    <div className="rounded border border-slate-800 bg-[#111827] px-2.5 py-1.5">
                      <div className="text-[9px] text-slate-400">Avg MFE / MAE</div>
                      <div className="font-semibold text-slate-100">
                        {fmtSignedPct(activeRow?.avg_mfe_pct ?? topJoint?.avg_mfe_pct)} /{' '}
                        {fmtSignedPct(activeRow?.avg_mae_pct ?? topJoint?.avg_mae_pct)}
                      </div>
                    </div>
                    <div className="rounded border border-slate-800 bg-[#111827] px-2.5 py-1.5">
                      <div className="text-[9px] text-slate-400">Train / Val / Test OOS</div>
                      <div className="font-semibold text-cyan-300">
                        {wf && wf.train_count + wf.validation_count + wf.test_count > 0
                          ? `${wf.train_count}/${wf.validation_count}/${wf.test_count} (${fmtPct(wf.out_of_sample_precision)})`
                          : topJoint
                            ? `OOS ${fmtPct(topJoint.oos_precision)}`
                            : '0/0/0'}
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-4 gap-2 font-mono-num text-[10px] pt-1 border-t border-slate-800/70">
                    {[
                      ['Avg +5m', activeRow?.avg_move_5m_pct ?? topJoint?.avg_move_5m_pct],
                      ['Avg +15m', activeRow?.avg_move_15m_pct ?? topJoint?.avg_move_15m_pct],
                      ['Avg +30m', activeRow?.avg_move_30m_pct ?? topJoint?.avg_move_30m_pct],
                      ['Avg +60m', activeRow?.avg_move_60m_pct ?? topJoint?.avg_move_60m_pct],
                    ].map(([lbl, val]) => (
                      <div key={String(lbl)} className="rounded bg-[#111827]/70 px-2 py-1">
                        <div className="text-[9px] text-slate-500">{lbl}</div>
                        <div className="font-semibold text-slate-200">{fmtSignedPct(val as number | null)}</div>
                      </div>
                    ))}
                  </div>
                  {!activeRow && topJoint && (
                    <div className="text-[10px] text-amber-300/90">
                      *Metrics tagged with (*) are from the 4-observable research sub-study; full 6/6 walk-forward runs automatically once ≥20 evaluated 6/6 setups accumulate.
                    </div>
                  )}
                </>
              );
            })()}
          </div>
        </div>
      )}

      {/* Configuration Version History & Rollback Audit */}
      {versions.length > 0 && (
        <div className="space-y-2 pt-2 border-t border-slate-800/70">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-200">
            <History className="h-4 w-4 text-cyan-400" />
            Configuration Version History &amp; Rollback Trail
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full text-left text-[11px] font-mono-num">
              <thead className="bg-[#0d1322] text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-1.5">Version</th>
                  <th className="px-3 py-1.5">Status</th>
                  <th className="px-3 py-1.5">Approved By</th>
                  <th className="px-3 py-1.5">Min Strength</th>
                  <th className="px-3 py-1.5">Funding / Price / Vol / OI</th>
                  <th className="px-3 py-1.5">Rationale</th>
                  <th className="px-3 py-1.5">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {versions.slice(0, 8).map((v) => (
                  <tr
                    key={v.id}
                    className={v.is_active ? 'bg-cyan-500/10 text-slate-100' : 'text-slate-400'}
                  >
                    <td className="px-3 py-1.5 font-semibold">
                      {v.version_tag} {v.is_active ? '(ACTIVE)' : ''}
                    </td>
                    <td className="px-3 py-1.5">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[10px] ${statusBadgeClass(
                          v.approval_status
                        )}`}
                      >
                        {v.approval_status}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 font-sans">{v.approved_by}</td>
                    <td className="px-3 py-1.5">{v.parameters.min_signal_strength.toFixed(0)}/100</td>
                    <td className="px-3 py-1.5">
                      {(v.parameters.funding_threshold * 100).toFixed(3)}% / +
                      {v.parameters.price_change_threshold_pct.toFixed(1)}% /{' '}
                      {v.parameters.volume_spike_threshold.toFixed(2)}x /{' '}
                      {v.parameters.oi_direction === 'NEGATIVE' ? '-' : '+'}
                      {v.parameters.oi_change_threshold_pct.toFixed(1)}%
                    </td>
                    <td className="px-3 py-1.5 font-sans text-slate-400 max-w-xs truncate" title={v.rationale ?? ''}>
                      {v.rationale ?? '—'}
                    </td>
                    <td className="px-3 py-1.5">
                      {!v.is_active && (
                        <button
                          type="button"
                          disabled={rollingBack}
                          onClick={() => onRollback(v.version_tag)}
                          className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-200 hover:bg-amber-500/20 disabled:opacity-50"
                        >
                          Restore
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
};

export default OptimizationCenter;
