import type { CandlestickData, HistogramData, UTCTimestamp } from 'lightweight-charts';
import type { CandleData, DataStatus } from '../types';

export function parseUtcDate(ts: string | Date | null | undefined): Date | null {
  if (!ts) return null;
  if (ts instanceof Date) return Number.isNaN(ts.getTime()) ? null : ts;
  const raw = String(ts).trim();
  if (!raw) return null;
  // SQLite-backed ORM rows omit timezone suffix; treat naive ISO datetimes as UTC
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  const normalized = !hasTz && raw.includes('T') ? `${raw}Z` : raw;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function toLightweightCandles(candles: CandleData[]): {
  bars: CandlestickData<UTCTimestamp>[];
  volumes: HistogramData<UTCTimestamp>[];
} {
  const byTime = new Map<number, CandleData>();
  for (const c of candles) {
    const d = parseUtcDate(c.timestamp);
    if (!d) continue;
    const sec = Math.floor(d.getTime() / 1000);
    byTime.set(sec, c);
  }

  const sortedTimes = Array.from(byTime.keys()).sort((a, b) => a - b);
  const bars: CandlestickData<UTCTimestamp>[] = [];
  const volumes: HistogramData<UTCTimestamp>[] = [];

  for (const sec of sortedTimes) {
    const c = byTime.get(sec)!;
    const t = sec as UTCTimestamp;
    bars.push({
      time: t,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    });
    volumes.push({
      time: t,
      value: c.volume,
      color: c.close >= c.open ? 'rgba(16, 185, 129, 0.30)' : 'rgba(239, 68, 68, 0.30)',
    });
  }

  return { bars, volumes };
}

export function formatPrice(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return 'UNAVAILABLE';
  if (value >= 1000) {
    return value.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }
  if (value >= 10) {
    return value.toLocaleString('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 3,
    });
  }
  return value.toLocaleString('en-US', {
    minimumFractionDigits: 4,
    maximumFractionDigits: 4,
  });
}

export function formatCompactUSD(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return 'UNAVAILABLE';
  const abs = Math.abs(value);
  const sign = value < 0 ? '-' : '';
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(2)}`;
}

export function formatPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return 'N/A';
  const prefix = value > 0 ? '+' : '';
  return `${prefix}${value.toFixed(digits)}%`;
}

export function formatFundingRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || Number.isNaN(rate)) return 'UNAVAILABLE';
  const pct = rate * 100;
  const prefix = pct > 0 ? '+' : '';
  return `${prefix}${pct.toFixed(4)}%`;
}

export function formatShortTime(ts: string | Date | null | undefined): string {
  const d = parseUtcDate(ts);
  if (!d) return '—';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function formatShortDateTime(ts: string | null | undefined): string {
  const d = parseUtcDate(ts);
  if (!d) return '—';
  return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${d.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return 'Active';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.round((seconds % 3600) / 60);
  return `${hrs}h ${mins}m`;
}

export const DATA_STATUS_META: Record<
  DataStatus,
  { label: string; badgeClass: string; dotClass: string }
> = {
  LIVE: {
    label: 'LIVE',
    badgeClass: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    dotClass: 'bg-emerald-400',
  },
  EXCHANGE_REPORTED: {
    label: 'EXCHANGE REPORTED',
    badgeClass: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
    dotClass: 'bg-cyan-400',
  },
  DELAYED: {
    label: 'DELAYED',
    badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    dotClass: 'bg-amber-400',
  },
  STALE: {
    label: 'STALE',
    badgeClass: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
    dotClass: 'bg-orange-400',
  },
  ESTIMATED: {
    label: 'ESTIMATED',
    badgeClass: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
    dotClass: 'bg-violet-400',
  },
  UNAVAILABLE: {
    label: 'UNAVAILABLE',
    badgeClass: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    dotClass: 'bg-rose-400',
  },
  SIMULATED: {
    label: 'SIMULATED',
    badgeClass: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
    dotClass: 'bg-slate-400',
  },
};
