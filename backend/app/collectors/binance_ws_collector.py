"""Binance Futures public WebSocket data collector.

Subscribes to routed combined streams per symbol so market data stays live even when
Binance Futures REST (`fapi.binance.com`) is geo-blocked (HTTP 451) from US servers.

Binance Futures separates streams across two routes:
- Market Data (`/market/stream`): `<sym>@ticker`, `<sym>@markPrice@1s`, `<sym>@kline_15m`, `<sym>@kline_1h`
- Public Data (`/public/stream`): `<sym>@depth20@500ms`

All feeds are public and read-only (no API keys, no trading).
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import aiohttp

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)

BINANCE_MARKET_WS_BASE = "wss://fstream.binance.com/market/stream"
BINANCE_PUBLIC_WS_BASE = "wss://fstream.binance.com/public/stream"
MAX_CACHED_KLINES = 48


class BinanceWSCollector:
    """Collect Binance Futures market data via split public/market WebSocket streams."""

    def __init__(self) -> None:
        self._running = False
        self._tasks: List[asyncio.Task[None]] = []
        self._cache: Dict[str, Dict[str, Any]] = {}  # sym -> {ticker, funding, orderbook}
        self._kline_cache: Dict[str, List[Dict[str, Any]]] = defaultdict(list)  # sym:interval -> candles
        self._symbol_updated_at: Dict[str, datetime] = {}
        self._market_connected = False
        self._public_connected = False
        self._last_message_at: Optional[datetime] = None
        self._error: Optional[str] = None

    @property
    def is_connected(self) -> bool:
        return self._market_connected or self._public_connected

    def has_fresh_data(self, symbol: Optional[str] = None, max_age_seconds: int = 120) -> bool:
        """Return True if WS has received fresh market messages within max_age_seconds."""
        ts = self._symbol_updated_at.get(symbol.upper()) if symbol else self._last_message_at
        if ts is None:
            return False
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        return age <= max_age_seconds

    def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._cache.get(symbol.upper(), {}).get("ticker")

    def get_funding(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._cache.get(symbol.upper(), {}).get("funding")

    def get_orderbook(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._cache.get(symbol.upper(), {}).get("orderbook")

    def get_klines(self, symbol: str, interval: str = "15m") -> Optional[List[Dict[str, Any]]]:
        klines = self._kline_cache.get(f"{symbol.upper()}:{interval}", [])
        return list(klines) if klines else None

    def get_full_snapshot(self, symbol: str) -> Dict[str, Any]:
        """Return a REST-compatible record dict from WS cache for one symbol."""
        sym = symbol.upper()
        return {
            "exchange": "binance",
            "symbol": sym,
            "ticker": self.get_ticker(sym),
            "open_interest": None,  # Binance Futures provides no WS stream for OI
            "funding": self.get_funding(sym),
            "liquidations": None,  # Handled by PublicLiquidationStreamManager
            "orderbook": self.get_orderbook(sym),
            "klines_15m": self.get_klines(sym, "15m"),
            "klines_1h": self.get_klines(sym, "1h"),
            "klines_4h": self.get_klines(sym, "4h"),
            "taker_volume": None,
            "collected_at": self._symbol_updated_at.get(sym) or self._last_message_at or datetime.now(timezone.utc),
            "_source": "websocket",
        }

    def _build_market_stream_url(self) -> str:
        streams: List[str] = []
        for sym in settings.SUPPORTED_SYMBOLS:
            s = sym.lower()
            streams.extend(
                [
                    f"{s}@ticker",
                    f"{s}@markPrice@1s",
                    f"{s}@kline_15m",
                    f"{s}@kline_1h",
                    f"{s}@kline_4h",
                ]
            )
        return f"{BINANCE_MARKET_WS_BASE}?streams={'/'.join(streams)}"

    def _build_public_stream_url(self) -> str:
        streams = [f"{sym.lower()}@depth20@500ms" for sym in settings.SUPPORTED_SYMBOLS]
        return f"{BINANCE_PUBLIC_WS_BASE}?streams={'/'.join(streams)}"

    def _process_ticker(self, sym: str, data: Dict[str, Any]) -> None:
        try:
            entry = self._cache.setdefault(sym, {})
            ob = entry.get("orderbook") or {}
            bids = ob.get("bids") or []
            asks = ob.get("asks") or []

            bid = float(data["b"]) if data.get("b") else (bids[0][0] if bids else None)
            ask = float(data["a"]) if data.get("a") else (asks[0][0] if asks else None)
            now = datetime.now(timezone.utc)
            entry["ticker"] = {
                "symbol": sym,
                "exchange": "binance",
                "price": float(data.get("c", 0)),
                "volume_24h": float(data.get("q", 0)),
                "high_24h": float(data.get("h", 0)),
                "low_24h": float(data.get("l", 0)),
                "price_change_pct_24h": float(data.get("P", 0)),
                "bid_price": bid,
                "ask_price": ask,
                "timestamp": now,
            }
            self._symbol_updated_at[sym] = now
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[binance-ws] Ticker parse error for %s: %s", sym, exc)

    def _process_mark_price(self, sym: str, data: Dict[str, Any]) -> None:
        try:
            entry = self._cache.setdefault(sym, {})
            rate_raw = data.get("r")
            rate = float(rate_raw) if rate_raw is not None and rate_raw != "" else 0.0
            next_funding_ms = int(data.get("T") or 0)
            now = datetime.now(timezone.utc)
            entry["funding"] = {
                "symbol": sym,
                "exchange": "binance",
                "funding_rate": rate,
                # Binance markPriceUpdate `i` is indexPrice, not interest rate
                "predicted_rate": None,
                "next_funding_time": (
                    datetime.fromtimestamp(next_funding_ms / 1000, tz=timezone.utc)
                    if next_funding_ms > 0
                    else None
                ),
                "timestamp": now,
            }
            self._symbol_updated_at[sym] = now
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[binance-ws] MarkPrice parse error for %s: %s", sym, exc)

    def _process_depth(self, sym: str, data: Dict[str, Any]) -> None:
        try:
            entry = self._cache.setdefault(sym, {})
            raw_bids = data.get("b") or data.get("bids") or []
            raw_asks = data.get("a") or data.get("asks") or []
            bids = [[float(p), float(q)] for p, q in raw_bids[:20]]
            asks = [[float(p), float(q)] for p, q in raw_asks[:20]]
            if not bids and not asks:
                return
            bid_total = sum(q for _, q in bids)
            ask_total = sum(q for _, q in asks)
            imbalance = bid_total / (bid_total + ask_total) if (bid_total + ask_total) > 0 else 0.5
            spread = (asks[0][0] - bids[0][0]) if (bids and asks) else None
            now = datetime.now(timezone.utc)
            entry["orderbook"] = {
                "symbol": sym,
                "exchange": "binance",
                "bids": bids,
                "asks": asks,
                "bid_total": bid_total,
                "ask_total": ask_total,
                "spread": spread,
                "imbalance_ratio": imbalance,
                "timestamp": now,
            }
            # Keep best bid/ask populated on ticker when Futures 24hrTicker omits them
            if "ticker" in entry:
                if bids:
                    entry["ticker"]["bid_price"] = bids[0][0]
                if asks:
                    entry["ticker"]["ask_price"] = asks[0][0]
            self._symbol_updated_at[sym] = now
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[binance-ws] Depth parse error for %s: %s", sym, exc)

    def _process_kline(self, sym: str, data: Dict[str, Any]) -> None:
        try:
            k = data.get("k")
            if not isinstance(k, dict):
                return
            interval = str(k.get("i") or "15m")
            key = f"{sym}:{interval}"
            ts = datetime.fromtimestamp(int(k["t"]) / 1000, tz=timezone.utc)
            vol = float(k["v"])
            taker_buy = float(k["V"]) if k.get("V") is not None else None
            taker_sell = max(0.0, vol - taker_buy) if taker_buy is not None else None

            candle = {
                "symbol": sym,
                "exchange": "binance",
                "timestamp": ts,
                "interval": interval,
                "open": float(k["o"]),
                "high": float(k["h"]),
                "low": float(k["l"]),
                "close": float(k["c"]),
                "volume": vol,
                "taker_buy_volume": taker_buy,
                "taker_sell_volume": taker_sell,
                "is_closed": bool(k.get("x", False)),
            }

            buf = self._kline_cache[key]
            if buf and buf[-1]["timestamp"] == ts:
                buf[-1] = candle
            elif not buf or ts > buf[-1]["timestamp"]:
                buf.append(candle)
            if len(buf) > MAX_CACHED_KLINES:
                self._kline_cache[key] = buf[-MAX_CACHED_KLINES:]
            self._symbol_updated_at[sym] = datetime.now(timezone.utc)
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[binance-ws] Kline parse error for %s: %s", sym, exc)

    def _handle_stream_payload(self, payload: Dict[str, Any]) -> None:
        stream = str(payload.get("stream") or "")
        data = payload.get("data")
        if not stream or not isinstance(data, dict):
            return

        parts = stream.split("@")
        if len(parts) < 2:
            return
        sym = parts[0].upper()
        if sym not in settings.SUPPORTED_SYMBOLS:
            return
        stream_type = parts[1]

        self._last_message_at = datetime.now(timezone.utc)

        if stream_type == "ticker":
            self._process_ticker(sym, data)
        elif stream_type.startswith("markPrice"):
            self._process_mark_price(sym, data)
        elif stream_type.startswith("depth"):
            self._process_depth(sym, data)
        elif stream_type.startswith("kline"):
            self._process_kline(sym, data)

    async def _run_stream_loop(self, channel_name: str, url: str) -> None:
        backoff = 2.0
        while self._running:
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=90)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.ws_connect(
                        url, heartbeat=25, max_msg_size=4 * 1024 * 1024
                    ) as ws:
                        if channel_name == "market":
                            self._market_connected = True
                        else:
                            self._public_connected = True
                        self._error = None
                        backoff = 2.0
                        logger.info(
                            "[binance-ws:%s] Combined stream connected (%d symbols)",
                            channel_name,
                            len(settings.SUPPORTED_SYMBOLS),
                        )

                        async for msg in ws:
                            if not self._running:
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    payload = msg.json()
                                except Exception:
                                    continue
                                if isinstance(payload, dict):
                                    self._handle_stream_payload(payload)
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._error = str(exc) or exc.__class__.__name__
                logger.warning("[binance-ws:%s] Stream disconnected: %s", channel_name, exc)
            finally:
                if channel_name == "market":
                    self._market_connected = False
                else:
                    self._public_connected = False

            if self._running:
                await asyncio.sleep(backoff)
                backoff = min(60.0, backoff * 1.8)

    async def start(self) -> None:
        if self._running or not settings.PUBLIC_WS_MARKET_DATA_ENABLED:
            return
        self._running = True
        self._tasks = [
            asyncio.create_task(self._run_stream_loop("market", self._build_market_stream_url())),
            asyncio.create_task(self._run_stream_loop("public", self._build_public_stream_url())),
        ]
        logger.info("[binance-ws] Data collector started (/market + /public streams)")

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._market_connected = False
        self._public_connected = False
        logger.info("[binance-ws] Data collector stopped")

    def get_status(self) -> Dict[str, Any]:
        return {
            "connected": self.is_connected,
            "market_connected": self._market_connected,
            "public_connected": self._public_connected,
            "last_message_at": self._last_message_at.isoformat() if self._last_message_at else None,
            "error": self._error,
            "cached_symbols": list(self._cache.keys()),
            "kline_keys": list(self._kline_cache.keys()),
        }


binance_ws_collector = BinanceWSCollector()
