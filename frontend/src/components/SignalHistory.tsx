import React from 'react';
import { Filter, History, RotateCcw } from 'lucide-react';
import type { SignalHistoryResponse } from '../types';
import { formatDuration, formatShortDateTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

export interface SignalFilters {
  symbol: string;
  signalType: string;
  exchange: string;
  start: string;
  end: string;
  page: number;
}

interface SignalHistoryProps {
  data: SignalHistoryResponse | null;
  loading: boolean;
  filters: SignalFilters;
  onChangeFilters: (next: Partial<SignalFilters>) => void;
  onResetFilters: () => void;
}

export const SignalHistory: React.FC<SignalHistoryProps> = ({
  data,
  loading,
  filters,
  onChangeFilters,
  onResetFilters,
}) => {
  const signals = data?.signals ?? [];
  const totalPages = Math.max(1, data?.pages ?? 1);

  return (
    <section id="signal-history" className="terminal-card p-4 lg:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-3">
        <div className="flex items-center gap-2">
          <History className="h-4 w-4 text-[#00f5d4]" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Recent Signals History &amp; Audit Log
            </h3>
            <p className="text-[10px] text-slate-400">
              Persisted multi-indicator state transitions, durations, resolutions, and data quality
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="font-mono-num text-[11px] text-slate-400">
            Total Recorded: <strong className="text-slate-200">{data?.total ?? 0}</strong>
          </span>
          <StatusBadge status={data?.data_status || 'UNAVAILABLE'} compact />
        </div>
      </div>

      {/* Filters Row (Coin, Signal Type, Exchange, Date Range) */}
      <div className="mb-4 flex flex-wrap items-end gap-2.5 rounded-xl border border-slate-800/90 bg-[#0b0f17]/70 p-3 text-xs">
        <div className="flex items-center gap-1.5 self-center text-[11px] font-semibold uppercase tracking-wider text-[#00d4ff]">
          <Filter className="h-3.5 w-3.5" /> Filters
        </div>

        <label className="flex flex-col gap-1 text-[10px] text-slate-400">
          Coin
          <select
            value={filters.symbol}
            onChange={(e) => onChangeFilters({ symbol: e.target.value, page: 1 })}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-xs text-slate-200 outline-none focus:border-[#00d4ff]"
          >
            <option value="">All Coins</option>
            <option value="BTCUSDT">BTCUSDT</option>
            <option value="ETHUSDT">ETHUSDT</option>
            <option value="SOLUSDT">SOLUSDT</option>
            <option value="XRPUSDT">XRPUSDT</option>
            <option value="BNBUSDT">BNBUSDT</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-[10px] text-slate-400">
          Signal Type
          <select
            value={filters.signalType}
            onChange={(e) => onChangeFilters({ signalType: e.target.value, page: 1 })}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-xs text-slate-200 outline-none focus:border-[#00d4ff]"
          >
            <option value="">All Types</option>
            <option value="PRESSURE">PRESSURE</option>
            <option value="SQUEEZE">SQUEEZE</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-[10px] text-slate-400">
          Exchange
          <select
            value={filters.exchange}
            onChange={(e) => onChangeFilters({ exchange: e.target.value, page: 1 })}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-xs text-slate-200 outline-none focus:border-[#00d4ff]"
          >
            <option value="">All Coverage</option>
            <option value="binance">Binance</option>
            <option value="bybit">Bybit</option>
            <option value="okx">OKX</option>
          </select>
        </label>

        <label className="flex flex-col gap-1 text-[10px] text-slate-400">
          From Date
          <input
            type="date"
            value={filters.start}
            onChange={(e) => onChangeFilters({ start: e.target.value, page: 1 })}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-xs text-slate-200 outline-none focus:border-[#00d4ff]"
          />
        </label>

        <label className="flex flex-col gap-1 text-[10px] text-slate-400">
          To Date
          <input
            type="date"
            value={filters.end}
            onChange={(e) => onChangeFilters({ end: e.target.value, page: 1 })}
            className="rounded border border-slate-700 bg-[#111827] px-2.5 py-1 text-xs text-slate-200 outline-none focus:border-[#00d4ff]"
          />
        </label>

        <button
          type="button"
          onClick={onResetFilters}
          className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800/70 px-2.5 py-1.5 text-[11px] text-slate-300 hover:border-cyan-500/40 hover:text-cyan-300"
        >
          <RotateCcw className="h-3 w-3" /> Reset
        </button>
      </div>

      {/* Table */}
      {loading && signals.length === 0 ? (
        <div className="py-8 text-center text-xs text-slate-400">
          Loading historical signals...
        </div>
      ) : signals.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-6 text-center text-xs text-slate-400">
          No signal state changes recorded matching the active filters yet.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800/80">
          <table className="w-full min-w-[820px] text-left text-[11px]">
            <thead className="bg-[#111827] text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <tr>
                <th className="px-3 py-2.5">Generated</th>
                <th className="px-3 py-2.5">Coin</th>
                <th className="px-3 py-2.5">Coverage</th>
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Transition / Event ID</th>
                <th className="px-3 py-2.5 text-right">Strength / Thr / Net</th>
                <th className="px-3 py-2.5 text-right">Duration</th>
                <th className="px-3 py-2.5">Lifecycle / Resolution</th>
                <th className="px-3 py-2.5 text-right">Quality</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {signals.map((sig, idx) => {
                const isBuy = sig.direction.includes('BUYING');
                const isSell = sig.direction.includes('SELLING');
                const isSq = sig.signal_type === 'SQUEEZE';
                const dirBadge = isBuy
                  ? 'border-emerald-500/30 bg-emerald-500/15 text-emerald-300'
                  : isSell
                    ? 'border-rose-500/30 bg-rose-500/15 text-rose-300'
                    : isSq
                      ? 'border-violet-500/30 bg-violet-500/15 text-violet-300'
                      : 'border-amber-500/30 bg-amber-500/15 text-amber-300';

                return (
                  <tr
                    key={`${sig.id ?? idx}-${sig.timestamp}`}
                    className="hover:bg-slate-800/35"
                    title={sig.explanation || undefined}
                  >
                    <td className="whitespace-nowrap px-3 py-2 font-mono-num text-slate-400">
                      {formatShortDateTime(sig.timestamp)}
                    </td>
                    <td className="px-3 py-2 font-bold text-slate-100">{sig.symbol}</td>
                    <td className="px-3 py-2 uppercase text-slate-300">{sig.exchange}</td>
                    <td className="px-3 py-2 font-mono-num text-cyan-300">{sig.signal_type}</td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {sig.previous_direction && (
                          <>
                            <span className="text-[10px] text-slate-500">
                              {sig.previous_direction}
                            </span>
                            <span className="text-slate-600">→</span>
                          </>
                        )}
                        <span
                          className={`rounded border px-2 py-0.5 text-[10px] font-bold ${dirBadge}`}
                        >
                          {sig.direction}
                        </span>
                        {sig.event_id && (
                          <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-1.5 py-0.5 font-mono-num text-[9px] text-cyan-200">
                            {sig.event_id}
                          </span>
                        )}
                      </div>
                      {sig.explanation && (
                        <div className="mt-1 max-w-[300px] truncate text-[10px] text-slate-400">
                          {sig.explanation}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right font-mono-num">
                      <div className="text-slate-100">
                        {sig.strength.toFixed(0)}/100
                        {sig.approved_threshold !== null && sig.approved_threshold !== undefined && (
                          <span className="ml-1 text-[10px] text-slate-400">
                            (≥{sig.approved_threshold.toFixed(0)})
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-slate-400">Net {sig.score.toFixed(1)}</div>
                    </td>
                    <td className="px-3 py-2 text-right font-mono-num text-slate-300">
                      {formatDuration(sig.duration_seconds)}
                    </td>
                    <td className="px-3 py-2 text-[10px] text-slate-400">
                      {sig.lifecycle_status && (
                        <div className="mb-0.5 flex items-center gap-1">
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono-num text-[9px] font-semibold text-slate-200">
                            {sig.lifecycle_status}
                          </span>
                          {sig.long_entry_status && (
                            <span className="rounded bg-slate-800/70 px-1.5 py-0.5 font-mono-num text-[9px] text-cyan-300">
                              {sig.long_entry_status}
                            </span>
                          )}
                        </div>
                      )}
                      {sig.resolved_at ? (
                        <div>
                          <div className="font-mono-num text-slate-300">
                            {formatShortDateTime(sig.resolved_at)}
                          </div>
                          <div>{sig.invalidation_reason || sig.resolution_note || 'Resolved'}</div>
                        </div>
                      ) : (
                        <span className="text-emerald-400">Active / Monitoring</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <StatusBadge status={sig.data_quality} compact />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      <div className="mt-3 flex items-center justify-between text-xs text-slate-400">
        <span>
          Page <strong className="font-mono-num text-slate-200">{filters.page}</strong> of{' '}
          <strong className="font-mono-num text-slate-200">{totalPages}</strong>
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={filters.page <= 1}
            onClick={() => onChangeFilters({ page: filters.page - 1 })}
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1 text-xs text-slate-200 hover:border-cyan-500/40 disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={filters.page >= totalPages}
            onClick={() => onChangeFilters({ page: filters.page + 1 })}
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1 text-xs text-slate-200 hover:border-cyan-500/40 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
};

export default SignalHistory;
