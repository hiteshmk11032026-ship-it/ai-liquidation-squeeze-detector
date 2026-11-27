import React, { useEffect, useRef } from 'react';
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
} from 'lightweight-charts';
import { CandlestickChart } from 'lucide-react';
import type { KlinesResponse } from '../types';
import {
  CANDLESTICK_STYLE,
  DARK_CHART_OPTIONS,
  VOLUME_HISTOGRAM_STYLE,
} from '../charts/chartConfig';
import { formatPrice, toLightweightCandles } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface PriceChartProps {
  title: string;
  symbol: string;
  klines: KlinesResponse | null;
  loading?: boolean;
  height?: number;
  highlight?: boolean;
}

export const PriceChart: React.FC<PriceChartProps> = ({
  title,
  symbol,
  klines,
  loading = false,
  height = 300,
  highlight = false,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);

  // Initialize TradingView Lightweight Chart ONCE
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      ...DARK_CHART_OPTIONS,
      width: el.clientWidth,
      height,
    });

    const candleSeries = chart.addCandlestickSeries(CANDLESTICK_STYLE);
    const volumeSeries = chart.addHistogramSeries(VOLUME_HISTOGRAM_STYLE);
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        if (w > 0 && chartRef.current) {
          chartRef.current.applyOptions({ width: w, height });
        }
      }
    });
    resizeObserver.observe(el);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, [height]);

  // Efficiently update series data without recreating chart instance
  useEffect(() => {
    if (!candleSeriesRef.current || !volumeSeriesRef.current) return;
    const candles = klines?.candles ?? [];
    if (candles.length === 0) {
      candleSeriesRef.current.setData([]);
      volumeSeriesRef.current.setData([]);
      return;
    }
    const { bars, volumes } = toLightweightCandles(candles);
    candleSeriesRef.current.setData(bars);
    volumeSeriesRef.current.setData(volumes);
    chartRef.current?.timeScale().fitContent();
  }, [klines]);

  const latest =
    klines?.candles && klines.candles.length > 0
      ? klines.candles[klines.candles.length - 1]
      : null;

  return (
    <div
      className={`p-4 ${
        highlight ? 'terminal-card-glow' : 'terminal-card'
      } flex flex-col`}
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <CandlestickChart className="h-4 w-4 text-[#00d4ff]" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
            {title}
          </h3>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono-num text-[10px] text-slate-300">
            {klines?.exchange ? klines.exchange.toUpperCase() : 'AUTO'} •{' '}
            {klines?.interval || '1h'}
          </span>
        </div>

        <div className="flex items-center gap-2.5">
          {latest && (
            <div className="hidden items-center gap-2 font-mono-num text-[11px] text-slate-400 sm:flex">
              <span>O:{formatPrice(latest.open)}</span>
              <span>H:{formatPrice(latest.high)}</span>
              <span>L:{formatPrice(latest.low)}</span>
              <span
                className={
                  latest.close >= latest.open ? 'text-emerald-300' : 'text-rose-300'
                }
              >
                C:{formatPrice(latest.close)}
              </span>
            </div>
          )}
          <StatusBadge status={klines?.data_status || 'UNAVAILABLE'} compact />
        </div>
      </div>

      <div className="relative w-full overflow-hidden rounded-lg border border-slate-800/80 bg-[#0d1320]">
        <div ref={containerRef} className="w-full" style={{ height }} />

        {(!klines || klines.candles.length === 0) && (
          <div className="absolute inset-0 flex items-center justify-center bg-[#0d1320]/85 text-xs text-slate-400">
            {loading
              ? `Loading ${symbol} candlestick data...`
              : `No live candlestick feed available for ${symbol}.`}
          </div>
        )}
      </div>
    </div>
  );
};

export default PriceChart;
