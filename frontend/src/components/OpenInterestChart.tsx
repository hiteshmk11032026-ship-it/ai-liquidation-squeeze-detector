import React, { useMemo } from 'react';
import { HelpCircle, Layers } from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type {
  HistoryResponse,
  OpenInterestAggregateResponse,
} from '../types';
import { formatCompactUSD, formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface OpenInterestChartProps {
  symbol: string;
  openInterest: OpenInterestAggregateResponse | null;
  history: HistoryResponse | null;
  priceChangePct?: number | null;
}

export const OpenInterestChart: React.FC<OpenInterestChartProps> = ({
  symbol,
  openInterest,
  history,
  priceChangePct,
}) => {
  const { series, oiDeltaPct } = useMemo(() => {
    const pts = (history?.data ?? []).filter((d) => d.open_interest_value !== null);
    // Group by timestamp rounding to minute so multi-exchange rows sum cleanly
    const byTs = new Map<string, { ts: string; totalOiUsd: number; price: number }>();
    for (const p of pts) {
      if (!p.timestamp || !p.open_interest_value) continue;
      const d = new Date(p.timestamp);
      const key = `${d.getHours().toString().padStart(2, '0')}:${d
        .getMinutes()
        .toString()
        .padStart(2, '0')}`;
      const existing = byTs.get(key);
      if (existing) {
        existing.totalOiUsd += p.open_interest_value;
      } else {
        byTs.set(key, {
          ts: key,
          totalOiUsd: p.open_interest_value,
          price: p.price ?? 0,
        });
      }
    }
    const list = Array.from(byTs.values()).slice(-30);
    let delta: number | null = null;
    if (list.length >= 2 && list[0].totalOiUsd > 0) {
      delta =
        ((list[list.length - 1].totalOiUsd - list[0].totalOiUsd) / list[0].totalOiUsd) * 100;
    }
    return { series: list, oiDeltaPct: delta };
  }, [history]);

  // OI vs Price careful interpretation (Master Prompt §5)
  const interpretation = useMemo(() => {
    if (priceChangePct === null || priceChangePct === undefined || oiDeltaPct === null) {
      return 'Observing cross-exchange Open Interest snapshots. Awaiting multi-point delta to contextualize Price vs OI regimes.';
    }
    const pxUp = priceChangePct >= 0;
    const oiUp = oiDeltaPct >= 0;
    if (pxUp && oiUp) {
      return 'Price rising + OI rising: new leveraged positions may be entering during upward movement (interpretation, not guarantee).';
    }
    if (!pxUp && oiUp) {
      return 'Price falling + OI rising: new positions may be entering during weakness (possible short buildup or knife-catching; not conclusive).';
    }
    if (pxUp && !oiUp) {
      return 'Price rising + OI falling: existing position closures (including short covering) may be contributing to the move.';
    }
    return 'Price falling + OI falling: existing positions may be closing or unwinding during weakness.';
  }, [priceChangePct, oiDeltaPct]);

  return (
    <div className="terminal-card flex flex-col justify-between p-4">
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[#8b5cf6]" />
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                {symbol} Open Interest Telemetry
              </h3>
              <p className="text-[10px] text-slate-400">
                Outstanding open contracts (USD normalized) ≠ Trading Volume
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className="font-mono-num text-sm font-bold text-slate-100">
              {formatCompactUSD(openInterest?.total_open_interest_value)}
            </span>
            <StatusBadge status={openInterest?.data_status || 'UNAVAILABLE'} compact />
          </div>
        </div>

        {/* Per-Exchange OI Normalized Pills */}
        <div className="mb-3 grid grid-cols-3 gap-2">
          {(openInterest?.exchanges ?? []).map((ex) => (
            <div
              key={ex.exchange}
              className="rounded-lg border border-slate-800 bg-[#0b0f17]/75 px-2.5 py-2"
            >
              <div className="flex items-center justify-between gap-1">
                <span className="text-[10px] font-bold uppercase text-slate-300">
                  {ex.exchange}
                </span>
                <StatusBadge status={ex.data_status} compact />
              </div>
              <div className="mt-1 font-mono-num text-xs font-semibold text-slate-100">
                {formatCompactUSD(ex.open_interest_value)}
              </div>
              <div className="truncate font-mono-num text-[10px] text-slate-500">
                {ex.open_interest !== null
                  ? `${ex.open_interest.toLocaleString(undefined, { maximumFractionDigits: 0 })} qty`
                  : 'No contracts'}
              </div>
            </div>
          ))}
        </div>

        {/* Historical OI Area Chart */}
        <div className="h-[165px] w-full">
          {series.length === 0 ? (
            <div className="flex h-full items-center justify-center rounded-lg border border-slate-800/80 bg-[#0d1320] text-xs text-slate-400">
              Historical OI curve accumulates as live snapshots persist ({formatShortTime(openInterest?.timestamp)}).
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 6, right: 8, left: -8, bottom: 0 }}>
                <defs>
                  <linearGradient id="oiGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.4} />
                    <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" />
                <XAxis
                  dataKey="ts"
                  tick={{ fill: '#64748b', fontSize: 10 }}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={16}
                />
                <YAxis
                  tick={{ fill: '#64748b', fontSize: 10 }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v: number) => `$${(v / 1e9).toFixed(1)}B`}
                />
                <Tooltip
                  formatter={(value: number) => [formatCompactUSD(value), 'Total OI (USD)']}
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: 'rgba(139, 92, 246, 0.35)',
                    borderRadius: 8,
                    fontSize: 11,
                    color: '#e2e8f0',
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="totalOiUsd"
                  stroke="#8b5cf6"
                  fill="url(#oiGrad)"
                  strokeWidth={2}
                />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* Price vs OI Context Box */}
      <div className="mt-3 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[11px] text-slate-300">
        <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-violet-400" />
        <span>
          {interpretation}
          {oiDeltaPct !== null && (
            <strong className="ml-1 font-mono-num text-violet-300">
              (Sample OI Δ: {oiDeltaPct >= 0 ? '+' : ''}
              {oiDeltaPct.toFixed(2)}%)
            </strong>
          )}
        </span>
      </div>
    </div>
  );
};

export default OpenInterestChart;
