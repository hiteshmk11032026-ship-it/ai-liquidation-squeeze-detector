import React, { useMemo } from 'react';
import { Zap } from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { KlinesResponse } from '../types';
import { parseUtcDate } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface MomentumChartProps {
  symbol: string;
  klines: KlinesResponse | null;
}

export const MomentumChart: React.FC<MomentumChartProps> = ({ symbol, klines }) => {
  const rows = useMemo(() => {
    const candles = klines?.candles ?? [];
    if (candles.length < 2) return [];
    return candles.slice(-36).map((c, idx, arr) => {
      const lookbackIdx = Math.max(0, idx - 3);
      const refClose = arr[lookbackIdx].close;
      const momPct = refClose > 0 ? ((c.close - refClose) / refClose) * 100 : 0;
      const rangePct = c.close > 0 ? ((c.high - c.low) / c.close) * 100 : 0;
      const d = parseUtcDate(c.timestamp);
      return {
        time: !d
          ? ''
          : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        momentumPct: Number(momPct.toFixed(3)),
        volatilityPct: Number(rangePct.toFixed(3)),
      };
    });
  }, [klines]);

  return (
    <div className="terminal-card flex flex-col p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Zap className="h-4 w-4 text-violet-400" />
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              {symbol} Price Momentum &amp; Bar Volatility
            </h3>
            <p className="text-[10px] text-slate-400">
              3-bar rolling price change % and intrabar high-low volatility %
            </p>
          </div>
        </div>
        <StatusBadge status={klines?.data_status || 'UNAVAILABLE'} compact />
      </div>

      <div className="h-[220px] w-full">
        {rows.length === 0 ? (
          <div className="flex h-full items-center justify-center rounded-lg border border-slate-800/80 bg-[#0d1320] text-xs text-slate-400">
            Insufficient candle history for momentum telemetry.
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={rows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
              <defs>
                <linearGradient id="momGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#00d4ff" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#00d4ff" stopOpacity={0.02} />
                </linearGradient>
              </defs>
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
                tickFormatter={(v: number) => `${v.toFixed(1)}%`}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#0f172a',
                  borderColor: 'rgba(139, 92, 246, 0.35)',
                  borderRadius: 8,
                  fontSize: 11,
                  color: '#e2e8f0',
                }}
              />
              <ReferenceLine y={0} stroke="rgba(148,163,184,0.35)" strokeDasharray="3 3" />
              <Area
                type="monotone"
                dataKey="momentumPct"
                name="3-Bar Momentum %"
                stroke="#00d4ff"
                fill="url(#momGrad)"
                strokeWidth={2}
              />
              <Area
                type="monotone"
                dataKey="volatilityPct"
                name="Bar Volatility %"
                stroke="#8b5cf6"
                fill="transparent"
                strokeWidth={1.5}
                strokeDasharray="4 2"
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
};

export default MomentumChart;
