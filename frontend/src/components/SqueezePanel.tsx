import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  HelpCircle,
  Lock,
  MinusCircle,
  ShieldAlert,
  ShieldCheck,
  XCircle,
  Zap,
} from 'lucide-react';
import type { SqueezeAnalysis } from '../types';
import StatusBadge from './StatusBadge';

interface SqueezePanelProps {
  symbol: string;
  squeeze: SqueezeAnalysis | null;
  loading: boolean;
}

export const SqueezePanel: React.FC<SqueezePanelProps> = ({ symbol, squeeze, loading }) => {
  const [showBreakdown, setShowBreakdown] = useState(false);

  const metCount = squeeze?.conditions_met ?? 0;
  const totalCount = squeeze?.conditions_total ?? 6;
  const confirmed = squeeze?.squeeze_confirmed ?? false;
  const potential = squeeze?.squeeze_potential ?? false;
  const strength = squeeze?.strength ?? 0;
  const approvedThreshold = squeeze?.approved_threshold ?? 65;
  const lifecycle = squeeze?.lifecycle_status ?? 'MONITORING';
  const longConfirmed = squeeze?.long_entry_confirmed ?? false;

  return (
    <section id="squeeze-detector" className="terminal-card flex flex-col justify-between p-4 lg:p-5">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-3">
          <div className="flex items-center gap-2">
            <Zap className="h-4 w-4 text-violet-400" />
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Short-Squeeze Structural Detector — {symbol}
              </h3>
              <p className="text-[10px] text-slate-400">
                Requires 6/6 TRUE + Strength ≥ {approvedThreshold.toFixed(0)} + Valid Fresh Data to CONFIRM
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                confirmed
                  ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-200'
                  : potential
                    ? 'border-violet-400/50 bg-violet-500/20 text-violet-200'
                    : 'border-slate-700 bg-slate-800/80 text-slate-300'
              }`}
            >
              {confirmed ? 'CONFIRMED' : squeeze?.assessment || 'EVALUATING'}
            </span>
            <span className="rounded border border-slate-700 bg-[#0b0f17] px-2 py-0.5 font-mono-num text-[10px] text-slate-300">
              {lifecycle}
            </span>
            <StatusBadge status={squeeze?.data_status || 'UNAVAILABLE'} compact />
          </div>
        </div>

        {loading && !squeeze ? (
          <div className="py-10 text-center text-xs text-slate-400">
            Evaluating 6 structural squeeze conditions for {symbol}...
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            {/* Progress & Threshold Meter */}
            <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-800 bg-[#0b0f17]/75 p-3 sm:grid-cols-12">
              <div className="sm:col-span-3">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Mandatory Passed
                </div>
                <div className="mt-0.5 font-mono-num text-xl font-bold text-slate-100">
                  {metCount} <span className="text-xs font-normal text-slate-400">/ {totalCount}</span>
                </div>
                <div className="mt-0.5 text-[10px] text-slate-500">
                  {squeeze?.reason_code || 'AWAITING_6_OF_6'}
                </div>
              </div>

              <div className="sm:col-span-6">
                <div className="mb-1 flex justify-between text-[11px] text-slate-300">
                  <span>Normalized Signal Strength</span>
                  <span className="font-mono-num font-bold text-violet-300">
                    {strength.toFixed(1)} / 100
                    <span className="ml-1.5 text-[10px] font-normal text-slate-400">
                      (Thr {approvedThreshold.toFixed(0)})
                    </span>
                  </span>
                </div>
                <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      confirmed
                        ? 'bg-gradient-to-r from-emerald-500 to-[#00f5d4]'
                        : 'bg-gradient-to-r from-[#00d4ff] to-violet-500'
                    }`}
                    style={{ width: `${Math.min(100, Math.max(0, strength))}%` }}
                  />
                  {/* Threshold marker tick */}
                  <div
                    title={`Approved Threshold: ${approvedThreshold}`}
                    className="absolute inset-y-0 w-0.5 bg-amber-300 shadow-[0_0_6px_rgba(252,211,77,0.9)]"
                    style={{ left: `${Math.min(99, Math.max(1, approvedThreshold))}%` }}
                  />
                </div>
                <div className="mt-1 flex items-center justify-between text-[10px] text-slate-400">
                  <span>
                    Net Score (separate):{' '}
                    <strong className="font-mono-num text-slate-200">
                      {squeeze?.net_score !== null && squeeze?.net_score !== undefined
                        ? `${squeeze.net_score > 0 ? '+' : ''}${squeeze.net_score.toFixed(1)}`
                        : '—'}
                    </strong>
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowBreakdown((v) => !v)}
                    className="inline-flex items-center gap-1 text-[#00d4ff] hover:underline"
                  >
                    Weights {showBreakdown ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                  </button>
                </div>
              </div>

              <div className="flex flex-col justify-between rounded-lg border border-slate-800/80 bg-[#111827]/70 px-2.5 py-1.5 sm:col-span-3">
                <div className="flex items-center justify-between text-[10px] text-slate-400">
                  <span>LONG Entry</span>
                  {longConfirmed ? (
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                  ) : (
                    <Lock className="h-3.5 w-3.5 text-slate-500" />
                  )}
                </div>
                <div
                  className={`font-mono-num text-[11px] font-bold ${
                    longConfirmed ? 'text-emerald-300' : 'text-slate-300'
                  }`}
                >
                  {squeeze?.long_entry_status || 'NOT_CONFIRMED'}
                </div>
                <div className="truncate text-[9px] text-slate-500" title={squeeze?.active_event_id || undefined}>
                  {squeeze?.active_event_id ? `ID: ${squeeze.active_event_id.slice(-12)}` : 'No active event'}
                </div>
              </div>
            </div>

            {/* Expandable Component Strength Attribution */}
            {showBreakdown && squeeze?.strength_breakdown && (
              <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-2.5 text-[10px] sm:grid-cols-3">
                {squeeze.strength_breakdown.map((b) => (
                  <div key={b.name} className="rounded border border-slate-800/70 bg-[#111827]/70 px-2 py-1.5">
                    <div className="flex items-center justify-between font-semibold text-slate-300">
                      <span className="capitalize">{b.name.replace(/_/g, ' ')}</span>
                      <span className="font-mono-num text-[#00d4ff]">{b.weighted_contribution.toFixed(1)}</span>
                    </div>
                    <div className="mt-0.5 flex justify-between text-[9px] text-slate-500">
                      <span>Wt {(b.weight * 100).toFixed(0)}%</span>
                      <span className="truncate max-w-[120px]" title={b.note}>{b.note}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Conflicting Net Score Divergence Risk */}
            {squeeze?.conflicting_net_score_risk && (
              <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                <span>{squeeze.conflicting_net_score_risk}</span>
              </div>
            )}

            {/* 6-Condition Checklist with TRUE / FALSE / UNKNOWN, Threshold & Source */}
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {(squeeze?.conditions ?? []).map((cond) => {
                const stateLabel =
                  cond.state ||
                  (cond.status === 'MET'
                    ? 'TRUE'
                    : cond.status === 'INSUFFICIENT_DATA'
                      ? 'UNKNOWN'
                      : 'FALSE');
                const icon =
                  stateLabel === 'TRUE' ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                  ) : stateLabel === 'UNKNOWN' ? (
                    <HelpCircle className="h-4 w-4 shrink-0 text-amber-400" />
                  ) : (
                    <XCircle className="h-4 w-4 shrink-0 text-rose-400" />
                  );
                const statePillClass =
                  stateLabel === 'TRUE'
                    ? 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
                    : stateLabel === 'UNKNOWN'
                      ? 'border-amber-500/35 bg-amber-500/15 text-amber-300'
                      : 'border-rose-500/25 bg-rose-500/10 text-rose-300';

                return (
                  <div
                    key={cond.name}
                    className={`rounded-lg border p-2.5 text-[11px] ${
                      stateLabel === 'TRUE'
                        ? 'border-emerald-500/25 bg-emerald-500/5'
                        : stateLabel === 'UNKNOWN'
                          ? 'border-amber-500/25 bg-amber-500/5'
                          : 'border-slate-800 bg-[#0b0f17]/70'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-semibold text-slate-200">
                        {icon}
                        <span className="capitalize">{cond.name.replace(/_/g, ' ')}</span>
                      </div>
                      <span className={`rounded border px-1.5 py-0.5 font-mono-num text-[9px] font-bold ${statePillClass}`}>
                        {stateLabel}
                      </span>
                    </div>

                    <div className="mt-1.5 flex items-center justify-between font-mono-num text-[10px]">
                      <span className="text-[#00d4ff]">
                        Measured: {cond.metric_value || 'UNKNOWN'}
                      </span>
                      {cond.threshold_display && (
                        <span className="text-slate-400">Req: {cond.threshold_display}</span>
                      )}
                    </div>

                    <p className="mt-1 text-[10px] leading-snug text-slate-400">
                      {cond.description}
                    </p>

                    <div className="mt-1 flex items-center justify-between text-[9px] text-slate-500">
                      <span>Src: {cond.source || 'aggregated'}</span>
                      <span>
                        {cond.freshness_seconds !== null && cond.freshness_seconds !== undefined
                          ? `Age: ${cond.freshness_seconds.toFixed(0)}s`
                          : 'Fresh'}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Supporting vs Contradicting Evidence */}
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3">
                <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-emerald-300">
                  Supporting Evidence ({squeeze?.supporting_evidence?.length ?? 0})
                </div>
                {squeeze?.supporting_evidence && squeeze.supporting_evidence.length > 0 ? (
                  <ul className="space-y-1 text-[11px] text-slate-300">
                    {squeeze.supporting_evidence.map((ev, i) => (
                      <li key={i} className="flex items-start gap-1.5">
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                        <span>{ev}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
                    <MinusCircle className="h-3.5 w-3.5" />
                    No elevated squeeze triggers currently active.
                  </div>
                )}
              </div>

              <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 p-3">
                <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-rose-300">
                  Contradicting / Absent Factors ({squeeze?.contradicting_evidence?.length ?? 0})
                </div>
                {squeeze?.contradicting_evidence && squeeze.contradicting_evidence.length > 0 ? (
                  <ul className="space-y-1 text-[11px] text-slate-300">
                    {squeeze.contradicting_evidence.map((ev, i) => (
                      <li key={i} className="flex items-start gap-1.5">
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-rose-400" />
                        <span>{ev}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-[11px] text-slate-400">
                    No contradicting signals reported.
                  </div>
                )}
              </div>
            </div>

            {squeeze?.explanation && (
              <p className="rounded-lg border border-slate-800 bg-[#0b0f17]/70 px-3 py-2 text-[11px] text-slate-300">
                {squeeze.explanation}
              </p>
            )}
          </div>
        )}
      </div>

      <div className="mt-3 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[10px] text-slate-400">
        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-violet-400" />
        <span>
          {squeeze?.disclaimer ||
            'Structural squeeze assessment identifies risk conditions only — it never guarantees that a short squeeze will occur.'}
        </span>
      </div>
    </section>
  );
};

export default SqueezePanel;
