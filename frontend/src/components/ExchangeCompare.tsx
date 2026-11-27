import React, { useMemo } from 'react';
import { GitCompare, Info } from 'lucide-react';
import type {
  FundingAggregateResponse,
  MarketListResponse,
  OpenInterestAggregateResponse,
} from '../types';
import {
  formatCompactUSD,
  formatFundingRate,
  formatPct,
  formatPrice,
} from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface ExchangeCompareProps {
  symbol: string;
  markets: MarketListResponse | null;
  openInterest: OpenInterestAggregateResponse | null;
  funding: FundingAggregateResponse | null;
}

export const ExchangeCompare: React.FC<ExchangeCompareProps> = ({
  symbol,
  markets,
  openInterest,
  funding,
}) => {
  const { rows, avgPrice, priceSpreadPct } = useMemo(() => {
    const mList = markets?.markets ?? [];
    const livePrices = mList
      .map((m) => m.price)
      .filter((p): p is number => p !== null && p !== undefined);
    const avgPx =
      livePrices.length > 0
        ? livePrices.reduce((acc, v) => acc + v, 0) / livePrices.length
        : null;
    const maxPx = livePrices.length > 1 ? Math.max(...livePrices) : null;
    const minPx = livePrices.length > 1 ? Math.min(...livePrices) : null;
    const spreadPct =
      maxPx && minPx && minPx > 0 ? ((maxPx - minPx) / minPx) * 100 : null;

    const oiMap = new Map((openInterest?.exchanges ?? []).map((o) => [o.exchange, o]));
    const frMap = new Map((funding?.exchanges ?? []).map((f) => [f.exchange, f]));

    const combined = mList.map((m) => {
      const oi = oiMap.get(m.exchange);
      const fr = frMap.get(m.exchange);
      const diffBps =
        m.price !== null && avgPx && avgPx > 0
          ? ((m.price - avgPx) / avgPx) * 10000
          : null;
      return {
        exchange: m.exchange,
        price: m.price,
        diffBps,
        change24h: m.price_change_pct_24h,
        volume24h: m.volume_24h,
        spread: m.spread,
        oiUsd: oi?.open_interest_value ?? null,
        oiQty: oi?.open_interest ?? null,
        oiStatus: oi?.data_status ?? 'UNAVAILABLE',
        fundingRate: fr?.funding_rate ?? null,
        annualizedFunding: fr?.annualized_rate ?? null,
        status: m.data_status,
      };
    });

    return { rows: combined, avgPrice: avgPx, priceSpreadPct: spreadPct };
  }, [markets, openInterest, funding]);

  return (
    <section id="exchange-comparison" className="terminal-card p-4 lg:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <GitCompare className="h-4 w-4 text-[#00d4ff]" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Cross-Exchange Comparison — {symbol}
            </h3>
            <p className="text-[10px] text-slate-400">
              Binance Futures vs Bybit vs OKX normalized metrics (USD notional &amp; 8h funding)
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3 text-xs">
          {avgPrice !== null && (
            <span className="font-mono-num text-slate-300">
              Mean: <strong className="text-slate-100">${formatPrice(avgPrice)}</strong>
            </span>
          )}
          {priceSpreadPct !== null && (
            <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono-num text-[11px] text-cyan-300">
              Cross-Venue Divergence: {priceSpreadPct.toFixed(3)}%
            </span>
          )}
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-800/80">
        <table className="w-full min-w-[680px] text-left text-xs">
          <thead className="bg-[#111827] text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            <tr>
              <th className="px-3 py-2.5">Exchange</th>
              <th className="px-3 py-2.5">Status</th>
              <th className="px-3 py-2.5 text-right">Last Price</th>
              <th className="px-3 py-2.5 text-right">vs Mean</th>
              <th className="px-3 py-2.5 text-right">24h Change</th>
              <th className="px-3 py-2.5 text-right">24h Vol (USD)</th>
              <th className="px-3 py-2.5 text-right">Open Interest (USD)</th>
              <th className="px-3 py-2.5 text-right">Funding (8h / APR)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70 font-mono-num">
            {rows.map((r) => (
              <tr key={r.exchange} className="hover:bg-slate-800/35">
                <td className="px-3 py-2.5 font-sans font-bold uppercase text-slate-100">
                  {r.exchange}
                </td>
                <td className="px-3 py-2.5">
                  <StatusBadge status={r.status} compact />
                </td>
                <td className="px-3 py-2.5 text-right text-slate-100">
                  {r.price !== null ? `$${formatPrice(r.price)}` : 'UNAVAILABLE'}
                </td>
                <td className="px-3 py-2.5 text-right">
                  {r.diffBps !== null ? (
                    <span
                      className={
                        Math.abs(r.diffBps) > 8
                          ? 'text-amber-300'
                          : 'text-slate-300'
                      }
                    >
                      {r.diffBps >= 0 ? '+' : ''}
                      {r.diffBps.toFixed(1)} bps
                    </span>
                  ) : (
                    '—'
                  )}
                </td>
                <td
                  className={`px-3 py-2.5 text-right ${
                    (r.change24h ?? 0) >= 0 ? 'text-emerald-300' : 'text-rose-300'
                  }`}
                >
                  {r.change24h !== null ? formatPct(r.change24h) : '—'}
                </td>
                <td className="px-3 py-2.5 text-right text-slate-200">
                  {formatCompactUSD(r.volume24h)}
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div className="text-slate-100">{formatCompactUSD(r.oiUsd)}</div>
                  {r.oiStatus === 'ESTIMATED' && (
                    <span className="text-[9px] text-violet-300">ESTIMATED USD</span>
                  )}
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div
                    className={
                      (r.fundingRate ?? 0) >= 0 ? 'text-amber-300' : 'text-cyan-300'
                    }
                  >
                    {formatFundingRate(r.fundingRate)}
                  </div>
                  <div className="text-[10px] text-slate-500">
                    {r.annualizedFunding !== null ? `${r.annualizedFunding.toFixed(1)}% APR` : '—'}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-3 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[10px] text-slate-400">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#00d4ff]" />
        <span>
          Normalization note: Raw contract counts differ across USDT-margined linear contracts and
          OKX SWAP contracts. Open Interest and 24h Volume are normalized to USD notional before
          cross-exchange comparison; failed venues show UNAVAILABLE rather than stale carryover.
        </span>
      </div>
    </section>
  );
};

export default ExchangeCompare;
