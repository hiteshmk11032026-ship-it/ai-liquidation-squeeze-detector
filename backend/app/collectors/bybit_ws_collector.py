"""Bybit V5 public WebSocket data collector.

Subscribes to public linear streams per symbol so market data stays live even when
Bybit REST (`api.bybit.com`) is geo-blocked (HTTP 403) from US servers.

Topics subscribed:
- `tickers.<sym>` (snapshot + delta merge -> ticker price/vol, funding rate, open interest)
- `orderbook.50.<sym>` (snapshot + delta book maintenance -> top 20 bids/asks & imbalance)
- `kline.15.<sym>`, `kline.60.<sym>` (15m & 1h candlesticks)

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

BYBIT_WS_URL = "wss://stream.bybit.com/v5/public/linear"
MAX_CACHED_KLINES = 48


class BybitWSCollector:
    """Collect Bybit V5 linear market data via public WebSocket streams."""

    def __init__(self) -> None:
        self._running = False
        self._tasks: List[asyncio.Task[None]] = []
        self._raw_ticker_state: Dict[str, Dict[str, Any]] = {}
        self._book_bids: Dict[str, Dict[float, float]] = defaultdict(dict)
        self._book_asks: Dict[str, Dict[float, float]] = defaultdict(dict)
        self._cache: Dict[str, Dict[str, Any]] = {}  # sym -> {ticker, funding, open_interest, orderbook}
        self._kline_cache: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self._symbol_updated_at: Dict[str, datetime] = {}
        self._connected = False
        self._last_message_at: Optional[datetime] = None
        self._error: Optional[str] = None

    @property
    def is_connected(self) -> bool:
        return self._connected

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

    def get_open_interest(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._cache.get(symbol.upper(), {}).get("open_interest")

    def get_orderbook(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._cache.get(symbol.upper(), {}).get("orderbook")

    def get_klines(self, symbol: str, interval: str = "15m") -> Optional[List[Dict[str, Any]]]:
        klines = self._kline_cache.get(f"{symbol.upper()}:{interval}", [])
        return list(klines) if klines else None

    def get_full_snapshot(self, symbol: str) -> Dict[str, Any]:
        """Return a REST-compatible record dict from WS cache for one symbol."""
        sym = symbol.upper()
        return {
            "exchange": "bybit",
            "symbol": sym,
            "ticker": self.get_ticker(sym),
            "open_interest": self.get_open_interest(sym),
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

    def _process_ticker(self, sym: str, data: Dict[str, Any], msg_type: str = "snapshot") -> None:
        """Merge snapshot/delta updates from Bybit V5 tickers.<sym> cleanly."""
        try:
            if msg_type == "snapshot" or sym not in self._raw_ticker_state:
                self._raw_ticker_state[sym] = dict(data)
            else:
                self._raw_ticker_state[sym].update(data)

            merged = self._raw_ticker_state[sym]
            entry = self._cache.setdefault(sym, {})
            now = datetime.now(timezone.utc)

            if merged.get("lastPrice") is not None:
                bid = float(merged["bid1Price"]) if merged.get("bid1Price") else None
                ask = float(merged["ask1Price"]) if merged.get("ask1Price") else None
                pct = merged.get("price24hPcnt")
                entry["ticker"] = {
                    "symbol": sym,
                    "exchange": "bybit",
                    "price": float(merged["lastPrice"]),
                    "volume_24h": float(merged["turnover24h"]) if merged.get("turnover24h") else 0.0,
                    "high_24h": float(merged["highPrice24h"]) if merged.get("highPrice24h") else 0.0,
                    "low_24h": float(merged["lowPrice24h"]) if merged.get("lowPrice24h") else 0.0,
                    "price_change_pct_24h": float(pct) * 100.0 if pct is not None and pct != "" else None,
                    "bid_price": bid,
                    "ask_price": ask,
                    "timestamp": now,
                }

            funding_rate = merged.get("fundingRate")
            if funding_rate is not None and funding_rate != "":
                next_ts = merged.get("nextFundingTime")
                entry["funding"] = {
                    "symbol": sym,
                    "exchange": "bybit",
                    "funding_rate": float(funding_rate),
                    "predicted_rate": None,
                    "next_funding_time": (
                        datetime.fromtimestamp(int(next_ts) / 1000, tz=timezone.utc)
                        if next_ts and str(next_ts).isdigit() and int(next_ts) > 0
                        else None
                    ),
                    "timestamp": now,
                }

            oi = merged.get("openInterest")
            if oi is not None and oi != "":
                oi_val_raw = merged.get("openInterestValue")
                entry["open_interest"] = {
                    "symbol": sym,
                    "exchange": "bybit",
                    "open_interest": float(oi),
                    "open_interest_value": float(oi_val_raw) if oi_val_raw else None,
                    "timestamp": now,
                }

            self._symbol_updated_at[sym] = now
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[bybit-ws] Ticker parse error for %s: %s", sym, exc)

    def _process_orderbook(self, sym: str, data: Dict[str, Any], msg_type: str = "snapshot") -> None:
        """Maintain local Bybit L2 book across snapshot + incremental delta updates."""
        try:
            bids_map = self._book_bids[sym]
            asks_map = self._book_asks[sym]

            if msg_type == "snapshot":
                bids_map.clear()
                asks_map.clear()

            for p_str, q_str in data.get("b", []):
                p = float(p_str)
                q = float(q_str)
                if q <= 0:
                    bids_map.pop(p, None)
                else:
                    bids_map[p] = q

            for p_str, q_str in data.get("a", []):
                p = float(p_str)
                q = float(q_str)
                if q <= 0:
                    asks_map.pop(p, None)
                else:
                    asks_map[p] = q

            if not bids_map and not asks_map:
                return

            top_bids = sorted(([p, q] for p, q in bids_map.items()), key=lambda x: x[0], reverse=True)[:20]
            top_asks = sorted(([p, q] for p, q in asks_map.items()), key=lambda x: x[0])[:20]

            bid_total = sum(q for _, q in top_bids)
            ask_total = sum(q for _, q in top_asks)
            imbalance = bid_total / (bid_total + ask_total) if (bid_total + ask_total) > 0 else 0.5
            spread = (top_asks[0][0] - top_bids[0][0]) if (top_bids and top_asks) else None
            now = datetime.now(timezone.utc)

            entry = self._cache.setdefault(sym, {})
            entry["orderbook"] = {
                "symbol": sym,
                "exchange": "bybit",
                "bids": top_bids,
                "asks": top_asks,
                "bid_total": bid_total,
                "ask_total": ask_total,
                "spread": spread,
                "imbalance_ratio": imbalance,
                "timestamp": now,
            }
            self._symbol_updated_at[sym] = now
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[bybit-ws] Orderbook parse error for %s: %s", sym, exc)

    def _process_kline(self, sym: str, data_list: List[Dict[str, Any]], interval_raw: str) -> None:
        try:
            interval_map = {"15": "15m", "60": "1h", "1": "1m", "5": "5m", "240": "4h", "D": "1d"}
            interval = interval_map.get(interval_raw, f"{interval_raw}m")
            key = f"{sym}:{interval}"

            for item in data_list:
                if not isinstance(item, dict) or "start" not in item:
                    continue
                ts = datetime.fromtimestamp(int(item["start"]) / 1000, tz=timezone.utc)
                candle = {
                    "symbol": sym,
                    "exchange": "bybit",
                    "timestamp": ts,
                    "interval": interval,
                    "open": float(item["open"]),
                    "high": float(item["high"]),
                    "low": float(item["low"]),
                    "close": float(item["close"]),
                    "volume": float(item.get("volume", 0)),
                    "taker_buy_volume": None,
                    "taker_sell_volume": None,
                    "is_closed": bool(item.get("confirm", False)),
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
            logger.debug("[bybit-ws] Kline parse error for %s: %s", sym, exc)

    def _handle_payload(self, payload: Dict[str, Any]) -> None:
        if payload.get("op") == "subscribe" and payload.get("success") is False:
            logger.warning("[bybit-ws] Subscribe rejected: %s", payload.get("ret_msg"))
            return

        topic = str(payload.get("topic") or "")
        if not topic:
            return

        raw_data = payload.get("data")
        if raw_data is None:
            return

        self._last_message_at = datetime.now(timezone.utc)
        msg_type = str(payload.get("type") or "snapshot").lower()
        parts = topic.split(".")
        if len(parts) < 2:
            return

        topic_type = parts[0]
        if topic_type == "tickers" and len(parts) == 2:
            sym = parts[1].upper()
            if sym in settings.SUPPORTED_SYMBOLS and isinstance(raw_data, dict):
                self._process_ticker(sym, raw_data, msg_type=msg_type)
        elif topic_type == "orderbook" and len(parts) == 3:
            sym = parts[2].upper()
            if sym in settings.SUPPORTED_SYMBOLS and isinstance(raw_data, dict):
                self._process_orderbook(sym, raw_data, msg_type=msg_type)
        elif topic_type == "kline" and len(parts) == 3:
            sym = parts[2].upper()
            if sym in settings.SUPPORTED_SYMBOLS:
                items = raw_data if isinstance(raw_data, list) else [raw_data]
                self._process_kline(sym, items, parts[1])

    async def _ws_loop(self) -> None:
        backoff = 2.0
        topics: List[str] = []
        for sym in settings.SUPPORTED_SYMBOLS:
            topics.extend(
                [
                    f"tickers.{sym}",
                    f"orderbook.50.{sym}",
                    f"kline.15.{sym}",
                    f"kline.60.{sym}",
                    f"kline.240.{sym}",
                ]
            )

        while self._running:
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=90)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.ws_connect(
                        BYBIT_WS_URL, heartbeat=20, max_msg_size=4 * 1024 * 1024
                    ) as ws:
                        # Bybit V5 allows max 10 args per subscribe request
                        for i in range(0, len(topics), 10):
                            await ws.send_json({"op": "subscribe", "args": topics[i : i + 10]})

                        self._connected = True
                        self._error = None
                        backoff = 2.0
                        logger.info(
                            "[bybit-ws] Combined data stream connected (%d symbols, 4 channels each)",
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
                                    self._handle_payload(payload)
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._error = str(exc) or exc.__class__.__name__
                logger.warning("[bybit-ws] Data stream disconnected: %s", exc)
            finally:
                self._connected = False

            if self._running:
                await asyncio.sleep(backoff)
                backoff = min(60.0, backoff * 1.8)

    async def start(self) -> None:
        if self._running or not settings.PUBLIC_WS_MARKET_DATA_ENABLED:
            return
        self._running = True
        self._tasks = [asyncio.create_task(self._ws_loop())]
        logger.info("[bybit-ws] Data collector started")

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._connected = False
        logger.info("[bybit-ws] Data collector stopped")

    def get_status(self) -> Dict[str, Any]:
        return {
            "connected": self._connected,
            "last_message_at": self._last_message_at.isoformat() if self._last_message_at else None,
            "error": self._error,
            "cached_symbols": list(self._cache.keys()),
            "kline_keys": list(self._kline_cache.keys()),
        }


bybit_ws_collector = BybitWSCollector()
