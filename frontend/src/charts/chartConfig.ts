import type { DeepPartial, ChartOptions, CandlestickSeriesOptions, HistogramSeriesOptions } from 'lightweight-charts';
import { ColorType, CrosshairMode } from 'lightweight-charts';

export const DARK_CHART_OPTIONS: DeepPartial<ChartOptions> = {
  layout: {
    background: { type: ColorType.Solid, color: '#0d1320' },
    textColor: '#94a3b8',
    fontFamily: "'JetBrains Mono', ui-monospace, monospace",
    fontSize: 11,
  },
  grid: {
    vertLines: { color: 'rgba(148, 163, 184, 0.06)' },
    horzLines: { color: 'rgba(148, 163, 184, 0.06)' },
  },
  crosshair: {
    mode: CrosshairMode.Normal,
    vertLine: {
      color: 'rgba(0, 212, 255, 0.4)',
      width: 1,
      style: 2,
      labelBackgroundColor: '#1e293b',
    },
    horzLine: {
      color: 'rgba(0, 212, 255, 0.4)',
      width: 1,
      style: 2,
      labelBackgroundColor: '#1e293b',
    },
  },
  rightPriceScale: {
    borderColor: 'rgba(148, 163, 184, 0.14)',
    scaleMargins: { top: 0.08, bottom: 0.24 },
  },
  timeScale: {
    borderColor: 'rgba(148, 163, 184, 0.14)',
    timeVisible: true,
    secondsVisible: false,
  },
};

export const CANDLESTICK_STYLE: DeepPartial<CandlestickSeriesOptions> = {
  upColor: '#10b981',
  downColor: '#ef4444',
  borderVisible: false,
  wickUpColor: '#34d399',
  wickDownColor: '#f87171',
};

export const VOLUME_HISTOGRAM_STYLE: DeepPartial<HistogramSeriesOptions> = {
  color: 'rgba(0, 212, 255, 0.28)',
  priceFormat: { type: 'volume' },
  priceScaleId: '',
};
