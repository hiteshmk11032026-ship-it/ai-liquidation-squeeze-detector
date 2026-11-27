"""Public unauthenticated WebSocket liquidation feed listeners for Binance Futures & Bybit V5.

Notes:
- Read-only public market data streams (no API keys, no trading).
- Never fabricates events. If streams disconnect or have not received events,
  `get_summary(symbol)` explicitly reports stream connectivity status so Condition 5
  distinguishes unavailable/disconnected feeds (UNKNOWN) from active connected streams.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

import aiohttp

from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import LiquidationEvent
from app.schemas.schemas import DataStatus

logger = get_logger(__name__)

BINANCE_LIQ_WS_URL = "wss://fstream.binance.com/market/ws/!forceOrder@arr"
BYBIT_LINEAR_WS_URL = "wss://stream.bybit.com/v5/public/linear"
MAX_MEMORY_EVENTS_PER_SYMBOL = 500
ROLLING_WINDOW_MINUTES = 30


class PublicLiquidationStreamManager:
    """Manages optional real-time public WebSocket liquidation ingestion."""

    def __init__(self) -> None:
        self._running = False
        self._tasks: List[asyncio.Task[None]] = []
        self._events: Dict[str, Deque[Dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=MAX_MEMORY_EVENTS_PER_SYMBOL)
        )
        self._pending_db: List[Dict[str, Any]] = []
        self._seen_keys: Deque[str] = deque(maxlen=2000)
        self._stream_status: Dict[str, Dict[str, Any]] = {
            "binance": {"connected": False, "last_message_at": None, "events_received": 0, "error": None},
            "bybit": {"connected": False, "last_message_at": None, "events_received": 0, "error": None},
        }
        self._lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._running

    def get_stream_status(self) -> Dict[str, Dict[str, Any]]:
        return {k: dict(v) for k, v in self._stream_status.items()}

    def is_feed_connected(self, exchange: Optional[str] = None) -> bool:
        if exchange:
            return bool(self._stream_status.get(exchange.lower(), {}).get("connected", False))
        return any(s.get("connected", False) for s in self._stream_status.values())

    def get_recent_summary(
        self,
        symbol: str,
        exchange: Optional[str] = None,
        window_minutes: int = ROLLING_WINDOW_MINUTES,
    ) -> Dict[str, Any]:
        """Return recent exchange-reported liquidation counts/USD over rolling window."""
        sym = symbol.upper()
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
        ex_filter = exchange.lower() if exchange else None

        buf = self._events.get(sym, deque())
        long_usd = 0.0
        short_usd = 0.0
        long_count = 0
        short_count = 0
        events_list: List[Dict[str, Any]] = []

        for ev in list(buf):
            if ex_filter and ev["exchange"] != ex_filter:
                continue
            if ev["timestamp"] < cutoff:
                continue
            val = float(ev.get("value_usd") or 0.0)
            if ev["side"] == "LONG":
                long_usd += val
                long_count += 1
            elif ev["side"] == "SHORT":
                short_usd += val
                short_count += 1
            events_list.append(ev)

        connected = self.is_feed_connected(ex_filter)
        return {
            "connected": connected,
            "has_reported_liquidations": connected or len(events_list) > 0,
            "long_usd": round(long_usd, 2),
            "short_usd": round(short_usd, 2),
            "long_count": long_count,
            "short_count": short_count,
            "events": events_list,
        }

    def _record_event(self, ev: Dict[str, Any]) -> None:
        sym = ev["symbol"]
        if sym not in settings.SUPPORTED_SYMBOLS:
            return
        dedup_key = f"{ev['exchange']}:{sym}:{int(ev['timestamp'].timestamp() * 1000)}:{ev['side']}:{ev['quantity']}:{ev['price']}"
        if dedup_key in self._seen_keys:
            return
        self._seen_keys.append(dedup_key)
        self._events[sym].append(ev)
        self._pending_db.append(ev)
        ex = ev["exchange"]
        if ex in self._stream_status:
            self._stream_status[ex]["events_received"] += 1
            self._stream_status[ex]["last_message_at"] = datetime.now(timezone.utc)

    async def flush_pending_to_db(self) -> int:
        """Persist buffered exchange-reported liquidation events to SQLite/PostgreSQL."""
        async with self._lock:
            if not self._pending_db:
                return 0
            batch = self._pending_db[:]
            self._pending_db.clear()

        try:
            async with async_session_factory() as session:
                async with session.begin():
                    for ev in batch:
                        session.add(
                            LiquidationEvent(
                                symbol=ev["symbol"],
                                exchange=ev["exchange"],
                                timestamp=ev["timestamp"],
                                side=ev["side"],
                                quantity=ev["quantity"],
                                price=ev["price"],
                                value_usd=ev["value_usd"],
                                is_estimated=False,
                                data_status=DataStatus.EXCHANGE_REPORTED.value,
                            )
                        )
            return len(batch)
        except Exception as exc:
            logger.warning("Failed persisting WS liquidation batch (%d): %s", len(batch), exc)
            return 0

    async def _binance_loop(self) -> None:
        backoff = 2.0
        while self._running:
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=90)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.ws_connect(BINANCE_LIQ_WS_URL, heartbeat=25) as ws:
                        self._stream_status["binance"]["connected"] = True
                        self._stream_status["binance"]["error"] = None
                        backoff = 2.0
                        logger.info("[binance] Public liquidation WS connected (!forceOrder@arr)")
                        async for msg in ws:
                            if not self._running:
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    payload = msg.json()
                                except Exception:
                                    continue
                                if not isinstance(payload, dict):
                                    continue
                                o = payload.get("o")
                                if not isinstance(o, dict):
                                    continue
                                sym = str(o.get("s", "")).upper()
                                if sym not in settings.SUPPORTED_SYMBOLS:
                                    continue
                                order_side = str(o.get("S", "")).upper()
                                # Forced SELL closes a LONG position; forced BUY closes a SHORT position
                                liq_side = "LONG" if order_side == "SELL" else "SHORT"
                                qty = float(o.get("z") or o.get("q") or 0.0)
                                px = float(o.get("ap") or o.get("p") or 0.0)
                                ts_ms = int(o.get("T") or payload.get("E") or 0)
                                ts = (
                                    datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
                                    if ts_ms > 0
                                    else datetime.now(timezone.utc)
                                )
                                self._record_event(
                                    {
                                        "symbol": sym,
                                        "exchange": "binance",
                                        "side": liq_side,
                                        "quantity": qty,
                                        "price": px,
                                        "value_usd": qty * px if qty > 0 and px > 0 else 0.0,
                                        "is_estimated": False,
                                        "timestamp": ts,
                                    }
                                )
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._stream_status["binance"]["error"] = str(exc) or exc.__class__.__name__
                logger.debug("[binance] Liquidation WS disconnected: %s", exc)
            finally:
                self._stream_status["binance"]["connected"] = False

            if self._running:
                await asyncio.sleep(backoff)
                backoff = min(60.0, backoff * 1.8)

    async def _bybit_loop(self) -> None:
        backoff = 2.0
        topics = [f"allLiquidation.{sym}" for sym in settings.SUPPORTED_SYMBOLS]
        while self._running:
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=90)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.ws_connect(BYBIT_LINEAR_WS_URL, heartbeat=20) as ws:
                        await ws.send_json({"op": "subscribe", "args": topics})
                        self._stream_status["bybit"]["connected"] = True
                        self._stream_status["bybit"]["error"] = None
                        backoff = 2.0
                        logger.info("[bybit] Public liquidation WS connected (allLiquidation)")
                        async for msg in ws:
                            if not self._running:
                                break
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                try:
                                    payload = msg.json()
                                except Exception:
                                    continue
                                if not isinstance(payload, dict):
                                    continue
                                topic = str(payload.get("topic", ""))
                                if not topic.startswith("allLiquidation."):
                                    continue
                                data_items = payload.get("data")
                                if not isinstance(data_items, list):
                                    continue
                                for item in data_items:
                                    try:
                                        sym = str(item.get("s", "")).upper()
                                        if sym not in settings.SUPPORTED_SYMBOLS:
                                            continue
                                        # On Bybit V5 allLiquidation: S='Buy' means LONG liquidated, S='Sell' means SHORT liquidated
                                        pos_side = str(item.get("S", "")).lower()
                                        liq_side = "LONG" if pos_side == "buy" else "SHORT"
                                        qty = float(item.get("v") or 0.0)
                                        px = float(item.get("p") or 0.0)
                                        ts_ms = int(item.get("T") or payload.get("ts") or 0)
                                        ts = (
                                            datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
                                            if ts_ms > 0
                                            else datetime.now(timezone.utc)
                                        )
                                        self._record_event(
                                            {
                                                "symbol": sym,
                                                "exchange": "bybit",
                                                "side": liq_side,
                                                "quantity": qty,
                                                "price": px,
                                                "value_usd": qty * px if qty > 0 and px > 0 else 0.0,
                                                "is_estimated": False,
                                                "timestamp": ts,
                                            }
                                        )
                                    except (ValueError, TypeError):
                                        continue
                            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                                break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._stream_status["bybit"]["error"] = str(exc) or exc.__class__.__name__
                logger.debug("[bybit] Liquidation WS disconnected: %s", exc)
            finally:
                self._stream_status["bybit"]["connected"] = False

            if self._running:
                await asyncio.sleep(backoff)
                backoff = min(60.0, backoff * 1.8)

    async def start(self) -> None:
        if self._running or not settings.PUBLIC_LIQ_WS_ENABLED:
            return
        self._running = True
        self._tasks = [
            asyncio.create_task(self._binance_loop()),
            asyncio.create_task(self._bybit_loop()),
        ]
        logger.info("Public WebSocket liquidation listeners started (Binance + Bybit)")

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        await self.flush_pending_to_db()
        for st in self._stream_status.values():
            st["connected"] = False
        logger.info("Public WebSocket liquidation listeners stopped")


liquidation_stream_manager = PublicLiquidationStreamManager()
