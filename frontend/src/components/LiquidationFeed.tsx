import React, { useState } from 'react';
import { AlertCircle, Flame, Layers, ShieldAlert } from 'lucide-react';
import type { LiquidationSummaryResponse } from '../types';
import { formatCompactUSD, formatPrice, formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface LiquidationFeedProps {
  symbol: string;
  data: LiquidationSummaryResponse | null;
  loading: boolean;
  page: number;
  onPageChange: (page: number) => void;
}

export const LiquidationFeed: React.FC<LiquidationFeedProps> = ({
  symbol,
  data,
  loading,
  page,
  onPageChange,
}) => {
  const [activeTab, setActiveTab] = useState<'reported' | 'estimated' | 'unavailable'>(
    'reported'
  );

  const reported = data?.reported_events ?? [];
  const zones = data?.estimated_zones ?? [];
  const unavailable = data?.unavailable_exchanges ?? [];

  const longUsd = data?.total_long_liquidations_usd ?? 0;
  const shortUsd = data?.total_short_liquidations_usd ?? 0;

  return (
    <section id="liquidation-monitor" className="terminal-card flex flex-col justify-between p-4">
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Flame className="h-4 w-4 text-rose-400" />
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Liquidation Monitor — {symbol}
              </h3>
              <p className="text-[10px] text-slate-400">
                Strict separation: Exchange-Reported Events vs Estimated Leverage Zones
              </p>
            </div>
          </div>
          <StatusBadge status={data?.data_status || 'UNAVAILABLE'} compact />
        </div>

        {/* Summary Counters */}
        <div className="mb-3 grid grid-cols-3 gap-2">
          <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 p-2.5">
            <div className="text-[10px] uppercase text-rose-300">Reported Long Liqs</div>
            <div className="mt-0.5 font-mono-num text-sm font-bold text-slate-100">
              {formatCompactUSD(longUsd)}
            </div>
            <div className="text-[10px] text-slate-400">{data?.long_count ?? 0} events</div>
          </div>

          <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-2.5">
            <div className="text-[10px] uppercase text-emerald-300">Reported Short Liqs</div>
            <div className="mt-0.5 font-mono-num text-sm font-bold text-slate-100">
              {formatCompactUSD(shortUsd)}
            </div>
            <div className="text-[10px] text-slate-400">{data?.short_count ?? 0} events</div>
          </div>

          <div className="rounded-lg border border-violet-500/20 bg-violet-500/5 p-2.5">
            <div className="text-[10px] uppercase text-violet-300">Estimated Zones</div>
            <div className="mt-0.5 font-mono-num text-sm font-bold text-slate-100">
              {zones.length}
            </div>
            <div className="text-[10px] text-slate-400">
              {unavailable.length} feeds restricted
            </div>
          </div>
        </div>

        {/* Strict Separation Tabs */}
        <div className="mb-3 flex flex-wrap gap-1.5 border-b border-slate-800 pb-2.5 text-[11px]">
          <button
            type="button"
            onClick={() => setActiveTab('reported')}
            className={`rounded-md px-2.5 py-1 font-semibold transition ${
              activeTab === 'reported'
                ? 'border border-cyan-500/40 bg-cyan-500/15 text-cyan-200'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Exchange-Reported ({data?.total_reported ?? reported.length})
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('estimated')}
            className={`rounded-md px-2.5 py-1 font-semibold transition ${
              activeTab === 'estimated'
                ? 'border border-violet-500/40 bg-violet-500/15 text-violet-200'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Estimated Zones ({zones.length})
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('unavailable')}
            className={`rounded-md px-2.5 py-1 font-semibold transition ${
              activeTab === 'unavailable'
                ? 'border border-rose-500/40 bg-rose-500/15 text-rose-200'
                : 'text-slate-400 hover:bg-slate-800'
            }`}
          >
            Unavailable Feeds ({unavailable.length})
          </button>
        </div>

        {/* Tab Body */}
        {loading && !data ? (
          <div className="py-10 text-center text-xs text-slate-400">
            Checking public liquidation feeds for {symbol}...
          </div>
        ) : activeTab === 'reported' ? (
          reported.length === 0 ? (
            <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-4 text-xs text-slate-300">
              <div className="flex items-center gap-2 font-semibold text-amber-300">
                <AlertCircle className="h-4 w-4" />
                No Public Exchange-Reported Liquidations Recorded Yet
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">
                Public REST endpoints often restrict unauthenticated liquidation history (for example,
                Binance /forceOrders requires auth and Bybit REST lacks public liquidations). This
                application never fabricates events. Switch to{' '}
                <button
                  type="button"
                  onClick={() => setActiveTab('estimated')}
                  className="font-semibold text-violet-300 underline"
                >
                  Estimated Zones
                </button>{' '}
                or{' '}
                <button
                  type="button"
                  onClick={() => setActiveTab('unavailable')}
                  className="font-semibold text-rose-300 underline"
                >
                  Unavailable Feeds
                </button>{' '}
                for full transparency.
              </p>
            </div>
          ) : (
            <div>
              <div className="max-h-[220px] overflow-y-auto rounded-lg border border-slate-800/80">
                <table className="w-full text-left text-[11px]">
                  <thead className="sticky top-0 bg-[#111827] text-[10px] uppercase text-slate-400">
                    <tr>
                      <th className="px-2.5 py-2">Time</th>
                      <th className="px-2 py-2">Ex</th>
                      <th className="px-2 py-2">Side</th>
                      <th className="px-2 py-2 text-right">Price</th>
                      <th className="px-2.5 py-2 text-right">Value</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 font-mono-num">
                    {reported.map((ev, idx) => {
                      const isLong = ev.side.toUpperCase() === 'LONG';
                      return (
                        <tr key={`${ev.timestamp}-${idx}`} className="hover:bg-slate-800/40">
                          <td className="px-2.5 py-1.5 text-slate-400">
                            {formatShortTime(ev.timestamp)}
                          </td>
                          <td className="px-2 py-1.5 uppercase text-slate-300">{ev.exchange}</td>
                          <td className="px-2 py-1.5">
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                                isLong
                                  ? 'bg-rose-500/15 text-rose-300'
                                  : 'bg-emerald-500/15 text-emerald-300'
                              }`}
                            >
                              {ev.side.toUpperCase()}
                            </span>
                          </td>
                          <td className="px-2 py-1.5 text-right text-slate-200">
                            ${formatPrice(ev.price)}
                          </td>
                          <td className="px-2.5 py-1.5 text-right text-slate-100">
                            {formatCompactUSD(ev.value_usd)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {(data?.total_reported ?? 0) > reported.length && (
                <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                  <span>Page {page}</span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => onPageChange(page - 1)}
                      className="rounded border border-slate-700 px-2 py-0.5 disabled:opacity-40"
                    >
                      Prev
                    </button>
                    <button
                      type="button"
                      onClick={() => onPageChange(page + 1)}
                      className="rounded border border-slate-700 px-2 py-0.5"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </div>
          )
        ) : activeTab === 'estimated' ? (
          <div className="space-y-2">
            <div className="flex items-center gap-2 rounded border border-violet-500/30 bg-violet-500/10 px-2.5 py-1.5 text-[10px] text-violet-200">
              <Layers className="h-3.5 w-3.5 shrink-0" />
              <span>
                ESTIMATED MODEL LEVELS ONLY — Derived mathematically from reference price &amp; Open
                Interest leverage tiers (NOT actual exchange liquidation orders).
              </span>
            </div>
            {zones.length === 0 ? (
              <div className="p-4 text-center text-xs text-slate-400">
                No reference price available to estimate leverage zones.
              </div>
            ) : (
              <div className="grid max-h-[205px] grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2">
                {zones.map((z, idx) => (
                  <div
                    key={`${z.leverage_tier}-${z.side}-${idx}`}
                    className="flex items-center justify-between rounded-lg border border-slate-800 bg-[#0b0f17]/80 px-2.5 py-1.5 text-[11px]"
                  >
                    <div>
                      <span
                        className={`mr-1.5 font-bold ${
                          z.side.includes('SHORT') ? 'text-emerald-300' : 'text-rose-300'
                        }`}
                      >
                        {z.leverage_tier} {z.side.replace(/_/g, ' ')}
                      </span>
                      <div className="text-[10px] text-slate-500">
                        {z.distance_pct > 0 ? `+${z.distance_pct.toFixed(1)}%` : `${z.distance_pct.toFixed(1)}%`} vs spot
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="font-mono-num font-semibold text-slate-100">
                        ${formatPrice(z.estimated_price)}
                      </div>
                      <StatusBadge status="ESTIMATED" compact />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            {unavailable.length === 0 ? (
              <div className="p-4 text-center text-xs text-slate-400">
                All configured exchanges are currently providing public liquidation telemetry.
              </div>
            ) : (
              unavailable.map((u) => (
                <div
                  key={u.exchange}
                  className="flex items-start justify-between gap-2 rounded-lg border border-rose-500/20 bg-rose-500/5 p-2.5 text-[11px]"
                >
                  <div>
                    <div className="font-bold uppercase text-rose-300">{u.exchange}</div>
                    <div className="mt-0.5 text-slate-400">{u.reason}</div>
                  </div>
                  <StatusBadge status={u.data_status} compact />
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Mandatory Integrity Disclaimer */}
      <div className="mt-3 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[10px] text-slate-400">
        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400" />
        <span>
          {data?.disclaimer ||
            'Estimated leverage levels are analytical approximations and are never presented as reported liquidation events.'}
        </span>
      </div>
    </section>
  );
};

export default LiquidationFeed;
