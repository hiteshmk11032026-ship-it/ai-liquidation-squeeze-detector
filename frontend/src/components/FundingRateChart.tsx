import React, { useMemo } from 'react';
import { Percent } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { FundingAggregateResponse } from '../types';
import { formatFundingRate, formatPct, formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface FundingRateChartProps {
  symbol: string;
  funding: FundingAggregateResponse | null;
}

export const FundingRateChart: React.FC<FundingRateChartProps> = ({ symbol, funding }) => {
  const chartData = useMemo(() => {
    return (funding?.exchanges ?? []).map((ex) => ({
      exchange: ex.exchange.toUpperCase(),
      ratePct: ex.funding_rate !== null ? Number((ex.funding_rate * 100).toFixed(4)) : 0,
      rawRate: ex.funding_rate,
      annualized: ex.annualized_rate,
      nextTime: ex.next_funding_time,
      status: ex.data_status,
    }));
  }, [funding]);

  return (
    <div className="terminal-card flex flex-col justify-between p-4">
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Percent className="h-4 w-4 text-[#00f5d4]" />
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                {symbol} Perpetual Funding Rates
              </h3>
              <p className="text-[10px] text-slate-400">
                8h Funding % across venues (negative = shorts pay longs)
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className="font-mono-num text-xs font-bold text-cyan-300">
              Avg: {formatFundingRate(funding?.avg_funding_rate)}
            </span>
            <StatusBadge status={funding?.data_status || 'UNAVAILABLE'} compact />
          </div>
        </div>

        <div className="h-[180px] w-full">
          {chartData.every((d) => d.rawRate === null) ? (
            <div className="flex h-full items-center justify-center rounded-lg border border-slate-800/80 bg-[#0d1320] text-xs text-slate-400">
              Funding rates currently unavailable for {symbol}.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" />
                <XAxis
                  dataKey="exchange"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fill: '#64748b', fontSize: 10 }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v: number) => `${v.toFixed(3)}%`}
                />
                <ReferenceLine y={0} stroke="rgba(148,163,184,0.35)" />
                <Tooltip
                  formatter={(value: number) => [`${value.toFixed(4)}%`, '8h Funding Rate']}
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: 'rgba(0, 245, 212, 0.35)',
                    borderRadius: 8,
                    fontSize: 11,
                    color: '#e2e8f0',
                  }}
                />
                <Bar dataKey="ratePct" radius={[4, 4, 0, 0]} maxBarSize={56}>
                  {chartData.map((entry) => (
                    <Cell
                      key={entry.exchange}
                      fill={
                        entry.rawRate === null
                          ? '#475569'
                          : entry.ratePct >= 0
                            ? '#f59e0b'
                            : '#00f5d4'
                      }
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* Per-venue funding table */}
      <div className="mt-3 grid grid-cols-3 gap-2">
        {chartData.map((d) => (
          <div
            key={d.exchange}
            className="rounded-lg border border-slate-800 bg-[#0b0f17]/75 px-2.5 py-2"
          >
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-bold text-slate-300">{d.exchange}</span>
              <StatusBadge status={d.status} compact />
            </div>
            <div className="mt-1 font-mono-num text-xs font-semibold text-slate-100">
              {formatFundingRate(d.rawRate)}
            </div>
            <div className="text-[10px] text-slate-500">
              APR: {d.annualized !== null ? formatPct(d.annualized, 1) : '—'} • Next:{' '}
              {formatShortTime(d.nextTime)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export default FundingRateChart;
