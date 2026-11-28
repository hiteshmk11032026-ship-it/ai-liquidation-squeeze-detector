import React from 'react';
import { Check, HeartPulse, Minus, ShieldAlert } from 'lucide-react';
import type { DataHealthStatus } from '../types';
import { formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface DataHealthProps {
  selectedSymbol: string;
  health: DataHealthStatus | null;
  loading: boolean;
}

export const DataHealth: React.FC<DataHealthProps> = ({
  selectedSymbol,
  health,
  loading,
}) => {
  const symbolItems = (health?.items ?? []).filter((it) => it.symbol === selectedSymbol);
  const exchanges = health?.exchanges ?? [];

  const renderBool = (ok: boolean, unavailableHint?: string) =>
    ok ? (
      <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-300">
        <Check className="h-3 w-3" />
      </span>
    ) : (
      <span
        title={unavailableHint}
        className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-rose-500/10 text-rose-400"
      >
        <Minus className="h-3 w-3" />
      </span>
    );

  const hasGeoBlockedBinanceOi = symbolItems.some(
    (it) => it.exchange === 'binance' && !it.has_oi
  ) && exchanges.some((ex) => ex.exchange === 'binance' && ex.ws_fallback_active);

  return (
    <section id="data-health" className="terminal-card p-4 lg:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-3">
        <div className="flex items-center gap-2">
          <HeartPulse className="h-4 w-4 text-emerald-400" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Data Pipeline &amp; Exchange Health Matrix
            </h3>
            <p className="text-[10px] text-slate-400">
              Per-exchange isolation, circuit breakers, latency &amp; feed coverage ({selectedSymbol})
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="font-mono-num text-xs text-slate-300">
            Coverage:{' '}
            <strong className="text-[#00f5d4]">
              {health?.overall_health !== undefined ? `${health.overall_health.toFixed(1)}%` : '—'}
            </strong>
          </span>
          <StatusBadge status={health?.data_status || 'UNAVAILABLE'} compact />
        </div>
      </div>

      {loading && !health ? (
        <div className="py-8 text-center text-xs text-slate-400">
          Inspecting exchange adapter health...
        </div>
      ) : (
        <div className="space-y-4">
          {/* Adapter Circuit Breakers & Latency */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {exchanges.map((ex) => {
              const wsActive = Boolean(ex.ws_fallback_active);
              return (
                <div
                  key={ex.exchange}
                  className="rounded-xl border border-slate-800 bg-[#0b0f17]/80 p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs font-bold uppercase tracking-wider text-slate-100">
                        {ex.exchange}
                      </span>
                      {wsActive && (
                        <span className="rounded border border-cyan-500/35 bg-cyan-500/10 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-cyan-300">
                          WS Fallback
                        </span>
                      )}
                    </div>
                    <StatusBadge status={ex.data_status} compact />
                  </div>

                  <div className="mt-2.5 grid grid-cols-3 gap-2 font-mono-num text-[11px]">
                    <div>
                      <div className="text-[9px] uppercase text-slate-500">
                        {wsActive ? 'Transport' : 'Latency'}
                      </div>
                      <div className={wsActive ? 'text-cyan-300' : 'text-slate-200'}>
                        {ex.avg_response_ms !== null
                          ? `${ex.avg_response_ms.toFixed(0)}ms`
                          : wsActive
                            ? 'WS Live'
                            : '—'}
                      </div>
                    </div>
                    <div>
                      <div className="text-[9px] uppercase text-slate-500">REST Errors</div>
                      <div
                        className={
                          ex.total_errors > 0
                            ? wsActive
                              ? 'text-slate-400'
                              : 'text-amber-300'
                            : 'text-emerald-300'
                        }
                      >
                        {ex.total_errors} / {ex.total_requests}
                      </div>
                    </div>
                    <div>
                      <div className="text-[9px] uppercase text-slate-500">REST Circuit</div>
                      <div
                        className={
                          ex.circuit_breaker_open
                            ? wsActive
                              ? 'text-amber-300'
                              : 'text-rose-400'
                            : wsActive
                              ? 'text-cyan-300'
                              : 'text-emerald-400'
                        }
                      >
                        {ex.circuit_breaker_open
                          ? wsActive
                            ? 'OPEN (WS OK)'
                            : 'OPEN'
                          : wsActive
                            ? 'PAUSED (WS OK)'
                            : 'CLOSED'}
                      </div>
                    </div>
                  </div>

                  {ex.last_error && (wsActive || !ex.is_healthy) && (
                    <div
                      className={`mt-2 flex items-start gap-1.5 truncate rounded border px-2 py-1 text-[10px] ${
                        wsActive
                          ? 'border-cyan-500/20 bg-cyan-500/5 text-cyan-200/80'
                          : 'border-rose-500/20 bg-rose-500/5 text-rose-300'
                      }`}
                    >
                      <ShieldAlert className="mt-0.5 h-3 w-3 shrink-0" />
                      <span className="truncate" title={ex.last_error}>
                        {wsActive
                          ? `REST geo-blocked (${ex.last_error}) — streaming live via WebSocket`
                          : ex.last_error}
                      </span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Feed Availability Table for Selected Symbol */}
          <div className="overflow-x-auto rounded-lg border border-slate-800/80">
            <table className="w-full min-w-[650px] text-left text-[11px]">
              <thead className="bg-[#111827] text-[10px] uppercase text-slate-400">
                <tr>
                  <th className="px-3 py-2">Exchange</th>
                  <th className="px-2 py-2 text-center">Price</th>
                  <th className="px-2 py-2 text-center">Vol</th>
                  <th className="px-2 py-2 text-center">OI</th>
                  <th className="px-2 py-2 text-center">Funding</th>
                  <th className="px-2 py-2 text-center">Orderbook</th>
                  <th className="px-2 py-2 text-center">Klines</th>
                  <th className="px-2 py-2 text-center">Public Liqs</th>
                  <th className="px-3 py-2 text-right">Last Update</th>
                  <th className="px-3 py-2 text-right">Freshness</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {symbolItems.map((it) => (
                  <tr key={`${it.exchange}-${it.symbol}`} className="hover:bg-slate-800/35">
                    <td className="px-3 py-2 font-bold uppercase text-slate-200">
                      {it.exchange}
                    </td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_price)}</td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_volume)}</td>
                    <td className="px-2 py-2 text-center">
                      {renderBool(
                        it.has_oi,
                        it.exchange === 'binance'
                          ? 'Binance REST OI is geo-blocked on US servers and Binance offers no public WS OI stream.'
                          : 'Open Interest unavailable'
                      )}
                    </td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_funding)}</td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_orderbook)}</td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_klines)}</td>
                    <td className="px-2 py-2 text-center">{renderBool(it.has_liquidations)}</td>
                    <td className="px-3 py-2 text-right font-mono-num text-slate-400">
                      {formatShortTime(it.last_update)}
                      {it.age_seconds !== null && ` (${it.age_seconds.toFixed(0)}s)`}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <StatusBadge status={it.data_status} compact />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {hasGeoBlockedBinanceOi && (
            <div className="rounded-lg border border-slate-800/80 bg-[#0b0f17]/70 px-3 py-2 text-[11px] text-slate-400">
              Note: <strong className="text-slate-300">Binance OI (-)</strong> occurs on US-hosted servers
              where Binance REST (<code className="text-slate-300">HTTP 451</code>) is geo-blocked and no
              public Binance WebSocket OI stream exists. Live OI continues from <strong className="text-slate-300">Bybit</strong> and <strong className="text-slate-300">OKX</strong> without fabrication.
            </div>
          )}
        </div>
      )}
    </section>
  );
};

export default DataHealth;
