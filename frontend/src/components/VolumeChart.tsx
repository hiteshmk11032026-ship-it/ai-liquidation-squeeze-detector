import React, { useMemo } from 'react';
import { BarChart3 } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { KlinesResponse } from '../types';
import { parseUtcDate } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface VolumeChartProps {
  symbol: string;
  klines: KlinesResponse | null;
}

export const VolumeChart: React.FC<VolumeChartProps> = ({ symbol, klines }) => {
  const { rows, hasTakerSplit } = useMemo(() => {
    const candles = (klines?.candles ?? []).slice(-32);
    const hasSplit = candles.some(
      (c) => c.taker_buy_volume !== null && c.taker_sell_volume !== null
    );
    const mapped = candles.map((c) => {
      const d = parseUtcDate(c.timestamp);
      const label = !d
        ? ''
        : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      return {
        time: label,
        buyVol: c.taker_buy_volume ?? (c.close >= c.open ? c.volume : 0),
        sellVol: c.taker_sell_volume ?? (c.close < c.open ? c.volume : 0),
        totalVol: c.volume,
      };
    });
    return { rows: mapped, hasTakerSplit: hasSplit };
  }, [klines]);

  return (
    <div className="terminal-card flex flex-col p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <BarChart3 className="h-4 w-4 text-[#00f5d4]" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              {symbol} Volume Breakdown
            </h3>
            <p className="text-[10px] text-slate-400">
              {hasTakerSplit
                ? 'Exchange-reported Taker Buy vs Taker Sell base volume'
                : 'Total bar volume colored by candle close vs open'}
            </p>
          </div>
        </div>
        <StatusBadge status={klines?.data_status || 'UNAVAILABLE'} compact />
      </div>

      <div className="h-[220px] w-full">
        {rows.length === 0 ? (
          <div className="flex h-full items-center justify-center rounded-lg border border-slate-800/80 bg-[#0d1320] text-xs text-slate-400">
            Volume series unavailable for {symbol}.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.08)" />
              <XAxis
                dataKey="time"
                tick={{ fill: '#64748b', fontSize: 10 }}
                axisLine={{ stroke: 'rgba(148,163,184,0.15)' }}
                tickLine={false}
                minTickGap={18}
              />
              <YAxis
                tick={{ fill: '#64748b', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(v: number) =>
                  v >= 1000 ? `${(v / 1000).toFixed(1)}K` : v.toFixed(1)
                }
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#0f172a',
                  borderColor: 'rgba(0, 212, 255, 0.3)',
                  borderRadius: 8,
                  fontSize: 11,
                  color: '#e2e8f0',
                }}
              />
              <Bar dataKey="buyVol" name="Buy Vol" stackId="v" fill="#10b981" radius={[2, 2, 0, 0]} />
              <Bar dataKey="sellVol" name="Sell Vol" stackId="v" fill="#ef4444" radius={[2, 2, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
};

export default VolumeChart;
