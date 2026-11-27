import React from 'react';
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  BarChart2,
  Coins,
  Layers,
  Percent,
} from 'lucide-react';
import type { MarketOverviewResponse, WSSymbolData } from '../types';
import {
  formatCompactUSD,
  formatFundingRate,
  formatPct,
  formatPrice,
} from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface MarketOverviewProps {
  overview: MarketOverviewResponse | null;
  wsSymbols: Record<string, WSSymbolData>;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  searchQuery: string;
  loading: boolean;
}

export const MarketOverview: React.FC<MarketOverviewProps> = ({
  overview,
  wsSymbols,
  selectedSymbol,
  onSelectSymbol,
  searchQuery,
  loading,
}) => {
  const markets = overview?.markets ?? [];
  const btc = markets.find((m) => m.symbol === 'BTCUSDT');
  const eth = markets.find((m) => m.symbol === 'ETHUSDT');
  const activeItem = markets.find((m) => m.symbol === selectedSymbol) || btc || markets[0];

  const getLivePrice = (sym: string, fallback: number | null | undefined) =>
    wsSymbols[sym]?.price ?? fallback ?? null;

  const getLiveChange = (sym: string, fallback: number | null | undefined) =>
    wsSymbols[sym]?.price_change_pct_24h ?? fallback ?? null;

  const getLiveVolume = (sym: string, fallback: number | null | undefined) =>
    wsSymbols[sym]?.volume_24h ?? fallback ?? null;

  const getLiveFunding = (sym: string, fallback: number | null | undefined) =>
    wsSymbols[sym]?.avg_funding_rate ?? fallback ?? null;

  const activePrice = activeItem ? getLivePrice(activeItem.symbol, activeItem.avg_price) : null;
  const activeChange = activeItem
    ? getLiveChange(activeItem.symbol, activeItem.price_change_pct_24h)
    : null;
  const activeVolume = activeItem
    ? getLiveVolume(activeItem.symbol, activeItem.total_volume_24h)
    : null;
  const activeFunding = activeItem
    ? getLiveFunding(activeItem.symbol, activeItem.avg_funding_rate)
    : null;

  const filteredCoins = markets.filter((m) =>
    searchQuery.trim()
      ? m.symbol.toLowerCase().includes(searchQuery.trim().toLowerCase())
      : true
  );

  const renderAnchorCard = (sym: string, label: string, item?: typeof btc) => {
    const px = getLivePrice(sym, item?.avg_price);
    const chg = getLiveChange(sym, item?.price_change_pct_24h);
    const vol = getLiveVolume(sym, item?.total_volume_24h);
    const status = wsSymbols[sym]?.data_status || item?.data_status || 'UNAVAILABLE';
    const isUp = (chg ?? 0) >= 0;
    const isSelected = selectedSymbol === sym;

    return (
      <button
        key={sym}
        type="button"
        onClick={() => onSelectSymbol(sym)}
        className={`terminal-card flex flex-col justify-between p-4 text-left transition hover:border-[#00d4ff]/40 ${
          isSelected ? 'ring-1 ring-[#00d4ff]/45' : ''
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Coins className="h-4 w-4 text-[#00d4ff]" />
            <span className="text-xs font-bold tracking-wider text-slate-200">{label}</span>
          </div>
          <StatusBadge status={status} compact />
        </div>

        <div className="mt-3 flex items-baseline justify-between gap-2">
          <div className="font-mono-num text-2xl font-bold text-slate-50">
            {px !== null ? `$${formatPrice(px)}` : 'UNAVAILABLE'}
          </div>
          {chg !== null && (
            <span
              className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono-num text-xs font-semibold ${
                isUp ? 'bg-emerald-500/15 text-emerald-300' : 'bg-rose-500/15 text-rose-300'
              }`}
            >
              {isUp ? <ArrowUpRight className="h-3.5 w-3.5" /> : <ArrowDownRight className="h-3.5 w-3.5" />}
              {formatPct(chg)}
            </span>
          )}
        </div>

        <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
          <span>24h Vol: {formatCompactUSD(vol)}</span>
          <span>Exchanges: {item?.exchanges_reporting ?? 0}/3</span>
        </div>
      </button>
    );
  };

  return (
    <section id="live-markets" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
            Market Overview &amp; Derivatives Telemetry
          </h2>
          <span className="rounded bg-slate-800/80 px-2 py-0.5 font-mono-num text-[11px] text-[#00d4ff]">
            Focus: {selectedSymbol}
          </span>
        </div>
        {loading && !overview && (
          <span className="text-xs text-slate-400">Fetching cross-exchange telemetry...</span>
        )}
      </div>

      {/* Asymmetric Primary Overview Row: BTC + ETH anchor cards + 4 Focus Derivative Metric Cards */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-6">
        <div className="xl:col-span-1">{renderAnchorCard('BTCUSDT', 'BTC / USDT', btc)}</div>
        <div className="xl:col-span-1">{renderAnchorCard('ETHUSDT', 'ETH / USDT', eth)}</div>

        {/* Selected Symbol 24h Volume */}
        <div className="terminal-card flex flex-col justify-between p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-semibold uppercase tracking-wider">24h Volume ({selectedSymbol.replace('USDT', '')})</span>
            <BarChart2 className="h-4 w-4 text-[#00d4ff]" />
          </div>
          <div className="mt-2 font-mono-num text-xl font-bold text-slate-100">
            {formatCompactUSD(activeVolume)}
          </div>
          <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
            <span>24h Price Δ: {formatPct(activeChange)}</span>
            <StatusBadge status={activeItem?.data_status || 'UNAVAILABLE'} compact />
          </div>
        </div>

        {/* Selected Symbol Total Open Interest */}
        <div className="terminal-card flex flex-col justify-between p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-semibold uppercase tracking-wider">Open Interest (USD)</span>
            <Layers className="h-4 w-4 text-[#8b5cf6]" />
          </div>
          <div className="mt-2 font-mono-num text-xl font-bold text-slate-100">
            {formatCompactUSD(activeItem?.total_open_interest_usd)}
          </div>
          <div className="mt-2 text-[11px] text-slate-400">
            Outstanding open contracts across reporting venues (not volume)
          </div>
        </div>

        {/* Selected Symbol Avg Funding Rate */}
        <div className="terminal-card flex flex-col justify-between p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-semibold uppercase tracking-wider">Avg Funding Rate</span>
            <Percent className="h-4 w-4 text-[#00f5d4]" />
          </div>
          <div
            className={`mt-2 font-mono-num text-xl font-bold ${
              (activeFunding ?? 0) > 0.0003
                ? 'text-amber-300'
                : (activeFunding ?? 0) < -0.0001
                  ? 'text-cyan-300'
                  : 'text-slate-100'
            }`}
          >
            {formatFundingRate(activeFunding)}
          </div>
          <div className="mt-2 text-[11px] text-slate-400">
            Annualized:{' '}
            <span className="font-mono-num text-slate-300">
              {activeFunding !== null ? formatPct(activeFunding * 3 * 365 * 100, 1) : 'UNAVAILABLE'}
            </span>
          </div>
        </div>

        {/* 24h Range Volatility */}
        <div className="terminal-card flex flex-col justify-between p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="font-semibold uppercase tracking-wider">24h Volatility</span>
            <Activity className="h-4 w-4 text-violet-400" />
          </div>
          <div className="mt-2 font-mono-num text-xl font-bold text-slate-100">
            {activeItem?.volatility_pct !== null && activeItem?.volatility_pct !== undefined
              ? `${activeItem.volatility_pct.toFixed(2)}%`
              : 'UNAVAILABLE'}
          </div>
          <div className="mt-2 text-[11px] text-slate-400">
            Spot Avg: {activePrice !== null ? `$${formatPrice(activePrice)}` : '—'}
          </div>
        </div>
      </div>

      {/* Multi-Coin Compact Watchlist Strip */}
      {filteredCoins.length > 0 && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          {filteredCoins.map((item) => {
            const ws = wsSymbols[item.symbol];
            const px = ws?.price ?? item.avg_price;
            const chg = ws?.price_change_pct_24h ?? item.price_change_pct_24h;
            const dir = ws?.direction;
            const active = selectedSymbol === item.symbol;
            return (
              <button
                key={item.symbol}
                type="button"
                onClick={() => onSelectSymbol(item.symbol)}
                className={`flex items-center justify-between rounded-lg border px-3 py-2 text-left transition ${
                  active
                    ? 'border-[#00d4ff]/45 bg-[#00d4ff]/10'
                    : 'border-slate-800/80 bg-[#111827]/70 hover:border-slate-700'
                }`}
              >
                <div className="min-w-0">
                  <div className="text-xs font-bold text-slate-200">{item.symbol}</div>
                  <div className="truncate text-[10px] text-slate-400">
                    {dir ? dir.split(' ')[0] : `${item.exchanges_reporting}/3 EX`}
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-mono-num text-xs font-semibold text-slate-100">
                    {px !== null ? `$${formatPrice(px)}` : 'N/A'}
                  </div>
                  <div
                    className={`font-mono-num text-[10px] ${
                      (chg ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    {formatPct(chg)}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
};

export default MarketOverview;
