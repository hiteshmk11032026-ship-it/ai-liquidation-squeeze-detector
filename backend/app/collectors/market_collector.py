"""Concurrent market data collector with caching, DB persistence, retention pruning, and failure isolation."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional

from sqlalchemy import delete, select

from app.analytics.outcome_evaluator import normalize_utc
from app.analytics.signals import generate_signals
from app.collectors.binance_ws_collector import binance_ws_collector
from app.collectors.bybit_ws_collector import bybit_ws_collector
from app.collectors.liquidation_stream import liquidation_stream_manager
from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.exchanges.base import ExchangeAdapter
from app.exchanges.binance import BinanceAdapter
from app.exchanges.bybit import BybitAdapter
from app.exchanges.okx import OKXAdapter
from app.models.models import (
    CandleHistory,
    ExchangeStatus,
    FundingHistory,
    LiquidationEvent,
    MarketSnapshot,
    OpenInterestHistory,
)
from app.schemas.schemas import DataStatus, LiquidationZone, UnavailableFeedInfo
from app.services.cache_service import cache_service

logger = get_logger(__name__)

GEO_BLOCK_ERRORS = ("HTTP 451", "Forbidden (403)")
GEO_BLOCK_COOLDOWN_SECONDS = 1800.0


class MarketCollector:
    """Concurrent data collector across Binance, Bybit, and OKX."""

    def __init__(self) -> None:
        self._adapters: Dict[str, ExchangeAdapter] = {}
        self._running = False
        self._task: Optional[asyncio.Task[None]] = None
        self._last_updated: Dict[str, datetime] = {}
        self._latest_market_data: Dict[str, Any] = {}
        self._oi_series: Dict[str, Deque[Dict[str, Any]]] = defaultdict(lambda: deque(maxlen=64))
        self._last_cycle_at: Optional[datetime] = None
        self._cycle_count: int = 0
        self._geo_block_probe_after: Dict[str, float] = {}
        self._rest_probe_locks: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._init_adapters()

    def _init_adapters(self) -> None:
        adapter_map: Dict[str, type] = {
            "binance": BinanceAdapter,
            "bybit": BybitAdapter,
            "okx": OKXAdapter,
        }
        for name in settings.SUPPORTED_EXCHANGES:
            cls = adapter_map.get(name.lower())
            if cls:
                self._adapters[name.lower()] = cls()
                logger.info("Initialized adapter: %s", name)

    @property
    def adapters(self) -> Dict[str, ExchangeAdapter]:
        return self._adapters

    @property
    def is_running(self) -> bool:
        return self._running

    @staticmethod
    def get_ws_collector(exchange: str) -> Optional[Any]:
        """Return the WebSocket market-data fallback collector for an exchange, if any."""
        ex = exchange.lower()
        if ex == "binance":
            return binance_ws_collector
        if ex == "bybit":
            return bybit_ws_collector
        return None

    def is_ws_fallback_healthy(self, exchange: str) -> bool:
        """Return True if an exchange's WS market-data collector is connected and receiving fresh data."""
        ws_col = self.get_ws_collector(exchange)
        if ws_col is None:
            return False
        return ws_col.is_connected and ws_col.has_fresh_data(
            max_age_seconds=settings.DATA_FRESHNESS_MAX_AGE_SECONDS
        )

    def is_rest_geo_blocked(self, exchange: str) -> bool:
        """Return True if an exchange adapter hit an IP geo-restriction (HTTP 451 / 403)."""
        ad = self._adapters.get(exchange.lower())
        return bool(ad and ad.health.last_error in GEO_BLOCK_ERRORS)

    def should_skip_rest(self, exchange: str) -> bool:
        """Return True when REST calls should be skipped in favor of active WS fallback."""
        ex = exchange.lower()
        ad = self._adapters.get(ex)
        if not ad:
            return False
        if ad.circuit_breaker.is_open:
            return True
        probe_after = self._geo_block_probe_after.get(ex, 0.0)
        if time.monotonic() < probe_after and settings.PUBLIC_WS_MARKET_DATA_ENABLED:
            return True
        return False

    def get_data_status(self, key_ts: Optional[datetime]) -> DataStatus:
        """Classify freshness based on age of last successful update."""
        if key_ts is None:
            return DataStatus.UNAVAILABLE
        ts = key_ts if key_ts.tzinfo else key_ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        if age <= settings.COLLECTION_INTERVAL_SECONDS * 2.5:
            return DataStatus.LIVE
        if age <= settings.COLLECTION_INTERVAL_SECONDS * 6:
            return DataStatus.DELAYED
        return DataStatus.STALE

    async def _collect_symbol_from_exchange(
        self, adapter: ExchangeAdapter, symbol: str
    ) -> Dict[str, Any]:
        """Collect all data for one symbol from one exchange. Failures are isolated."""
        result: Dict[str, Any] = {
            "exchange": adapter.name,
            "symbol": symbol,
            "ticker": None,
            "open_interest": None,
            "funding": None,
            "liquidations": None,
            "orderbook": None,
            "klines_15m": None,
            "klines_1h": None,
            "klines_4h": None,
            "taker_volume": None,
            "collected_at": datetime.now(timezone.utc),
        }

        rest_blocked = self.should_skip_rest(adapter.name)
        if not rest_blocked:
            # Serialize REST attempts when not yet proven healthy / geo-blocked so 5 symbols don't stampede errors
            needs_probe_guard = adapter.health.last_success is None or self.is_rest_geo_blocked(
                adapter.name
            )
            try:
                if needs_probe_guard:
                    async with self._rest_probe_locks[adapter.name]:
                        if self.should_skip_rest(adapter.name):
                            rest_blocked = True
                        else:
                            result["ticker"] = await adapter.get_ticker(symbol)
                else:
                    result["ticker"] = await adapter.get_ticker(symbol)
            except Exception as exc:
                logger.error("[%s] Ticker error for %s: %s", adapter.name, symbol, exc)

            if result["ticker"] is None:
                if (
                    adapter.health.last_error in GEO_BLOCK_ERRORS
                    and settings.PUBLIC_WS_MARKET_DATA_ENABLED
                ):
                    self._geo_block_probe_after[adapter.name] = (
                        time.monotonic() + GEO_BLOCK_COOLDOWN_SECONDS
                    )
                    rest_blocked = True
                elif adapter.circuit_breaker.is_open:
                    rest_blocked = True

        price_hint = result["ticker"]["price"] if result["ticker"] else None

        if not rest_blocked:
            async def _safe(coro: Any, label: str) -> Any:
                try:
                    return await coro
                except Exception as exc:
                    logger.error("[%s] %s error for %s: %s", adapter.name, label, symbol, exc)
                    return None

            oi_task = (
                adapter.get_open_interest(symbol, price_hint=price_hint)
                if isinstance(adapter, (BinanceAdapter, OKXAdapter))
                else adapter.get_open_interest(symbol)
            )
            coros = [
                _safe(oi_task, "OI"),
                _safe(adapter.get_funding_rate(symbol), "Funding"),
                _safe(adapter.get_recent_liquidations(symbol), "Liquidations"),
                _safe(adapter.get_orderbook(symbol, depth=20), "Orderbook"),
                _safe(adapter.get_klines(symbol, interval="15m", limit=24), "Klines15m"),
                _safe(adapter.get_klines(symbol, interval="1h", limit=24), "Klines1h"),
            ]
            if isinstance(adapter, BinanceAdapter):
                coros.append(_safe(adapter.get_taker_volume(symbol), "TakerVolume"))

            gathered = await asyncio.gather(*coros)
            result["open_interest"] = gathered[0]
            result["funding"] = gathered[1]
            result["liquidations"] = gathered[2]
            result["orderbook"] = gathered[3]
            result["klines_15m"] = gathered[4]
            result["klines_1h"] = gathered[5]
            if len(gathered) > 6:
                result["taker_volume"] = gathered[6]

        # WebSocket fallback: seamlessly fill missing REST fields when WS stream is active & fresh
        ws_col = self.get_ws_collector(adapter.name)
        if ws_col is not None and ws_col.is_connected and ws_col.has_fresh_data(
            symbol=symbol, max_age_seconds=settings.DATA_FRESHNESS_MAX_AGE_SECONDS
        ):
            ws_snap = ws_col.get_full_snapshot(symbol)
            used_ws = False
            for field in (
                "ticker",
                "open_interest",
                "funding",
                "orderbook",
                "klines_15m",
                "klines_1h",
                "klines_4h",
            ):
                if result.get(field) is None and ws_snap.get(field) is not None:
                    result[field] = ws_snap[field]
                    used_ws = True
            if used_ws and ws_snap.get("collected_at") is not None:
                if rest_blocked or result["collected_at"] is None:
                    result["collected_at"] = ws_snap["collected_at"]
            if price_hint is None and result["ticker"]:
                price_hint = result["ticker"].get("price")

        # Track genuine chronological Open Interest time-series per exchange:symbol
        oi_key = f"{symbol.upper()}:{adapter.name}"
        if (
            len(self._oi_series[oi_key]) < 2
            and hasattr(adapter, "get_open_interest_history")
            and not self.should_skip_rest(adapter.name)
        ):
            try:
                if isinstance(adapter, BinanceAdapter):
                    hist_pts = await adapter.get_open_interest_history(symbol, period="15m", limit=12)
                elif isinstance(adapter, BybitAdapter):
                    hist_pts = await adapter.get_open_interest_history(
                        symbol, interval="15min", limit=12, price_hint=price_hint
                    )
                else:
                    hist_pts = None
                if isinstance(hist_pts, list):
                    for pt in hist_pts:
                        self._append_oi_series_point(oi_key, pt)
            except Exception as exc:
                logger.debug("[%s] OI history warmup skipped for %s: %s", adapter.name, symbol, exc)

        if result["open_interest"] is not None:
            self._append_oi_series_point(oi_key, result["open_interest"])

        if any(result[k] is not None for k in ("ticker", "open_interest", "funding", "orderbook")):
            self._last_updated[f"{symbol}:{adapter.name}"] = result["collected_at"]

        return result

    def _append_oi_series_point(self, oi_key: str, pt: Dict[str, Any]) -> None:
        ts = pt.get("timestamp") or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        oi_val = pt.get("open_interest_value")
        oi_qty = pt.get("open_interest")
        if oi_val is None and oi_qty is None:
            return
        buf = self._oi_series[oi_key]
        if buf and buf[-1]["timestamp"] >= ts:
            return
        buf.append(
            {
                "timestamp": ts,
                "open_interest": float(oi_qty) if oi_qty is not None else None,
                "open_interest_value": float(oi_val) if oi_val is not None else None,
                "exchange": pt.get("exchange"),
            }
        )

    async def collect_all(self) -> Dict[str, Any]:
        """Run one full collection cycle across all symbols and exchanges with non-blocking incremental cache updates."""
        all_results: Dict[str, Any] = {}

        async def _run_and_publish(sym: str, ex: str, ad: ExchangeAdapter) -> tuple[str, str, Dict[str, Any]]:
            try:
                res = await asyncio.wait_for(self._collect_symbol_from_exchange(ad, sym), timeout=22.0)
            except asyncio.TimeoutError:
                ad.circuit_breaker.record_failure()
                ad.health.record_failure("Collection timeout (>22s)")
                res = {"exchange": ex, "symbol": sym, "error": "Collection timeout (>22s)"}
            key = f"{sym}:{ex}"
            if res.get("ticker") is not None or res.get("open_interest") is not None or res.get("funding") is not None:
                merged_now = dict(self.get_cached_data())
                merged_now[key] = res
                self._latest_market_data = merged_now
                cache_service.set("latest_market_data", merged_now)
            return sym, ex, res

        tasks = [
            _run_and_publish(symbol, name, adapter)
            for symbol in settings.SUPPORTED_SYMBOLS
            for name, adapter in self._adapters.items()
        ]
        gathered = await asyncio.gather(*tasks, return_exceptions=True)

        for item in gathered:
            if isinstance(item, Exception):
                logger.error("Collection task error: %s", item)
                continue
            symbol, exchange, result = item
            key = f"{symbol}:{exchange}"
            all_results[key] = result

        self._last_cycle_at = datetime.now(timezone.utc)
        self._cycle_count += 1

        # Preserve last known valid cache per key if an exchange temporarily fails
        previous = self.get_cached_data()
        merged: Dict[str, Any] = dict(previous)
        for key, rec in all_results.items():
            if "error" not in rec and (
                rec.get("ticker") is not None
                or rec.get("open_interest") is not None
                or rec.get("funding") is not None
            ):
                merged[key] = rec
            elif key not in merged:
                merged[key] = rec

        self._latest_market_data = merged
        cache_service.set("latest_market_data", merged)

        try:
            await liquidation_stream_manager.flush_pending_to_db()
        except Exception as exc:
            logger.debug("WS liquidation flush error: %s", exc)

        try:
            await self._persist(all_results)
        except Exception as exc:
            logger.error("DB persistence error: %s", exc)

        try:
            await self._update_exchange_status()
        except Exception as exc:
            logger.error("Exchange status update error: %s", exc)

        # Generate signals + run Centralized Validation Engine + collect 6/6 historical snapshots
        agg_by_symbol: Dict[str, Dict[str, Any]] = {}
        for symbol in settings.SUPPORTED_SYMBOLS:
            try:
                agg = self.build_aggregated_market_data(symbol)
                agg_by_symbol[symbol] = agg
                await generate_signals(symbol, agg)
            except Exception as exc:
                logger.error("Signal generation error for %s: %s", symbol, exc)

        # Persist full-feature observations & backfill forward outcomes (zero look-ahead)
        if self._cycle_count == 1 or self._cycle_count % 2 == 0:
            try:
                from app.analytics.parameter_optimizer import parameter_optimizer

                if self._cycle_count == 1 or self._cycle_count % 10 == 0:
                    for agg in agg_by_symbol.values():
                        await parameter_optimizer.persist_live_observation(agg, now=self._last_cycle_at)
                await parameter_optimizer.update_observation_outcomes(
                    fetch_missing_candles=(self._cycle_count == 1 or self._cycle_count % 6 == 0)
                )
            except Exception as exc:
                logger.debug("Feature observation persistence/updater skipped: %s", exc)

            try:
                from app.analytics.backtesting import backtest_coordinator
                await backtest_coordinator.update_pending_outcomes()
            except Exception as exc:
                logger.debug("Backtest outcome updater skipped: %s", exc)

        # Periodic retention pruning (every ~60 cycles)
        if self._cycle_count % 60 == 0:
            await self.prune_old_records()

        return merged

    async def _persist(self, data: Dict[str, Any]) -> None:
        """Persist collected snapshots, OI, funding, liquidations, and latest candles."""
        async with async_session_factory() as session:
            async with session.begin():
                for _, record in data.items():
                    if "error" in record:
                        continue

                    ticker = record.get("ticker")
                    if ticker:
                        bid = ticker.get("bid_price")
                        ask = ticker.get("ask_price")
                        session.add(
                            MarketSnapshot(
                                symbol=ticker["symbol"],
                                exchange=ticker["exchange"],
                                timestamp=ticker.get("timestamp", datetime.now(timezone.utc)),
                                price=ticker.get("price"),
                                volume_24h=ticker.get("volume_24h"),
                                high_24h=ticker.get("high_24h"),
                                low_24h=ticker.get("low_24h"),
                                price_change_pct_24h=ticker.get("price_change_pct_24h"),
                                bid_price=bid,
                                ask_price=ask,
                                spread=(ask - bid) if (ask and bid) else None,
                                data_status=DataStatus.LIVE.value,
                            )
                        )

                    oi = record.get("open_interest")
                    if oi:
                        session.add(
                            OpenInterestHistory(
                                symbol=oi["symbol"],
                                exchange=oi["exchange"],
                                timestamp=oi.get("timestamp", datetime.now(timezone.utc)),
                                open_interest=oi.get("open_interest"),
                                open_interest_value=oi.get("open_interest_value"),
                                data_status=(
                                    DataStatus.ESTIMATED.value
                                    if oi.get("is_estimated")
                                    else DataStatus.LIVE.value
                                ),
                            )
                        )

                    funding = record.get("funding")
                    if funding:
                        session.add(
                            FundingHistory(
                                symbol=funding["symbol"],
                                exchange=funding["exchange"],
                                timestamp=funding.get("timestamp", datetime.now(timezone.utc)),
                                funding_rate=funding.get("funding_rate"),
                                predicted_rate=funding.get("predicted_rate"),
                                data_status=DataStatus.LIVE.value,
                            )
                        )

                    liquidations = record.get("liquidations")
                    if isinstance(liquidations, list):
                        for liq in liquidations:
                            session.add(
                                LiquidationEvent(
                                    symbol=liq["symbol"],
                                    exchange=liq["exchange"],
                                    timestamp=liq.get("timestamp", datetime.now(timezone.utc)),
                                    side=liq.get("side", "UNKNOWN"),
                                    quantity=liq.get("quantity"),
                                    price=liq.get("price"),
                                    value_usd=liq.get("value_usd"),
                                    is_estimated=bool(liq.get("is_estimated", False)),
                                    data_status=DataStatus.EXCHANGE_REPORTED.value,
                                )
                            )

                    # Persist ONLY closed deduplicated 15m and 1h candles cleanly (prevents unclosed look-ahead & duplicates)
                    now_persist = datetime.now(timezone.utc)
                    for iv_key, iv_min, look_n in (("klines_15m", 15, 6), ("klines_1h", 60, 2)):
                        k_list = record.get(iv_key)
                        if not isinstance(k_list, list) or not k_list:
                            continue
                        recent_k = [c for c in k_list[-look_n:] if c.get("timestamp") and c.get("close")]
                        if not recent_k:
                            continue
                        sym_k = recent_k[0]["symbol"]
                        ex_k = recent_k[0]["exchange"]
                        iv_str = recent_k[0].get("interval", "15m" if iv_min == 15 else "1h")
                        min_kt = min(
                            (normalize_utc(c["timestamp"]) or now_persist) for c in recent_k
                        )
                        existing_k = set(
                            (
                                await session.execute(
                                    select(CandleHistory.timestamp).where(
                                        CandleHistory.symbol == sym_k,
                                        CandleHistory.exchange == ex_k,
                                        CandleHistory.interval == iv_str,
                                        CandleHistory.timestamp >= min_kt,
                                    )
                                )
                            ).scalars().all()
                        )
                        existing_k_utc = {normalize_utc(t) for t in existing_k if normalize_utc(t) is not None}
                        for c_item in recent_k:
                            open_t = normalize_utc(c_item["timestamp"])
                            if open_t is None:
                                continue
                            # Exclude still-open candle so unclosed intra-bar close never enters DB
                            if open_t + timedelta(minutes=iv_min) > now_persist:
                                continue
                            if open_t in existing_k_utc:
                                continue
                            existing_k_utc.add(open_t)
                            session.add(
                                CandleHistory(
                                    symbol=c_item["symbol"],
                                    exchange=c_item["exchange"],
                                    timestamp=open_t,
                                    interval=iv_str,
                                    open=c_item.get("open"),
                                    high=c_item.get("high"),
                                    low=c_item.get("low"),
                                    close=c_item.get("close"),
                                    volume=c_item.get("volume"),
                                    data_status=DataStatus.LIVE.value,
                                )
                            )

    async def _update_exchange_status(self) -> None:
        async with async_session_factory() as session:
            async with session.begin():
                for name, adapter in self._adapters.items():
                    stmt = select(ExchangeStatus).where(ExchangeStatus.exchange == name)
                    result = await session.execute(stmt)
                    status = result.scalar_one_or_none()
                    if status is None:
                        status = ExchangeStatus(exchange=name)
                        session.add(status)
                    status.is_healthy = (
                        (adapter.health.is_healthy and not adapter.circuit_breaker.is_open)
                        or self.is_ws_fallback_healthy(name)
                    )
                    status.last_success = adapter.health.last_success
                    status.last_failure = adapter.health.last_failure
                    status.last_error = adapter.health.last_error
                    status.consecutive_failures = adapter.health.consecutive_failures
                    status.total_requests = adapter.health.total_requests
                    status.total_errors = adapter.health.total_errors
                    status.avg_response_ms = adapter.health.avg_response_ms

    async def prune_old_records(self) -> None:
        """Delete snapshot/OI/funding/candle rows older than RETENTION_DAYS."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.RETENTION_DAYS)
        try:
            async with async_session_factory() as session:
                async with session.begin():
                    for model in (
                        MarketSnapshot,
                        OpenInterestHistory,
                        FundingHistory,
                        LiquidationEvent,
                        CandleHistory,
                    ):
                        await session.execute(delete(model).where(model.timestamp < cutoff))
            logger.info("Pruned records older than %d days", settings.RETENTION_DAYS)
        except Exception as exc:
            logger.error("Retention pruning error: %s", exc)

    # ------------------------------------------------------------------
    # Aggregation helpers for analytics & API
    # ------------------------------------------------------------------

    def get_cached_data(self) -> Dict[str, Any]:
        return cache_service.get("latest_market_data") or self._latest_market_data

    def get_cached_symbol(self, symbol: str, exchange: Optional[str] = None) -> Dict[str, Any]:
        sym = symbol.upper()
        all_data = self.get_cached_data()
        result: Dict[str, Any] = {}
        for key, value in all_data.items():
            if not key.startswith(f"{sym}:"):
                continue
            if exchange and key != f"{sym}:{exchange.lower()}":
                continue
            result[key] = value
        return result

    def build_aggregated_market_data(
        self, symbol: str, exchange: Optional[str] = None
    ) -> Dict[str, Any]:
        """Build normalized input dict for pressure/squeeze/validation analytics from cached live data."""
        sym = symbol.upper()
        ex_filter = exchange.lower() if exchange else None
        records = self.get_cached_symbol(sym, exchange=ex_filter)
        now = datetime.now(timezone.utc)

        prices: List[float] = []
        volumes: List[float] = []
        vol_baselines: List[float] = []
        matched_volumes: List[float] = []
        pct_changes: List[float] = []
        highs: List[float] = []
        lows: List[float] = []
        fundings: List[float] = []
        imbalances: List[float] = []
        spreads: List[float] = []
        bid_totals: List[float] = []
        ask_totals: List[float] = []
        klines_15m: List[Dict[str, Any]] = []
        klines_1h: List[Dict[str, Any]] = []
        taker_ratios: List[float] = []
        collected_times: List[datetime] = []
        reporting_sources: List[str] = []
        funding_sources: List[str] = []
        orderbook_sources: List[str] = []
        liq_reported_sources: List[str] = []

        long_liqs_usd = 0.0
        short_liqs_usd = 0.0
        long_liq_count = 0
        short_liq_count = 0
        has_reported_liqs = False

        # Chronological time-series OI tracking matched cleanly per exchange
        oi_start_total = 0.0
        oi_end_total = 0.0
        oi_start_ts: Optional[datetime] = None
        oi_end_ts: Optional[datetime] = None
        oi_sources: List[str] = []
        lookback_cutoff = now - timedelta(minutes=settings.SQUEEZE_OI_LOOKBACK_MINUTES)

        for key, rec in records.items():
            ex_name = str(rec.get("exchange") or key.split(":")[-1]).lower()
            if rec.get("collected_at"):
                ct = rec["collected_at"]
                collected_times.append(ct if ct.tzinfo else ct.replace(tzinfo=timezone.utc))

            ticker = rec.get("ticker")
            if ticker:
                reporting_sources.append(ex_name)
                if ticker.get("price"):
                    prices.append(float(ticker["price"]))
                if ticker.get("volume_24h") is not None:
                    volumes.append(float(ticker["volume_24h"]))
                if ticker.get("price_change_pct_24h") is not None:
                    pct_changes.append(float(ticker["price_change_pct_24h"]))
                if ticker.get("high_24h"):
                    highs.append(float(ticker["high_24h"]))
                if ticker.get("low_24h"):
                    lows.append(float(ticker["low_24h"]))

            funding = rec.get("funding")
            if funding and funding.get("funding_rate") is not None:
                fundings.append(float(funding["funding_rate"]))
                funding_sources.append(ex_name)

            ob = rec.get("orderbook")
            if ob and ob.get("imbalance_ratio") is not None:
                imbalances.append(float(ob["imbalance_ratio"]))
                orderbook_sources.append(ex_name)
                if ob.get("spread") is not None:
                    spreads.append(float(ob["spread"]))
                if ob.get("bid_total") is not None:
                    bid_totals.append(float(ob["bid_total"]))
                if ob.get("ask_total") is not None:
                    ask_totals.append(float(ob["ask_total"]))

            # Time-series OI over matching exchange coverage (FIX: never compare Binance OI vs Bybit OI!)
            series = list(self._oi_series.get(f"{sym}:{ex_name}", []))
            if len(series) >= 2:
                # Prefer normalized USD notional when present on both endpoints, else base contracts
                in_win = [pt for pt in series if pt["timestamp"] >= lookback_cutoff]
                p_start = in_win[0] if len(in_win) >= 2 else series[0]
                p_end = series[-1]
                use_usd = (
                    p_start.get("open_interest_value") is not None
                    and p_end.get("open_interest_value") is not None
                )
                s_val = p_start["open_interest_value"] if use_usd else p_start.get("open_interest")
                e_val = p_end["open_interest_value"] if use_usd else p_end.get("open_interest")
                if s_val and e_val and s_val > 0 and p_end["timestamp"] > p_start["timestamp"]:
                    oi_start_total += float(s_val)
                    oi_end_total += float(e_val)
                    oi_start_ts = min(oi_start_ts, p_start["timestamp"]) if oi_start_ts else p_start["timestamp"]
                    oi_end_ts = max(oi_end_ts, p_end["timestamp"]) if oi_end_ts else p_end["timestamp"]
                    oi_sources.append(ex_name)

            # Prefer the venue with the deepest canonical candle list (so full REST 24-bar history beats fresh 1-bar WS)
            ex_klines_15m = rec.get("klines_15m")
            ex_klines_1h = rec.get("klines_1h")
            if isinstance(ex_klines_15m, list) and len(ex_klines_15m) > len(klines_15m):
                klines_15m = ex_klines_15m
            if isinstance(ex_klines_1h, list) and len(ex_klines_1h) > len(klines_1h):
                klines_1h = ex_klines_1h

            # Pair exchange 24h volume with SAME exchange 1h kline 24h baseline (FIX: no 2-ex vs 1-ex inflation)
            # Exclude freshly started WS streams until >= 4 closed 1h bars exist (avoids tiny partial-bar baseline spikes)
            if isinstance(ex_klines_1h, list) and ticker and ticker.get("volume_24h") is not None:
                closed_bars = [
                    c for c in ex_klines_1h
                    if c.get("volume") and c.get("close") and c.get("is_closed", True)
                ]
                has_ws_marker = any("is_closed" in c for c in ex_klines_1h)
                if (not has_ws_marker or len(closed_bars) >= 4) and closed_bars:
                    c_qvols = [float(c["volume"]) * float(c["close"]) for c in closed_bars]
                    ex_base = (sum(c_qvols) / len(c_qvols)) * 24.0
                    if ex_base > 0:
                        matched_volumes.append(float(ticker["volume_24h"]))
                        vol_baselines.append(ex_base)

            tv = rec.get("taker_volume")
            if tv and tv.get("buy_sell_ratio") is not None:
                taker_ratios.append(float(tv["buy_sell_ratio"]))

            liqs = rec.get("liquidations")
            if isinstance(liqs, list):
                has_reported_liqs = True
                liq_reported_sources.append(ex_name)
                for lq in liqs:
                    val = float(lq.get("value_usd") or 0.0)
                    if str(lq.get("side")).upper() == "LONG":
                        long_liqs_usd += val
                        long_liq_count += 1
                    else:
                        short_liqs_usd += val
                        short_liq_count += 1

        # Merge optional public WS liquidation stream summary (Binance/Bybit) cleanly
        ws_liq = liquidation_stream_manager.get_recent_summary(sym, exchange=ex_filter)
        if ws_liq["has_reported_liquidations"]:
            has_reported_liqs = True
            long_liqs_usd += ws_liq["long_usd"]
            short_liqs_usd += ws_liq["short_usd"]
            long_liq_count += ws_liq["long_count"]
            short_liq_count += ws_liq["short_count"]

        oi_points: List[Dict[str, Any]] = []
        oi_change_pct: Optional[float] = None
        if oi_start_total > 0 and oi_start_ts and oi_end_ts and oi_end_ts > oi_start_ts:
            oi_change_pct = ((oi_end_total - oi_start_total) / oi_start_total) * 100.0
            oi_points = [
                {
                    "timestamp": oi_start_ts,
                    "open_interest": oi_start_total,
                    "open_interest_value": oi_start_total,
                    "exchange": "matched_venues",
                },
                {
                    "timestamp": oi_end_ts,
                    "open_interest": oi_end_total,
                    "open_interest_value": oi_end_total,
                    "exchange": "matched_venues",
                },
            ]

        eff_vol = sum(matched_volumes) if matched_volumes else (sum(volumes) if volumes else None)
        avg_vol = sum(vol_baselines) if vol_baselines else None
        # Fallback if a single-exchange record set existed without matched pair (e.g. unit test _seed_cache)
        if avg_vol is None and klines_1h and prices and eff_vol is not None:
            c_qvols = [float(c["volume"]) * float(c["close"]) for c in klines_1h if c.get("volume") and c.get("close")]
            if c_qvols:
                avg_vol = (sum(c_qvols) / len(c_qvols)) * 24.0 * max(1, len(volumes))

        freshness_sec: Optional[float] = None
        data_status = DataStatus.UNAVAILABLE
        if collected_times:
            latest_ts = max(collected_times)
            freshness_sec = round(max(0.0, (now - latest_ts).total_seconds()), 1)
            data_status = self.get_data_status(latest_ts)
        elif prices or fundings or imbalances:
            data_status = DataStatus.LIVE

        liq_sources = sorted(
            set(
                liq_reported_sources
                + [
                    ex
                    for ex in ("binance", "bybit")
                    if (not ex_filter or ex_filter == ex) and liquidation_stream_manager.is_feed_connected(ex)
                ]
            )
        )
        sources_map = {
            "price": ",".join(sorted(set(reporting_sources))) or "unavailable",
            "volume": ",".join(sorted(set(reporting_sources))) or "unavailable",
            "funding": ",".join(sorted(set(funding_sources or reporting_sources))) or "unavailable",
            "orderbook": ",".join(sorted(set(orderbook_sources or reporting_sources))) or "unavailable",
            "open_interest": ",".join(sorted(set(oi_sources))) or "insufficient_history",
            "liquidations": ",".join(liq_sources) if liq_sources else "unavailable",
        }

        return {
            "symbol": sym,
            "exchange": ex_filter or "aggregated",
            "price": (sum(prices) / len(prices)) if prices else None,
            "volume_24h": eff_vol,
            "avg_volume": avg_vol,
            "high_24h": max(highs) if highs else None,
            "low_24h": min(lows) if lows else None,
            "price_change_pct_24h": (sum(pct_changes) / len(pct_changes)) if pct_changes else None,
            "avg_funding_rate": (sum(fundings) / len(fundings)) if fundings else None,
            "orderbook_imbalance": (sum(imbalances) / len(imbalances)) if imbalances else None,
            "spread": (sum(spreads) / len(spreads)) if spreads else None,
            "bid_total": sum(bid_totals) if bid_totals else None,
            "ask_total": sum(ask_totals) if ask_totals else None,
            "taker_buy_sell_ratio": (sum(taker_ratios) / len(taker_ratios)) if taker_ratios else None,
            "oi_history": oi_points,
            "oi_change_pct": round(oi_change_pct, 4) if oi_change_pct is not None else None,
            "klines_15m": klines_15m,
            "klines_1h": klines_1h,
            "long_liquidations_usd": long_liqs_usd,
            "short_liquidations_usd": short_liqs_usd,
            "long_liquidation_count": long_liq_count,
            "short_liquidation_count": short_liq_count,
            "has_reported_liquidations": has_reported_liqs,
            "data_freshness_seconds": freshness_sec,
            "data_status": data_status,
            "data_sources": sorted(set(reporting_sources)),
            "sources": sources_map,
        }

    def estimate_liquidation_zones(self, symbol: str) -> List[LiquidationZone]:
        """
        Compute transparent mathematical liquidation zones (10x, 25x, 50x, 100x)
        from current live price and OI context. Clearly flagged is_estimated=True.
        Returns empty list if live price is unavailable (never fabricates prices).
        """
        agg = self.build_aggregated_market_data(symbol)
        price = agg.get("price")
        if not price or price <= 0:
            return []

        records = self.get_cached_symbol(symbol)
        total_oi_usd = sum(
            (r.get("open_interest") or {}).get("open_interest_value") or 0.0
            for r in records.values()
        )
        oi_ctx = total_oi_usd if total_oi_usd > 0 else None

        zones: List[LiquidationZone] = []
        for lev in (10, 25, 50, 100):
            # Approximate maintenance margin buffer ~ 0.9 / leverage
            dist = 0.9 / lev
            long_px = round(price * (1.0 - dist), 2)
            short_px = round(price * (1.0 + dist), 2)
            zones.append(
                LiquidationZone(
                    leverage_tier=f"{lev}x",
                    side="LONG",
                    estimated_price=long_px,
                    distance_pct=round(-dist * 100.0, 2),
                    oi_context_usd=oi_ctx,
                    is_estimated=True,
                    data_status=DataStatus.ESTIMATED,
                    note=f"Estimated {lev}x long liquidation cluster ~{dist * 100:.2f}% below mark price.",
                )
            )
            zones.append(
                LiquidationZone(
                    leverage_tier=f"{lev}x",
                    side="SHORT",
                    estimated_price=short_px,
                    distance_pct=round(dist * 100.0, 2),
                    oi_context_usd=oi_ctx,
                    is_estimated=True,
                    data_status=DataStatus.ESTIMATED,
                    note=f"Estimated {lev}x short liquidation cluster ~{dist * 100:.2f}% above mark price.",
                )
            )
        return zones

    def get_unavailable_liquidation_feeds(self, symbol: str) -> List[UnavailableFeedInfo]:
        """List exchanges where public liquidation feed is unavailable or offline."""
        records = self.get_cached_symbol(symbol)
        unavailable: List[UnavailableFeedInfo] = []
        for name in self._adapters:
            rec = records.get(f"{symbol.upper()}:{name}")
            if liquidation_stream_manager.is_feed_connected(name):
                continue
            if name == "bybit" and (not rec or rec.get("liquidations") is None):
                unavailable.append(
                    UnavailableFeedInfo(
                        exchange="bybit",
                        reason="Bybit V5 lacks public REST liquidation history (real-time WS feed currently offline).",
                    )
                )
            elif name == "binance" and (not rec or rec.get("liquidations") is None):
                unavailable.append(
                    UnavailableFeedInfo(
                        exchange="binance",
                        reason="Binance /fapi/v1/forceOrders REST requires auth (HTTP 401); public WS feed offline.",
                    )
                )
            elif not rec or rec.get("liquidations") is None:
                err = self._adapters[name].health.last_error or "Feed unavailable"
                unavailable.append(UnavailableFeedInfo(exchange=name, reason=err))
        return unavailable

    # ------------------------------------------------------------------
    # Background loop
    # ------------------------------------------------------------------

    async def start(self, warm_up: bool = True) -> None:
        """Start background collection loop, validation hydration, and optional WS liquidation streams."""
        if self._running:
            return
        self._running = True
        try:
            from app.analytics.validation import validation_engine
            await validation_engine.load_approved_threshold()
            await validation_engine.hydrate_active_events()
        except Exception as exc:
            logger.debug("Validation engine startup hydration skipped: %s", exc)

        try:
            await liquidation_stream_manager.start()
        except Exception as exc:
            logger.debug("WS liquidation listener start skipped: %s", exc)

        for ws_col in (binance_ws_collector, bybit_ws_collector):
            try:
                await ws_col.start()
            except Exception as exc:
                logger.debug("WS market-data collector start skipped: %s", exc)

        if warm_up:
            self._task = asyncio.create_task(self._loop(run_immediately=True))
        else:
            self._task = asyncio.create_task(self._loop(run_immediately=False))
        logger.info("Market collector started (interval=%ds)", settings.COLLECTION_INTERVAL_SECONDS)

    async def _loop(self, run_immediately: bool = True) -> None:
        if run_immediately:
            try:
                await self.collect_all()
            except Exception as exc:
                logger.error("Initial warm-up collection error: %s", exc)

        while self._running:
            await asyncio.sleep(settings.COLLECTION_INTERVAL_SECONDS)
            if not self._running:
                break
            try:
                await self.collect_all()
            except Exception as exc:
                logger.error("Collection loop error: %s", exc)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        try:
            await liquidation_stream_manager.stop()
        except Exception as exc:
            logger.debug("WS liquidation listener stop error: %s", exc)
        for ws_col in (binance_ws_collector, bybit_ws_collector):
            try:
                await ws_col.stop()
            except Exception as exc:
                logger.debug("WS market-data collector stop error: %s", exc)
        for adapter in self._adapters.values():
            await adapter.close()
        logger.info("Market collector stopped")


market_collector = MarketCollector()
