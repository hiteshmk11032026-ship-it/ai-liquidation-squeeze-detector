import React, { useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Gauge,
  Info,
  Scale,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import type { PressureAnalysis, WSSymbolData } from '../types';
import { formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface LiveSignalProps {
  symbol: string;
  exchange: string;
  pressure: PressureAnalysis | null;
  wsData?: WSSymbolData;
  loading: boolean;
  error: string | null;
}

export const LiveSignal: React.FC<LiveSignalProps> = ({
  symbol,
  exchange,
  pressure,
  wsData,
  loading,
  error,
}) => {
  const [expanded, setExpanded] = useState(true);

  const direction = wsData?.direction || pressure?.direction || 'NEUTRAL / MIXED CONDITIONS';
  const buyingScore = wsData?.buying_score ?? pressure?.buying_score ?? 0;
  const sellingScore = wsData?.selling_score ?? pressure?.selling_score ?? 0;
  const strength =
    wsData && wsData.direction !== pressure?.direction
      ? Math.round(Math.abs(buyingScore - sellingScore))
      : (pressure?.strength ?? Math.round(Math.abs(buyingScore - sellingScore)));
  const rawConf = pressure?.confidence ?? 0;
  const confidencePct = Math.round(rawConf <= 1 ? rawConf * 100 : rawConf);
  const status = wsData?.data_status || pressure?.data_status || 'UNAVAILABLE';
  const netScore = wsData?.net_score ?? pressure?.net_score ?? (buyingScore - sellingScore);

  const isBuying = direction === 'BUYING PRESSURE HIGHER';
  const isSelling = direction === 'SELLING PRESSURE HIGHER';

  const theme = isBuying
    ? {
        border: 'border-emerald-500/35',
        bg: 'from-emerald-950/35 via-[#111927] to-[#0d1421]',
        pill: 'border-emerald-400/40 bg-emerald-500/15 text-emerald-300',
        headline: 'text-emerald-300',
        glow: 'shadow-[0_0_40px_-12px_rgba(16,185,129,0.28)]',
        Icon: TrendingUp,
      }
    : isSelling
      ? {
          border: 'border-rose-500/35',
          bg: 'from-rose-950/35 via-[#111927] to-[#0d1421]',
          pill: 'border-rose-400/40 bg-rose-500/15 text-rose-300',
          headline: 'text-rose-300',
          glow: 'shadow-[0_0_40px_-12px_rgba(244,63,94,0.28)]',
          Icon: TrendingDown,
        }
      : {
          border: 'border-amber-500/30',
          bg: 'from-amber-950/25 via-[#111927] to-[#0d1421]',
          pill: 'border-amber-400/35 bg-amber-500/15 text-amber-300',
          headline: 'text-amber-300',
          glow: 'shadow-[0_0_40px_-14px_rgba(245,158,11,0.20)]',
          Icon: Scale,
        };

  const DirectionIcon = theme.Icon;

  return (
    <section
      id="overview"
      className={`rounded-2xl border bg-gradient-to-br p-5 transition-all lg:p-6 ${theme.border} ${theme.bg} ${theme.glow}`}
    >
      {/* Top Meta Row */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 rounded-md border border-[#00d4ff]/30 bg-[#00d4ff]/10 px-2.5 py-1 text-[11px] font-bold uppercase tracking-wider text-[#00d4ff]">
            <Gauge className="h-3.5 w-3.5" /> Live Market Signal
          </span>
          <span className="font-mono-num text-xs font-semibold text-slate-300">
            {symbol} • {exchange ? exchange.toUpperCase() : 'MULTI-EXCHANGE AGGREGATE'}
          </span>
          <StatusBadge status={status} />
        </div>

        <div className="flex items-center gap-4 text-xs text-slate-400">
          <span>
            Confidence:{' '}
            <strong className="font-mono-num text-slate-200">{confidencePct}%</strong>
          </span>
          <span>
            Updated:{' '}
            <strong className="font-mono-num text-slate-200">
              {formatShortTime(pressure?.timestamp)}
            </strong>
          </span>
        </div>
      </div>

      {/* Main Signal Asymmetric Layout */}
      {loading && !pressure ? (
        <div className="py-10 text-center text-sm text-slate-400">
          Computing multi-indicator orderflow and derivatives signal for {symbol}...
        </div>
      ) : error && !pressure ? (
        <div className="mt-4 flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>Unable to load pressure signal: {error}</span>
        </div>
      ) : (
        <>
          <div className="mt-5 grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* Primary Condition Headline */}
            <div className="flex flex-col justify-between xl:col-span-5">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-widest text-slate-400">
                  Current Detected Market Pressure State
                </div>
                <div className="mt-2 flex items-center gap-3">
                  <div
                    className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border ${theme.pill}`}
                  >
                    <DirectionIcon className="h-6 w-6" />
                  </div>
                  <div>
                    <h2
                      className={`text-xl font-extrabold tracking-tight sm:text-2xl ${theme.headline}`}
                    >
                      {direction}
                    </h2>
                    <div className="mt-1 flex items-center gap-3 text-xs text-slate-400">
                      <span>
                        Signal Strength:{' '}
                        <strong className="font-mono-num text-slate-100">
                          {strength.toFixed(1)} / 100
                        </strong>
                      </span>
                      <span>•</span>
                      <span>
                        Net Score:{' '}
                        <strong className="font-mono-num text-slate-100">
                          {netScore > 0 ? `+${netScore.toFixed(1)}` : netScore.toFixed(1)}
                        </strong>
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              <p className="mt-4 rounded-xl border border-slate-800/80 bg-[#0b0f17]/70 p-3.5 text-xs leading-relaxed text-slate-300">
                {(pressure?.data_status !== 'UNAVAILABLE' && pressure?.explanation) ||
                  `Live multi-exchange stream active for ${symbol} (Buying ${buyingScore.toFixed(
                    1
                  )} vs Selling ${sellingScore.toFixed(1)}). Waiting for next detailed attribution snapshot.`}
              </p>
            </div>

            {/* Buying vs Selling Score Gauges */}
            <div className="flex flex-col justify-center gap-4 rounded-xl border border-slate-800/80 bg-[#0b0f17]/60 p-4 xl:col-span-7">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {/* Buying Pressure Score */}
                <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3.5">
                  <div className="flex items-baseline justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                      Buying Pressure Score
                    </span>
                    <span className="font-mono-num text-2xl font-bold text-emerald-300">
                      {buyingScore.toFixed(1)}
                      <span className="text-xs font-normal text-slate-400">/100</span>
                    </span>
                  </div>
                  <div className="mt-2.5 h-2.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-[#00f5d4] transition-all duration-500"
                      style={{ width: `${Math.min(100, Math.max(0, buyingScore))}%` }}
                    />
                  </div>
                  <div className="mt-1.5 text-[11px] text-slate-400">
                    Aggressive bid absorption &amp; positive momentum
                  </div>
                </div>

                {/* Selling Pressure Score */}
                <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 p-3.5">
                  <div className="flex items-baseline justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-rose-300">
                      Selling Pressure Score
                    </span>
                    <span className="font-mono-num text-2xl font-bold text-rose-300">
                      {sellingScore.toFixed(1)}
                      <span className="text-xs font-normal text-slate-400">/100</span>
                    </span>
                  </div>
                  <div className="mt-2.5 h-2.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-orange-500 to-rose-500 transition-all duration-500"
                      style={{ width: `${Math.min(100, Math.max(0, sellingScore))}%` }}
                    />
                  </div>
                  <div className="mt-1.5 text-[11px] text-slate-400">
                    Aggressive ask hitting &amp; downside pressure
                  </div>
                </div>
              </div>

              {/* Mandatory Non-Prediction Disclaimer */}
              <div className="flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 text-[11px] text-slate-400">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#00d4ff]" />
                <span>
                  {pressure?.disclaimer ||
                    'Indicator scores reflect relative current market conditions, NOT a probability of future price movement or investment advice.'}
                </span>
              </div>
            </div>
          </div>

          {/* Expandable Contributing Indicators Matrix */}
          <div className="mt-4 border-t border-slate-800/70 pt-3">
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="flex w-full items-center justify-between text-left text-xs font-semibold uppercase tracking-wider text-slate-300 hover:text-[#00d4ff]"
            >
              <span>
                Contributing Weighted Indicators ({pressure?.indicators?.length ?? 0})
              </span>
              {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>

            {expanded && pressure?.indicators && pressure.indicators.length > 0 && (
              <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
                {pressure.indicators.map((ind) => {
                  const isBuyInd = ind.signal.toUpperCase().includes('BUYING');
                  const isSellInd = ind.signal.toUpperCase().includes('SELLING');
                  const shortSig = isBuyInd ? 'BUYING' : isSellInd ? 'SELLING' : 'NEUTRAL';
                  const sigColor = isBuyInd
                    ? 'text-emerald-300 border-emerald-500/25 bg-emerald-500/5'
                    : isSellInd
                      ? 'text-rose-300 border-rose-500/25 bg-rose-500/5'
                      : 'text-amber-300 border-amber-500/20 bg-amber-500/5';

                  return (
                    <div
                      key={ind.name}
                      className="flex flex-col justify-between rounded-lg border border-slate-800/90 bg-[#0b0f17]/80 p-3"
                    >
                      <div className="flex items-start justify-between gap-1">
                        <span className="text-[11px] font-semibold capitalize text-slate-200">
                          {ind.name.replace(/_/g, ' ')}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono-num text-[9px] font-bold ${sigColor}`}
                        >
                          {shortSig}
                        </span>
                      </div>

                      <div className="my-2 font-mono-num text-xs font-medium text-cyan-200">
                        {ind.raw_metric || ind.value.toFixed(2)}
                      </div>

                      <div className="flex items-center justify-between text-[10px] text-slate-400">
                        <span>Wt {(ind.weight * 100).toFixed(0)}%</span>
                        <span className="font-mono-num text-slate-300">
                          Score {ind.score > 0 ? `+${ind.score.toFixed(0)}` : ind.score.toFixed(0)}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
};

export default LiveSignal;
