import React, { useEffect, useMemo, useRef } from 'react';
import { Info, Layers } from 'lucide-react';
import type { OrderBookData } from '../types';
import { formatCompactUSD, formatPrice } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface OrderBookProps {
  symbol: string;
  orderbookExchange: string;
  onSelectOrderbookExchange: (ex: string) => void;
  orderbook: OrderBookData | null;
  loading: boolean;
}

export const OrderBook: React.FC<OrderBookProps> = ({
  symbol,
  orderbookExchange,
  onSelectOrderbookExchange,
  orderbook,
  loading,
}) => {
  const prevTotalsRef = useRef<{ bid: number; ask: number } | null>(null);
  const deltaRef = useRef<{ bidPct: number | null; askPct: number | null }>({
    bidPct: null,
    askPct: null,
  });

  useEffect(() => {
    prevTotalsRef.current = null;
    deltaRef.current = { bidPct: null, askPct: null };
  }, [symbol, orderbookExchange]);

  useEffect(() => {
    if (
      orderbook &&
      orderbook.bid_total !== null &&
      orderbook.ask_total !== null &&
      orderbook.data_status !== 'UNAVAILABLE'
    ) {
      const prev = prevTotalsRef.current;
      if (prev && prev.bid > 0 && prev.ask > 0) {
        deltaRef.current = {
          bidPct: ((orderbook.bid_total - prev.bid) / prev.bid) * 100,
          askPct: ((orderbook.ask_total - prev.ask) / prev.ask) * 100,
        };
      }
      prevTotalsRef.current = {
        bid: orderbook.bid_total,
        ask: orderbook.ask_total,
      };
    }
  }, [orderbook]);

  const { bids, asks, maxQty, bidPctBar, spreadBps } = useMemo(() => {
    const b = (orderbook?.bids ?? []).slice(0, 10);
    const a = (orderbook?.asks ?? []).slice(0, 10);
    let maxQ = 0;
    for (const [, qty] of b) maxQ = Math.max(maxQ, qty);
    for (const [, qty] of a) maxQ = Math.max(maxQ, qty);

    const bTotal = orderbook?.bid_total ?? 0;
    const aTotal = orderbook?.ask_total ?? 0;
    const sum = bTotal + aTotal;
    const bidBar = sum > 0 ? (bTotal / sum) * 100 : 50;

    const topBid = b[0]?.[0];
    const topAsk = a[0]?.[0];
    const bps =
      topBid && topAsk && topBid > 0 ? (((topAsk - topBid) / topBid) * 10000) : null;

    return { bids: b, asks: a, maxQty: maxQ || 1, bidPctBar: bidBar, spreadBps: bps };
  }, [orderbook]);

  const imb = orderbook?.imbalance_ratio;

  return (
    <section id="liquidity-monitor" className="terminal-card flex flex-col justify-between p-4">
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[#00d4ff]" />
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Liquidity Monitor — {symbol} Order Book
              </h3>
              <p className="text-[10px] text-slate-400">
                Top 10 Bid/Ask Snapshot Depth &amp; Imbalance
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex rounded-md border border-slate-800 bg-[#0b0f17] p-0.5 text-[10px]">
              {(['binance', 'bybit', 'okx'] as const).map((ex) => (
                <button
                  key={ex}
                  type="button"
                  onClick={() => onSelectOrderbookExchange(ex)}
                  className={`rounded px-2 py-0.5 font-semibold uppercase transition ${
                    orderbookExchange === ex
                      ? 'bg-[#00d4ff]/20 text-[#00f5d4]'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {ex}
                </button>
              ))}
            </div>
            <StatusBadge status={orderbook?.data_status || 'UNAVAILABLE'} compact />
          </div>
        </div>

        {/* Summary KPI Bar */}
        <div className="mb-3 grid grid-cols-3 gap-2">
          <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-2.5">
            <div className="text-[10px] uppercase text-emerald-300">Bid Depth (Shown)</div>
            <div className="mt-0.5 font-mono-num text-xs font-bold text-slate-100">
              {formatCompactUSD(orderbook?.bid_total)}
            </div>
            {deltaRef.current.bidPct !== null && (
              <div className="font-mono-num text-[10px] text-slate-400">
                Δ {deltaRef.current.bidPct >= 0 ? '+' : ''}
                {deltaRef.current.bidPct.toFixed(1)}%
              </div>
            )}
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/75 p-2.5 text-center">
            <div className="text-[10px] uppercase text-slate-400">Spread / Imbalance</div>
            <div className="mt-0.5 font-mono-num text-xs font-bold text-[#00d4ff]">
              {orderbook?.spread !== null && orderbook?.spread !== undefined
                ? `$${orderbook.spread.toFixed(2)}`
                : 'N/A'}{' '}
              {spreadBps !== null && (
                <span className="text-[10px] text-slate-400">({spreadBps.toFixed(2)} bps)</span>
              )}
            </div>
            <div className="font-mono-num text-[10px] text-slate-300">
              Imb:{' '}
              {imb !== null && imb !== undefined
                ? `${imb > 0 ? '+' : ''}${(imb * 100).toFixed(1)}%`
                : 'N/A'}
            </div>
          </div>

          <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 p-2.5 text-right">
            <div className="text-[10px] uppercase text-rose-300">Ask Depth (Shown)</div>
            <div className="mt-0.5 font-mono-num text-xs font-bold text-slate-100">
              {formatCompactUSD(orderbook?.ask_total)}
            </div>
            {deltaRef.current.askPct !== null && (
              <div className="font-mono-num text-[10px] text-slate-400">
                Δ {deltaRef.current.askPct >= 0 ? '+' : ''}
                {deltaRef.current.askPct.toFixed(1)}%
              </div>
            )}
          </div>
        </div>

        {/* Imbalance Meter */}
        <div className="mb-3 h-2 w-full overflow-hidden rounded-full bg-rose-500/40">
          <div
            className="h-full bg-emerald-400 transition-all duration-300"
            style={{ width: `${bidPctBar}%` }}
          />
        </div>

        {/* Depth Ladder */}
        {loading && !orderbook ? (
          <div className="py-12 text-center text-xs text-slate-400">
            Loading {orderbookExchange.toUpperCase()} order book snapshot...
          </div>
        ) : orderbook?.data_status === 'UNAVAILABLE' ||
          (bids.length === 0 && asks.length === 0) ? (
          <div className="rounded-lg border border-rose-500/25 bg-rose-500/10 p-6 text-center text-xs text-rose-200">
            Order-book snapshot for {symbol} on {orderbookExchange.toUpperCase()} is currently{' '}
            <strong>UNAVAILABLE</strong>. Switch to another venue above or inspect Data Health.
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-3 text-[11px]">
            {/* Bids */}
            <div>
              <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase text-emerald-300">
                <span>Bid Price</span>
                <span>Qty</span>
              </div>
              <div className="space-y-1">
                {bids.map(([price, qty], i) => {
                  const pct = Math.min(100, (qty / maxQty) * 100);
                  return (
                    <div
                      key={`${price}-${i}`}
                      className="relative flex items-center justify-between overflow-hidden rounded bg-[#0b0f17] px-2 py-1 font-mono-num"
                    >
                      <div
                        className="absolute inset-y-0 right-0 bg-emerald-500/18"
                        style={{ width: `${pct}%` }}
                      />
                      <span className="relative z-10 text-emerald-300">
                        {formatPrice(price)}
                      </span>
                      <span className="relative z-10 text-slate-200">{qty.toFixed(3)}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Asks */}
            <div>
              <div className="mb-1 flex justify-between text-[10px] font-semibold uppercase text-rose-300">
                <span>Ask Price</span>
                <span>Qty</span>
              </div>
              <div className="space-y-1">
                {asks.map(([price, qty], i) => {
                  const pct = Math.min(100, (qty / maxQty) * 100);
                  return (
                    <div
                      key={`${price}-${i}`}
                      className="relative flex items-center justify-between overflow-hidden rounded bg-[#0b0f17] px-2 py-1 font-mono-num"
                    >
                      <div
                        className="absolute inset-y-0 left-0 bg-rose-500/18"
                        style={{ width: `${pct}%` }}
                      />
                      <span className="relative z-10 text-rose-300">{formatPrice(price)}</span>
                      <span className="relative z-10 text-slate-200">{qty.toFixed(3)}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Explicit Snapshot Warning */}
      <div className="mt-3 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[10px] text-slate-400">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#00d4ff]" />
        <span>
          Displayed order-book depth reflects point-in-time exchange REST snapshots only — NOT
          guaranteed executable liquidity due to latency and spoofing/cancel risk.
        </span>
      </div>
    </section>
  );
};

export default OrderBook;
