import React, { useState } from 'react';
import {
  AlertOctagon,
  CheckCircle2,
  Clock,
  Fingerprint,
  Lock,
  ShieldCheck,
  ShieldX,
  XCircle,
} from 'lucide-react';
import type {
  SignalValidationResponse,
  SqueezeEventListResponse,
  ValidationAuditListResponse,
} from '../types';
import { formatShortDateTime, formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface SignalValidationPanelProps {
  symbol: string;
  validation: SignalValidationResponse | null;
  events: SqueezeEventListResponse | null;
  audit: ValidationAuditListResponse | null;
  auditCategory: string;
  onChangeAuditCategory: (cat: string) => void;
  loading?: boolean;
}

export const SignalValidationPanel: React.FC<SignalValidationPanelProps> = ({
  symbol,
  validation,
  events,
  audit,
  auditCategory,
  onChangeAuditCategory,
  loading = false,
}) => {
  const [tab, setTab] = useState<'gate' | 'events' | 'audit'>('gate');

  const sqConfirmed = validation?.squeeze_confirmed ?? false;
  const longConfirmed = validation?.long_entry?.confirmed ?? false;
  const strength = validation?.signal_strength ?? 0;
  const threshold = validation?.approved_threshold ?? 65;
  const passed = validation?.conditions_passed ?? 0;
  const total = validation?.conditions_total ?? 6;
  const lifecycle = validation?.lifecycle_status ?? 'MONITORING';

  return (
    <section id="signal-validation" className="terminal-card-glow p-4 lg:p-5">
      {/* Header */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#00d4ff]/35 bg-[#00d4ff]/15">
            {sqConfirmed ? (
              <ShieldCheck className="h-4 w-4 text-emerald-300" />
            ) : (
              <ShieldX className="h-4 w-4 text-amber-300" />
            )}
          </div>
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-100">
              Centralized Signal Validation &amp; Audit Gate — {symbol}
            </h3>
            <p className="text-[10px] text-slate-400">
              Non-Negotiable Confirmation Gate (6/6 TRUE ∧ Strength ≥ {threshold.toFixed(0)} ∧ Fresh
              Data ∧ No Active Duplicate)
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`rounded-full border px-2.5 py-0.5 font-mono-num text-[10px] font-bold uppercase ${
              sqConfirmed
                ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-200'
                : 'border-rose-500/35 bg-rose-500/15 text-rose-200'
            }`}
          >
            {validation?.decision || 'REJECTED'}
          </span>
          <StatusBadge status={validation?.data_status || 'UNAVAILABLE'} compact />
        </div>
      </div>

      {/* Top Validation KPI Strip */}
      <div className="mb-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="text-[10px] uppercase text-slate-400">Signal Strength</div>
          <div className="mt-1 font-mono-num text-lg font-bold text-[#00f5d4]">
            {strength.toFixed(1)}
            <span className="text-xs font-normal text-slate-400"> / 100</span>
          </div>
          <div className="text-[10px] text-slate-400">Approved Thr: {threshold.toFixed(0)}</div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="text-[10px] uppercase text-slate-400">Mandatory Conditions</div>
          <div
            className={`mt-1 font-mono-num text-lg font-bold ${
              passed === 6 ? 'text-emerald-300' : 'text-amber-300'
            }`}
          >
            {passed} / {total} TRUE
          </div>
          <div className="truncate text-[10px] text-slate-400">
            {passed < 6 ? 'All 6 required' : 'All 6 satisfied'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="text-[10px] uppercase text-slate-400">Squeeze Confirmation</div>
          <div
            className={`mt-1 font-mono-num text-sm font-bold ${
              sqConfirmed ? 'text-emerald-300' : 'text-rose-300'
            }`}
          >
            {sqConfirmed ? 'CONFIRMED' : 'NOT CONFIRMED'}
          </div>
          <div className="truncate font-mono-num text-[9px] text-slate-400" title={validation?.reason_code}>
            {validation?.reason_code || 'CONDITIONS_NOT_SATISFIED'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="flex items-center justify-between text-[10px] uppercase text-slate-400">
            <span>LONG Entry</span>
            {!longConfirmed && <Lock className="h-3 w-3 text-slate-500" />}
          </div>
          <div
            className={`mt-1 font-mono-num text-sm font-bold ${
              longConfirmed ? 'text-emerald-300' : 'text-slate-300'
            }`}
          >
            {validation?.long_entry?.status || 'NOT_CONFIRMED'}
          </div>
          <div className="truncate text-[9px] text-slate-400" title={validation?.long_entry?.reason}>
            Separate entry gate
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="flex items-center gap-1 text-[10px] uppercase text-slate-400">
            <Fingerprint className="h-3 w-3 text-violet-400" /> Event Lifecycle
          </div>
          <div className="mt-1 font-mono-num text-sm font-bold text-violet-300">{lifecycle}</div>
          <div
            className="truncate font-mono-num text-[9px] text-slate-400"
            title={validation?.active_event_id || undefined}
          >
            {validation?.active_event_id || 'No Active Event ID'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
          <div className="flex items-center gap-1 text-[10px] uppercase text-slate-400">
            <Clock className="h-3 w-3 text-[#00d4ff]" /> Dedup / Freshness
          </div>
          <div className="mt-1 font-mono-num text-xs font-bold text-slate-200">
            {validation?.duplicate_suppressed ? 'DEDUP ACTIVE' : 'READY'}
          </div>
          <div className="font-mono-num text-[10px] text-slate-400">
            Age:{' '}
            {validation?.data_freshness_seconds !== null &&
            validation?.data_freshness_seconds !== undefined
              ? `${validation.data_freshness_seconds.toFixed(0)}s`
              : '—'}{' '}
            • {formatShortTime(validation?.timestamp)}
          </div>
        </div>
      </div>

      {/* Sub-navigation Tabs */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
        <div className="flex flex-wrap gap-1.5 text-[11px]">
          <button
            type="button"
            onClick={() => setTab('gate')}
            className={`rounded-md px-3 py-1 font-semibold transition ${
              tab === 'gate'
                ? 'border border-[#00d4ff]/40 bg-[#00d4ff]/15 text-[#00f5d4]'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Validation Rules (A–E)
          </button>
          <button
            type="button"
            onClick={() => setTab('events')}
            className={`rounded-md px-3 py-1 font-semibold transition ${
              tab === 'events'
                ? 'border border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Confirmed Squeeze Events ({events?.total ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setTab('audit')}
            className={`rounded-md px-3 py-1 font-semibold transition ${
              tab === 'audit'
                ? 'border border-amber-500/40 bg-amber-500/15 text-amber-200'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Diagnostics &amp; Audit Log ({audit?.total ?? 0})
          </button>
        </div>

        {tab === 'audit' && (
          <select
            aria-label="Audit Category Filter"
            value={auditCategory}
            onChange={(e) => onChangeAuditCategory(e.target.value)}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-[11px] text-slate-200 outline-none focus:border-[#00d4ff]"
          >
            <option value="">All Categories</option>
            <option value="CONFIRMED">Confirmed Signals</option>
            <option value="LIFECYCLE_TRANSITION">Lifecycle Transitions</option>
            <option value="REJECTED_DIAGNOSTIC">Rejected Diagnostics (Sampled)</option>
          </select>
        )}
      </div>

      {/* Tab Contents */}
      {loading && !validation ? (
        <div className="py-8 text-center text-xs text-slate-400">
          Evaluating centralized validation rules for {symbol}...
        </div>
      ) : tab === 'gate' ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-2 md:grid-cols-5">
            {(validation?.rule_checks ?? []).map((r) => (
              <div
                key={r.rule}
                className={`rounded-lg border p-2.5 text-[11px] ${
                  r.passed
                    ? 'border-emerald-500/25 bg-emerald-500/5'
                    : 'border-rose-500/25 bg-rose-500/5'
                }`}
              >
                <div className="flex items-center justify-between gap-1 font-semibold">
                  <span className={r.passed ? 'text-emerald-300' : 'text-rose-300'}>
                    {r.rule.replace(/_/g, ' ')}
                  </span>
                  {r.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
                  )}
                </div>
                <p className="mt-1 text-[10px] leading-snug text-slate-300">{r.detail}</p>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/75 p-3 text-[11px] text-slate-300">
              <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-[#00d4ff]">
                Validation Decision Rationale
              </div>
              <p>{validation?.explanation || 'Awaiting live evaluation.'}</p>
            </div>

            <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/75 p-3 text-[11px] text-slate-300">
              <div className="mb-1 text-[10px] font-bold uppercase tracking-wider text-violet-300">
                Separate LONG Entry Evaluation (No SHORT Signals Generated)
              </div>
              <p>{validation?.long_entry?.reason || 'Not triggered.'}</p>
            </div>
          </div>
        </div>
      ) : tab === 'events' ? (
        !events || events.events.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-6 text-center text-xs text-slate-400">
            No confirmed 6/6 Short-Squeeze events passing threshold ≥ {threshold.toFixed(0)} have
            occurred yet. Weak candidates (&lt;6/6 or below threshold) are filtered into Diagnostics.
          </div>
        ) : (
          <div className="max-h-[260px] overflow-auto rounded-lg border border-slate-800/80">
            <table className="w-full min-w-[760px] text-left text-[11px]">
              <thead className="sticky top-0 bg-[#111827] text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Event ID</th>
                  <th className="px-3 py-2">Coin</th>
                  <th className="px-3 py-2">Lifecycle</th>
                  <th className="px-3 py-2 text-right">Strength / Thr</th>
                  <th className="px-3 py-2 text-right">Net Score</th>
                  <th className="px-3 py-2">LONG Entry</th>
                  <th className="px-3 py-2">Confirmed</th>
                  <th className="px-3 py-2">Invalidation / End</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono-num">
                {events.events.map((ev) => (
                  <tr key={ev.event_id} className="hover:bg-slate-800/35">
                    <td className="px-3 py-2 text-cyan-300">{ev.event_id}</td>
                    <td className="px-3 py-2 font-sans font-bold text-slate-100">{ev.symbol}</td>
                    <td className="px-3 py-2">
                      <span className="rounded border border-violet-500/35 bg-violet-500/15 px-1.5 py-0.5 text-[10px] text-violet-200">
                        {ev.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right text-slate-100">
                      {ev.signal_strength.toFixed(1)} / {ev.approved_threshold.toFixed(0)}
                    </td>
                    <td className="px-3 py-2 text-right text-slate-300">
                      {ev.net_score > 0 ? `+${ev.net_score.toFixed(1)}` : ev.net_score.toFixed(1)}
                    </td>
                    <td className="px-3 py-2 text-[10px] text-slate-300">{ev.long_entry_status}</td>
                    <td className="px-3 py-2 text-slate-400">
                      {formatShortDateTime(ev.confirmed_at)}
                    </td>
                    <td className="max-w-[200px] truncate px-3 py-2 font-sans text-[10px] text-slate-400">
                      {ev.invalidation_reason || (ev.ended_at ? formatShortDateTime(ev.ended_at) : 'Active')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : !audit || audit.items.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-6 text-center text-xs text-slate-400">
          No audit diagnostics recorded matching this filter yet.
        </div>
      ) : (
        <div className="max-h-[260px] overflow-auto rounded-lg border border-slate-800/80">
          <table className="w-full min-w-[760px] text-left text-[11px]">
            <thead className="sticky top-0 bg-[#111827] text-[10px] uppercase text-slate-400">
              <tr>
                <th className="px-3 py-2">Timestamp</th>
                <th className="px-3 py-2">Category</th>
                <th className="px-3 py-2">Coin</th>
                <th className="px-3 py-2">Reason Code</th>
                <th className="px-3 py-2 text-right">Conds</th>
                <th className="px-3 py-2 text-right">Strength / Thr</th>
                <th className="px-3 py-2 text-right">Count</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono-num">
              {audit.items.map((item) => {
                const isReject = item.category === 'REJECTED_DIAGNOSTIC';
                return (
                  <tr key={item.id} className="hover:bg-slate-800/35">
                    <td className="px-3 py-1.5 text-slate-400">
                      {formatShortDateTime(item.timestamp)}
                    </td>
                    <td className="px-3 py-1.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[9px] font-bold ${
                          item.category === 'CONFIRMED'
                            ? 'border-emerald-500/30 bg-emerald-500/15 text-emerald-300'
                            : isReject
                              ? 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                              : 'border-cyan-500/30 bg-cyan-500/15 text-cyan-300'
                        }`}
                      >
                        {isReject && <AlertOctagon className="h-2.5 w-2.5" />}
                        {item.category}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 font-sans font-bold text-slate-100">{item.symbol}</td>
                    <td className="px-3 py-1.5 text-slate-300">{item.reason_code}</td>
                    <td className="px-3 py-1.5 text-right text-slate-300">{item.conditions_met}/6</td>
                    <td className="px-3 py-1.5 text-right text-slate-200">
                      {item.signal_strength.toFixed(1)} / {item.approved_threshold.toFixed(0)}
                    </td>
                    <td className="px-3 py-1.5 text-right text-slate-400">x{item.occurrence_count}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};

export default SignalValidationPanel;
