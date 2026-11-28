"""FastAPI REST and WebSocket routes for the crypto analytics platform."""

from __future__ import annotations

from bisect import bisect_left
import csv
import io
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.assistant import explain_market
from app.analytics.backtesting import backtest_coordinator
from app.analytics.ml_experimental import evaluate_experimental_model
from app.analytics.outcome_evaluator import backfill_observation_outcomes, normalize_utc
from app.analytics.parameter_optimizer import parameter_optimizer
from app.analytics.pressure import analyze_pressure
from app.analytics.signals import get_signal_history
from app.analytics.squeeze import analyze_squeeze
from app.analytics.validation import (
    get_squeeze_events,
    get_validation_audit_logs,
    validation_engine,
)
from app.collectors.liquidation_stream import liquidation_stream_manager
from app.collectors.market_collector import market_collector
from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import get_db
from app.models.models import (
    FundingHistory,
    LiquidationEvent,
    MarketSnapshot,
    OpenInterestHistory,
)
from app.schemas.schemas import (
    AIExplainRequest,
    AIExplainResponse,
    CandleResponse,
    ConfigRollbackRequest,
    DataHealthItem,
    DataHealthResponse,
    DataStatus,
    ExchangeListResponse,
    ExchangeStatusResponse,
    FullConfigApproveRequest,
    FullConfigStateResponse,
    FullOptimizationReport,
    FundingAggregateResponse,
    FundingRateResponse,
    HealthResponse,
    HistoricalBackfillResponse,
    HistoryPointResponse,
    HistoryResponse,
    KlinesResponse,
    LiquidationEventResponse,
    LiquidationSummaryResponse,
    MarketListResponse,
    MarketOverviewItem,
    MarketOverviewResponse,
    MarketSnapshotResponse,
    OpenInterestAggregateResponse,
    OpenInterestResponse,
    OrderBookResponse,
    PressureAnalysisResponse,
    SignalHistoryResponse,
    SignalResponse,
    SignalValidationResponse,
    SqueezeAnalysisResponse,
    SqueezeEventListResponse,
    ThresholdApproveRequest,
    ThresholdConfigResponse,
    ThresholdOptimizationReport,
    ValidationAuditListResponse,
)
from app.services.cache_service import cache_service
from app.services.websocket_manager import ws_manager

logger = get_logger(__name__)

router = APIRouter()
v1_router = APIRouter(prefix="/api/v1")


def _validate_symbol(symbol: str) -> str:
    sym = symbol.upper().strip()
    if sym not in settings.SUPPORTED_SYMBOLS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported symbol '{symbol}'. Supported: {', '.join(settings.SUPPORTED_SYMBOLS)}",
        )
    return sym


def _validate_exchange(exchange: Optional[str]) -> Optional[str]:
    if exchange is None or exchange.lower().strip() in ("", "all"):
        return None
    ex = exchange.lower().strip()
    if ex not in settings.SUPPORTED_EXCHANGES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported exchange '{exchange}'. Supported: {', '.join(settings.SUPPORTED_EXCHANGES)}",
        )
    return ex


def _build_exchange_status_list() -> List[ExchangeStatusResponse]:
    statuses: List[ExchangeStatusResponse] = []
    for name, adapter in market_collector.adapters.items():
        h = adapter.health
        cb_open = adapter.circuit_breaker.is_open
        ws_live = market_collector.is_ws_fallback_healthy(name)
        rest_blocked = bool(cb_open or market_collector.is_rest_geo_blocked(name))
        healthy = (h.is_healthy and not cb_open) or ws_live
        ws_fallback_active = bool(ws_live and (rest_blocked or not h.is_healthy))
        if ws_fallback_active:
            transport_mode = "WS_FALLBACK"
        elif h.is_healthy and not cb_open and h.last_success is not None:
            transport_mode = "REST"
        elif healthy:
            transport_mode = "REST"
        else:
            transport_mode = "UNAVAILABLE"

        if h.last_success is None and h.total_requests == 0 and not ws_live:
            ds = DataStatus.DELAYED
        elif healthy:
            ds = DataStatus.LIVE
        else:
            ds = DataStatus.UNAVAILABLE
        statuses.append(
            ExchangeStatusResponse(
                exchange=name,
                is_healthy=healthy,
                circuit_breaker_open=cb_open,
                last_success=h.last_success,
                last_failure=h.last_failure,
                last_error=h.last_error,
                consecutive_failures=h.consecutive_failures,
                total_requests=h.total_requests,
                total_errors=h.total_errors,
                avg_response_ms=h.avg_response_ms,
                transport_mode=transport_mode,
                ws_fallback_active=ws_fallback_active,
                rest_blocked=rest_blocked,
                data_status=ds,
            )
        )
    return statuses


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@router.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check() -> HealthResponse:
    statuses = _build_exchange_status_list()
    healthy_count = sum(1 for s in statuses if s.is_healthy)
    ds = DataStatus.LIVE if healthy_count > 0 else DataStatus.DELAYED
    return HealthResponse(
        status="ok",
        timestamp=datetime.now(timezone.utc),
        version="1.0.0",
        exchanges_healthy=healthy_count,
        exchanges_total=len(statuses),
        collector_running=market_collector.is_running,
        ws_connections=ws_manager.active_count,
        data_status=ds,
    )


# ---------------------------------------------------------------------------
# Overview & Markets
# ---------------------------------------------------------------------------

@v1_router.get("/overview", response_model=MarketOverviewResponse, tags=["Markets"])
async def get_overview() -> MarketOverviewResponse:
    items: List[MarketOverviewItem] = []
    any_live = False

    for sym in settings.SUPPORTED_SYMBOLS:
        agg = market_collector.build_aggregated_market_data(sym)
        records = market_collector.get_cached_symbol(sym)
        reporting = sum(1 for r in records.values() if r.get("ticker") is not None)
        total_oi_usd = sum(
            (r.get("open_interest") or {}).get("open_interest_value") or 0.0
            for r in records.values()
        )

        vol_pct = None
        if agg.get("high_24h") and agg.get("low_24h") and agg.get("price") and agg["price"] > 0:
            vol_pct = round(((agg["high_24h"] - agg["low_24h"]) / agg["price"]) * 100.0, 2)

        if reporting > 0:
            any_live = True
            ts_list = [
                normalize_utc(r.get("collected_at"))
                for r in records.values()
                if r.get("ticker")
            ]
            valid_ts = [t for t in ts_list if t is not None]
            latest_ts = max(valid_ts) if valid_ts else None
            ds = market_collector.get_data_status(latest_ts)
        else:
            ds = DataStatus.UNAVAILABLE

        items.append(
            MarketOverviewItem(
                symbol=sym,
                avg_price=round(agg["price"], 4) if agg.get("price") else None,
                total_volume_24h=round(agg["volume_24h"], 2) if agg.get("volume_24h") is not None else None,
                price_change_pct_24h=(
                    round(agg["price_change_pct_24h"], 2)
                    if agg.get("price_change_pct_24h") is not None
                    else None
                ),
                total_open_interest_usd=round(total_oi_usd, 2) if total_oi_usd > 0 else None,
                avg_funding_rate=agg.get("avg_funding_rate"),
                volatility_pct=vol_pct,
                exchanges_reporting=reporting,
                data_status=ds,
            )
        )

    return MarketOverviewResponse(
        markets=items,
        timestamp=datetime.now(timezone.utc),
        data_status=DataStatus.LIVE if any_live else DataStatus.UNAVAILABLE,
    )


@v1_router.get("/markets", response_model=MarketListResponse, tags=["Markets"])
async def get_markets(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> MarketListResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    records = market_collector.get_cached_symbol(sym, exchange=ex)

    markets: List[MarketSnapshotResponse] = []
    for name in ([ex] if ex else settings.SUPPORTED_EXCHANGES):
        rec = records.get(f"{sym}:{name}")
        ticker = rec.get("ticker") if rec else None
        if ticker:
            bid = ticker.get("bid_price")
            ask = ticker.get("ask_price")
            ds = market_collector.get_data_status(rec.get("collected_at"))
            markets.append(
                MarketSnapshotResponse(
                    symbol=sym,
                    exchange=name,
                    timestamp=ticker.get("timestamp"),
                    price=ticker.get("price"),
                    volume_24h=ticker.get("volume_24h"),
                    high_24h=ticker.get("high_24h"),
                    low_24h=ticker.get("low_24h"),
                    price_change_pct_24h=ticker.get("price_change_pct_24h"),
                    bid_price=bid,
                    ask_price=ask,
                    spread=(ask - bid) if (ask and bid) else None,
                    data_status=ds,
                )
            )
        else:
            markets.append(
                MarketSnapshotResponse(
                    symbol=sym,
                    exchange=name,
                    data_status=DataStatus.UNAVAILABLE,
                )
            )

    any_live = any(m.data_status != DataStatus.UNAVAILABLE for m in markets)
    return MarketListResponse(
        symbol=sym,
        markets=markets,
        timestamp=datetime.now(timezone.utc),
        data_status=DataStatus.LIVE if any_live else DataStatus.UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# Exchanges
# ---------------------------------------------------------------------------

@v1_router.get("/exchanges", response_model=ExchangeListResponse, tags=["Exchanges"])
async def get_exchanges() -> ExchangeListResponse:
    statuses = _build_exchange_status_list()
    any_ok = any(s.is_healthy for s in statuses)
    return ExchangeListResponse(
        exchanges=statuses,
        data_status=DataStatus.LIVE if any_ok else DataStatus.UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# Orderbook & Klines
# ---------------------------------------------------------------------------

@v1_router.get("/orderbook", response_model=OrderBookResponse, tags=["Markets"])
async def get_orderbook(
    symbol: str = Query("BTCUSDT"),
    exchange: str = Query("binance"),
    depth: int = Query(20, ge=5, le=100),
) -> OrderBookResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange) or "binance"
    adapter = market_collector.adapters.get(ex)
    if adapter is None:
        raise HTTPException(status_code=404, detail=f"Exchange adapter '{ex}' not configured")

    cache_key = f"orderbook:{sym}:{ex}:{depth}"
    ob = None
    if not market_collector.should_skip_rest(ex):
        ob = await cache_service.get_or_fetch(
            cache_key, lambda: adapter.get_orderbook(sym, depth=depth)
        )
    if ob is None:
        # Fallback to collector/WS cache if REST skipped or failed
        rec = market_collector.get_cached_symbol(sym, exchange=ex).get(f"{sym}:{ex}")
        ob = rec.get("orderbook") if rec else None
        if ob is None:
            ws_col = market_collector.get_ws_collector(ex)
            if ws_col is not None:
                ob = ws_col.get_orderbook(sym)

    if ob is None:
        return OrderBookResponse(
            symbol=sym,
            exchange=ex,
            timestamp=datetime.now(timezone.utc),
            data_status=DataStatus.UNAVAILABLE,
        )

    return OrderBookResponse(
        symbol=sym,
        exchange=ex,
        timestamp=ob.get("timestamp"),
        bids=ob.get("bids", []),
        asks=ob.get("asks", []),
        bid_total=ob.get("bid_total"),
        ask_total=ob.get("ask_total"),
        spread=ob.get("spread"),
        imbalance_ratio=ob.get("imbalance_ratio"),
        data_status=DataStatus.LIVE,
    )


@v1_router.get("/klines", response_model=KlinesResponse, tags=["Markets"])
async def get_klines(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
    interval: str = Query("1h"),
    limit: int = Query(100, ge=10, le=500),
) -> KlinesResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)

    # Pick requested exchange or first healthy adapter
    candidates = [ex] if ex else [
        name
        for name in settings.SUPPORTED_EXCHANGES
        if name in market_collector.adapters
    ]
    # Order REST-healthy adapters first when exchange=None (prevents wasted blocked REST attempts)
    if ex is None:
        candidates.sort(
            key=lambda n: (
                market_collector.should_skip_rest(n),
                not (
                    market_collector.adapters[n].health.is_healthy
                    and not market_collector.adapters[n].circuit_breaker.is_open
                ),
            )
        )

    raw_candles = None
    chosen_exchange = candidates[0] if candidates else "binance"
    for cand in candidates:
        adapter = market_collector.adapters.get(cand)
        if not adapter:
            continue
        cache_key = f"klines:{sym}:{cand}:{interval}:{limit}"
        if not market_collector.should_skip_rest(cand):
            raw_candles = await cache_service.get_or_fetch(
                cache_key, lambda a=adapter: a.get_klines(sym, interval=interval, limit=limit)
            )
        if not raw_candles:
            rec = market_collector.get_cached_symbol(sym, exchange=cand).get(f"{sym}:{cand}")
            cached_k = rec.get(f"klines_{interval}") if rec else None
            if isinstance(cached_k, list) and cached_k:
                raw_candles = cached_k[-limit:]
            else:
                ws_col = market_collector.get_ws_collector(cand)
                ws_k = ws_col.get_klines(sym, interval=interval) if ws_col is not None else None
                if isinstance(ws_k, list) and ws_k:
                    raw_candles = ws_k[-limit:]
        if raw_candles:
            chosen_exchange = cand
            break

    if not raw_candles:
        return KlinesResponse(
            symbol=sym,
            exchange=chosen_exchange,
            interval=interval,
            candles=[],
            timestamp=datetime.now(timezone.utc),
            data_status=DataStatus.UNAVAILABLE,
        )

    candles = [
        CandleResponse(
            timestamp=c["timestamp"],
            open=c["open"],
            high=c["high"],
            low=c["low"],
            close=c["close"],
            volume=c["volume"],
            taker_buy_volume=c.get("taker_buy_volume"),
            taker_sell_volume=c.get("taker_sell_volume"),
            data_status=DataStatus.LIVE,
        )
        for c in raw_candles
    ]
    return KlinesResponse(
        symbol=sym,
        exchange=chosen_exchange,
        interval=interval,
        candles=candles,
        timestamp=datetime.now(timezone.utc),
        data_status=DataStatus.LIVE,
    )


# ---------------------------------------------------------------------------
# Open Interest & Funding
# ---------------------------------------------------------------------------

@v1_router.get("/open-interest", response_model=OpenInterestAggregateResponse, tags=["Derivatives"])
async def get_open_interest(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> OpenInterestAggregateResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    records = market_collector.get_cached_symbol(sym, exchange=ex)

    exchanges_list: List[OpenInterestResponse] = []
    total_oi_usd = 0.0
    has_val = False

    for name in ([ex] if ex else settings.SUPPORTED_EXCHANGES):
        rec = records.get(f"{sym}:{name}")
        oi = rec.get("open_interest") if rec else None
        if oi:
            val = oi.get("open_interest_value")
            if val:
                total_oi_usd += val
                has_val = True
            ds = (
                DataStatus.ESTIMATED
                if oi.get("is_estimated")
                else market_collector.get_data_status(rec.get("collected_at"))
            )
            exchanges_list.append(
                OpenInterestResponse(
                    symbol=sym,
                    exchange=name,
                    timestamp=oi.get("timestamp"),
                    open_interest=oi.get("open_interest"),
                    open_interest_value=val,
                    data_status=ds,
                )
            )
        else:
            exchanges_list.append(
                OpenInterestResponse(
                    symbol=sym,
                    exchange=name,
                    data_status=DataStatus.UNAVAILABLE,
                )
            )

    any_live = any(e.data_status != DataStatus.UNAVAILABLE for e in exchanges_list)
    return OpenInterestAggregateResponse(
        symbol=sym,
        total_open_interest_value=round(total_oi_usd, 2) if has_val else None,
        exchanges=exchanges_list,
        timestamp=datetime.now(timezone.utc),
        data_status=DataStatus.LIVE if any_live else DataStatus.UNAVAILABLE,
    )


@v1_router.get("/funding", response_model=FundingAggregateResponse, tags=["Derivatives"])
async def get_funding(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> FundingAggregateResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    records = market_collector.get_cached_symbol(sym, exchange=ex)

    items: List[FundingRateResponse] = []
    rates: List[float] = []

    for name in ([ex] if ex else settings.SUPPORTED_EXCHANGES):
        rec = records.get(f"{sym}:{name}")
        f = rec.get("funding") if rec else None
        if f and f.get("funding_rate") is not None:
            rate = f["funding_rate"]
            rates.append(rate)
            items.append(
                FundingRateResponse(
                    symbol=sym,
                    exchange=name,
                    timestamp=f.get("timestamp"),
                    funding_rate=rate,
                    predicted_rate=f.get("predicted_rate"),
                    annualized_rate=round(rate * 3 * 365 * 100, 4),
                    next_funding_time=f.get("next_funding_time"),
                    data_status=market_collector.get_data_status(rec.get("collected_at")),
                )
            )
        else:
            items.append(
                FundingRateResponse(
                    symbol=sym,
                    exchange=name,
                    data_status=DataStatus.UNAVAILABLE,
                )
            )

    avg_rate = sum(rates) / len(rates) if rates else None
    return FundingAggregateResponse(
        symbol=sym,
        avg_funding_rate=avg_rate,
        exchanges=items,
        timestamp=datetime.now(timezone.utc),
        data_status=DataStatus.LIVE if rates else DataStatus.UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# Liquidations
# ---------------------------------------------------------------------------

@v1_router.get("/liquidations", response_model=LiquidationSummaryResponse, tags=["Derivatives"])
async def get_liquidations(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> LiquidationSummaryResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)

    stmt = select(LiquidationEvent).where(
        LiquidationEvent.symbol == sym,
        LiquidationEvent.is_estimated.is_(False),
    )
    if ex:
        stmt = stmt.where(LiquidationEvent.exchange == ex)

    total_res = await db.execute(select(func.count()).select_from(stmt.subquery()))
    total_reported = int(total_res.scalar() or 0)

    offset = (page - 1) * size
    rows_res = await db.execute(
        stmt.order_by(desc(LiquidationEvent.timestamp)).offset(offset).limit(size)
    )
    rows = rows_res.scalars().all()

    reported_events: List[LiquidationEventResponse] = []
    long_usd = 0.0
    short_usd = 0.0
    long_count = 0
    short_count = 0

    for r in rows:
        val = r.value_usd or 0.0
        if r.side.upper() == "LONG":
            long_usd += val
            long_count += 1
        else:
            short_usd += val
            short_count += 1
        reported_events.append(
            LiquidationEventResponse(
                symbol=r.symbol,
                exchange=r.exchange,
                timestamp=r.timestamp,
                side=r.side,
                quantity=r.quantity,
                price=r.price,
                value_usd=r.value_usd,
                is_estimated=False,
                data_status=DataStatus.EXCHANGE_REPORTED,
            )
        )

    estimated_zones = market_collector.estimate_liquidation_zones(sym)
    unavailable = market_collector.get_unavailable_liquidation_feeds(sym)

    if reported_events:
        ds = DataStatus.EXCHANGE_REPORTED
    elif estimated_zones:
        ds = DataStatus.ESTIMATED
    else:
        ds = DataStatus.UNAVAILABLE

    return LiquidationSummaryResponse(
        symbol=sym,
        total_long_liquidations_usd=round(long_usd, 2),
        total_short_liquidations_usd=round(short_usd, 2),
        long_count=long_count,
        short_count=short_count,
        reported_events=reported_events,
        estimated_zones=estimated_zones,
        unavailable_exchanges=unavailable,
        recent_events=reported_events,
        page=page,
        page_size=size,
        total_reported=total_reported,
        timestamp=datetime.now(timezone.utc),
        data_status=ds,
    )


# ---------------------------------------------------------------------------
# Analytics: Pressure, Squeeze, Signals, ML
# ---------------------------------------------------------------------------

@v1_router.get("/analytics/pressure", response_model=PressureAnalysisResponse, tags=["Analytics"])
async def get_pressure_analysis(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> PressureAnalysisResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    agg = market_collector.build_aggregated_market_data(sym, exchange=ex)
    return analyze_pressure(agg)


@v1_router.get("/analytics/squeeze", response_model=SqueezeAnalysisResponse, tags=["Analytics"])
async def get_squeeze_analysis(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> SqueezeAnalysisResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    agg = market_collector.build_aggregated_market_data(sym, exchange=ex)
    approved = await validation_engine.load_approved_threshold()
    active_params = validation_engine.get_active_parameters_sync()
    pressure = analyze_pressure(agg)
    agg["net_score"] = pressure.net_score
    squeeze = analyze_squeeze(agg, approved_threshold=approved, params=active_params)
    val = validation_engine.preview_validation(agg, approved_threshold=approved, params=active_params)
    squeeze.squeeze_confirmed = val.squeeze_confirmed
    squeeze.lifecycle_status = val.lifecycle_status
    squeeze.active_event_id = val.active_event_id
    squeeze.reason_code = val.reason_code
    squeeze.long_entry_confirmed = val.long_entry.confirmed
    squeeze.long_entry_status = val.long_entry.status
    squeeze.long_entry_reason = val.long_entry.reason
    return squeeze


@v1_router.get("/validation/status", response_model=SignalValidationResponse, tags=["Validation"])
async def get_validation_status(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
) -> SignalValidationResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)
    approved = await validation_engine.load_approved_threshold()
    active_params = validation_engine.get_active_parameters_sync()
    agg = market_collector.build_aggregated_market_data(sym, exchange=ex)
    return validation_engine.preview_validation(agg, approved_threshold=approved, params=active_params)


@v1_router.get("/validation/events", response_model=SqueezeEventListResponse, tags=["Validation"])
async def list_validation_events(
    symbol: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=100),
) -> SqueezeEventListResponse:
    sym = _validate_symbol(symbol) if symbol else None
    return await get_squeeze_events(symbol=sym, status=status, page=page, size=size)


@v1_router.get("/validation/audit", response_model=ValidationAuditListResponse, tags=["Validation"])
async def list_validation_audit(
    symbol: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    reason_code: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(30, ge=1, le=100),
) -> ValidationAuditListResponse:
    sym = _validate_symbol(symbol) if symbol else None
    return await get_validation_audit_logs(
        symbol=sym,
        category=category,
        reason_code=reason_code,
        page=page,
        size=size,
    )


@v1_router.get("/validation/threshold", response_model=ThresholdConfigResponse, tags=["Backtest & Thresholds"])
async def get_threshold_configuration() -> ThresholdConfigResponse:
    return await backtest_coordinator.get_threshold_config()


@v1_router.get("/validation/backtest", response_model=ThresholdOptimizationReport, tags=["Backtest & Thresholds"])
async def get_backtest_and_optimization_report(
    symbol: Optional[str] = Query(None),
) -> ThresholdOptimizationReport:
    sym = _validate_symbol(symbol) if symbol else None
    return await backtest_coordinator.get_latest_report(symbol=sym)


@v1_router.post("/validation/threshold/optimize", response_model=ThresholdOptimizationReport, tags=["Backtest & Thresholds"])
async def trigger_threshold_optimization(
    symbol: Optional[str] = Query(None),
) -> ThresholdOptimizationReport:
    """Run non-blocking chronological backtest & threshold discovery (NEVER changes live threshold automatically)."""
    sym = _validate_symbol(symbol) if symbol else None
    return await backtest_coordinator.run_optimization(symbol=sym)


@v1_router.post("/validation/threshold/approve", response_model=ThresholdConfigResponse, tags=["Backtest & Thresholds"])
async def approve_new_threshold(payload: ThresholdApproveRequest) -> ThresholdConfigResponse:
    """Explicit user approval endpoint to update live minimum Signal Strength threshold."""
    return await backtest_coordinator.approve_threshold(
        new_threshold=payload.threshold,
        approved_by=payload.approved_by,
        rationale=payload.rationale,
    )


@v1_router.get("/optimization/report", response_model=FullOptimizationReport, tags=["Parameter Optimization"])
async def get_full_optimization_report() -> FullOptimizationReport:
    """Return latest 8-phase full 6-condition parameter optimization report."""
    return await parameter_optimizer.get_latest_report_async()


@v1_router.post("/optimization/run", response_model=FullOptimizationReport, tags=["Parameter Optimization"])
async def trigger_full_optimization(
    background: bool = Query(False),
    min_events_required: Optional[int] = Query(None, ge=5, le=500),
) -> FullOptimizationReport:
    """Run full historical 6-condition + weight + threshold optimization (NEVER auto-applies live config)."""
    if background:
        return parameter_optimizer.start_background_optimization(min_events_required=min_events_required)
    return await parameter_optimizer.run_full_optimization(min_events_required=min_events_required)


@v1_router.post("/optimization/reconstruct", tags=["Parameter Optimization"])
async def reconstruct_historical_dataset(
    limit_15m: int = Query(500, ge=48, le=1000),
) -> Dict[str, Any]:
    """Reconstruct causal public historical 15m bars from Binance/Bybit REST + recorded DB snapshots."""
    return await parameter_optimizer.reconstruct_historical_observations(limit_15m=limit_15m)


@v1_router.post("/optimization/backfill", response_model=HistoricalBackfillResponse, tags=["Parameter Optimization"])
async def backfill_historical_outcomes(
    dry_run: bool = Query(False),
    force_repair: bool = Query(False),
) -> HistoricalBackfillResponse:
    """Idempotent 60-minute forward outcome backfill across pending/corrupted observations (supports dry-run)."""
    return await backfill_observation_outcomes(dry_run=dry_run, force_repair=force_repair, fetch_missing_candles=True)


@v1_router.get("/optimization/config", response_model=FullConfigStateResponse, tags=["Parameter Optimization"])
async def get_full_configuration_state() -> FullConfigStateResponse:
    """Return active live 6-condition configuration and full approval/rollback version history."""
    return await parameter_optimizer.get_config_state()


@v1_router.post("/optimization/approve", response_model=FullConfigStateResponse, tags=["Parameter Optimization"])
async def approve_full_configuration(payload: FullConfigApproveRequest) -> FullConfigStateResponse:
    """Explicit user approval endpoint applying a recommended 6-condition + weight + threshold config."""
    try:
        return await parameter_optimizer.approve_configuration(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@v1_router.post("/optimization/rollback", response_model=FullConfigStateResponse, tags=["Parameter Optimization"])
async def rollback_full_configuration(payload: ConfigRollbackRequest) -> FullConfigStateResponse:
    """Roll back live detector parameters cleanly to a prior OptimizationConfigVersion."""
    try:
        return await parameter_optimizer.rollback_configuration(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@v1_router.get("/analytics/ml-status", tags=["Analytics"])
async def get_ml_status(
    symbol: str = Query("BTCUSDT"),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    sym = _validate_symbol(symbol)
    res = await db.execute(
        select(MarketSnapshot)
        .where(MarketSnapshot.symbol == sym)
        .order_by(MarketSnapshot.timestamp)
        .limit(2000)
    )
    rows = res.scalars().all()
    snapshots = [
        {
            "timestamp": r.timestamp,
            "price": r.price,
            "volume_24h": r.volume_24h,
            "price_change_pct_24h": r.price_change_pct_24h,
        }
        for r in rows
    ]
    result = evaluate_experimental_model(snapshots)
    result["symbol"] = sym
    result["data_status"] = (
        DataStatus.LIVE.value
        if result["status"] == "TRAINED_EXPERIMENTAL"
        else DataStatus.UNAVAILABLE.value
    )
    return result


@v1_router.get("/signals", response_model=List[SignalResponse], tags=["Signals"])
async def get_latest_signals(
    symbol: Optional[str] = Query(None),
    signal_type: Optional[str] = Query(None),
    exchange: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
) -> List[SignalResponse]:
    sym = _validate_symbol(symbol) if symbol else None
    ex = _validate_exchange(exchange)
    signals, _, _ = await get_signal_history(
        symbol=sym, signal_type=signal_type, exchange=ex, page=1, size=limit
    )
    return signals


@v1_router.get("/signals/history", response_model=SignalHistoryResponse, tags=["Signals"])
async def get_signals_history(
    symbol: Optional[str] = Query(None),
    signal_type: Optional[str] = Query(None),
    exchange: Optional[str] = Query(None),
    start: Optional[datetime] = Query(None),
    end: Optional[datetime] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
) -> SignalHistoryResponse:
    sym = _validate_symbol(symbol) if symbol else None
    ex = _validate_exchange(exchange)
    signals, total, pages = await get_signal_history(
        symbol=sym,
        signal_type=signal_type,
        exchange=ex,
        start=start,
        end=end,
        page=page,
        size=size,
    )
    return SignalHistoryResponse(
        symbol=sym or "ALL",
        signals=signals,
        total=total,
        page=page,
        page_size=size,
        pages=pages,
        data_status=DataStatus.LIVE if signals else DataStatus.UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# History & CSV Export
# ---------------------------------------------------------------------------

@v1_router.get("/history", response_model=HistoryResponse, tags=["History"])
async def get_history(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
    interval: str = Query("1h"),
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> HistoryResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)

    stmt = select(MarketSnapshot).where(MarketSnapshot.symbol == sym)
    if ex:
        stmt = stmt.where(MarketSnapshot.exchange == ex)

    count_res = await db.execute(select(func.count()).select_from(stmt.subquery()))
    total = int(count_res.scalar() or 0)

    offset = (page - 1) * size
    snap_res = await db.execute(
        stmt.order_by(desc(MarketSnapshot.timestamp)).offset(offset).limit(size)
    )
    snapshots = snap_res.scalars().all()

    # Match each snapshot chronologically to its nearest OI & funding row within the same cycle
    oi_series: Dict[str, Tuple[List[float], List[OpenInterestHistory]]] = {}
    fr_series: Dict[str, Tuple[List[float], List[FundingHistory]]] = {}

    if snapshots:
        ordered_snaps = list(reversed(snapshots))
        snap_times = [normalize_utc(s.timestamp) for s in ordered_snaps]
        valid_times = [t for t in snap_times if t is not None]
        if valid_times:
            t_min = min(valid_times) - timedelta(seconds=120)
            t_max = max(valid_times) + timedelta(seconds=120)

            oi_stmt = select(OpenInterestHistory).where(
                OpenInterestHistory.symbol == sym,
                OpenInterestHistory.timestamp >= t_min,
                OpenInterestHistory.timestamp <= t_max,
            )
            fr_stmt = select(FundingHistory).where(
                FundingHistory.symbol == sym,
                FundingHistory.timestamp >= t_min,
                FundingHistory.timestamp <= t_max,
            )
            if ex:
                oi_stmt = oi_stmt.where(OpenInterestHistory.exchange == ex)
                fr_stmt = fr_stmt.where(FundingHistory.exchange == ex)

            oi_rows = (
                await db.execute(oi_stmt.order_by(OpenInterestHistory.timestamp))
            ).scalars().all()
            fr_rows = (
                await db.execute(fr_stmt.order_by(FundingHistory.timestamp))
            ).scalars().all()

            for r in oi_rows:
                rt = normalize_utc(r.timestamp)
                if rt is not None:
                    ts_list, row_list = oi_series.setdefault(r.exchange, ([], []))
                    ts_list.append(rt.timestamp())
                    row_list.append(r)

            for r in fr_rows:
                rt = normalize_utc(r.timestamp)
                if rt is not None:
                    ts_list, row_list = fr_series.setdefault(r.exchange, ([], []))
                    ts_list.append(rt.timestamp())
                    row_list.append(r)
    else:
        ordered_snaps = []

    def _nearest_row(series_map: Dict[str, Tuple[List[float], List[Any]]], exchange_name: str, snap_ts: Optional[datetime], max_sec: float = 120.0) -> Optional[Any]:
        if snap_ts is None or exchange_name not in series_map:
            return None
        ts_list, row_list = series_map[exchange_name]
        if not ts_list:
            return None
        target = snap_ts.timestamp()
        idx = bisect_left(ts_list, target)
        best_row = None
        best_diff = max_sec + 1.0
        for cand_idx in (idx - 1, idx):
            if 0 <= cand_idx < len(ts_list):
                diff = abs(ts_list[cand_idx] - target)
                if diff < best_diff:
                    best_diff = diff
                    best_row = row_list[cand_idx]
        return best_row if best_diff <= max_sec else None

    points: List[HistoryPointResponse] = []
    for s in ordered_snaps:
        s_utc = normalize_utc(s.timestamp)
        oi_row = _nearest_row(oi_series, s.exchange, s_utc)
        fr_row = _nearest_row(fr_series, s.exchange, s_utc)
        points.append(
            HistoryPointResponse(
                timestamp=s.timestamp,
                exchange=s.exchange,
                price=s.price,
                volume=s.volume_24h,
                open_interest=oi_row.open_interest if oi_row else None,
                open_interest_value=oi_row.open_interest_value if oi_row else None,
                funding_rate=fr_row.funding_rate if fr_row else None,
                data_status=DataStatus.LIVE,
            )
        )

    return HistoryResponse(
        symbol=sym,
        exchange=ex,
        interval=interval,
        data=points,
        total=total,
        page=page,
        page_size=size,
        data_status=DataStatus.LIVE if points else DataStatus.UNAVAILABLE,
    )


@v1_router.get("/history/export", tags=["History"])
async def export_history_csv(
    symbol: str = Query("BTCUSDT"),
    exchange: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    sym = _validate_symbol(symbol)
    ex = _validate_exchange(exchange)

    stmt = select(MarketSnapshot).where(MarketSnapshot.symbol == sym)
    if ex:
        stmt = stmt.where(MarketSnapshot.exchange == ex)
    rows = (
        await db.execute(stmt.order_by(desc(MarketSnapshot.timestamp)).limit(limit))
    ).scalars().all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "timestamp",
            "symbol",
            "exchange",
            "price",
            "volume_24h",
            "high_24h",
            "low_24h",
            "price_change_pct_24h",
            "bid_price",
            "ask_price",
            "spread",
            "data_status",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.timestamp.isoformat() if r.timestamp else "",
                r.symbol,
                r.exchange,
                r.price,
                r.volume_24h,
                r.high_24h,
                r.low_24h,
                r.price_change_pct_24h,
                r.bid_price,
                r.ask_price,
                r.spread,
                r.data_status,
            ]
        )

    buf.seek(0)
    filename = f"market_history_{sym}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# AI Assistant & Data Health
# ---------------------------------------------------------------------------

@v1_router.post("/ai/explain", response_model=AIExplainResponse, tags=["AI Assistant"])
async def post_ai_explain(payload: AIExplainRequest) -> AIExplainResponse:
    sym = _validate_symbol(payload.symbol)
    ex = _validate_exchange(payload.exchange)
    return await explain_market(payload.question, symbol=sym, exchange=ex)


@v1_router.get("/data-health", response_model=DataHealthResponse, tags=["System"])
async def get_data_health() -> DataHealthResponse:
    all_data = market_collector.get_cached_data()
    items: List[DataHealthItem] = []
    healthy_checks = 0
    total_checks = 0
    now = datetime.now(timezone.utc)

    for sym in settings.SUPPORTED_SYMBOLS:
        for ex in settings.SUPPORTED_EXCHANGES:
            rec = all_data.get(f"{sym}:{ex}", {})
            collected_at = normalize_utc(rec.get("collected_at"))
            age = (
                round((now - collected_at).total_seconds(), 1)
                if isinstance(collected_at, datetime)
                else None
            )
            has_price = rec.get("ticker") is not None
            has_vol = bool(rec.get("ticker") and rec["ticker"].get("volume_24h") is not None)
            has_oi = rec.get("open_interest") is not None
            has_funding = rec.get("funding") is not None
            has_liqs = bool(
                rec.get("liquidations") is not None
                or liquidation_stream_manager.is_feed_connected(ex)
            )
            has_ob = rec.get("orderbook") is not None
            has_klines = bool(rec.get("klines_1h"))

            ds = market_collector.get_data_status(collected_at)
            adapter = market_collector.adapters.get(ex)
            err_count = adapter.health.total_errors if adapter else 0

            total_checks += 1
            if has_price:
                healthy_checks += 1

            items.append(
                DataHealthItem(
                    exchange=ex,
                    symbol=sym,
                    has_price=has_price,
                    has_volume=has_vol,
                    has_oi=has_oi,
                    has_funding=has_funding,
                    has_liquidations=has_liqs,
                    has_orderbook=has_ob,
                    has_klines=has_klines,
                    last_update=collected_at,
                    age_seconds=age,
                    error_count=err_count,
                    data_status=ds,
                )
            )

    overall = round((healthy_checks / total_checks) * 100.0, 1) if total_checks > 0 else 0.0
    exchanges = _build_exchange_status_list()

    return DataHealthResponse(
        items=items,
        exchanges=exchanges,
        overall_health=overall,
        timestamp=now,
        data_status=DataStatus.LIVE if overall > 0 else DataStatus.UNAVAILABLE,
    )


# ---------------------------------------------------------------------------
# WebSocket /ws/market
# ---------------------------------------------------------------------------

def build_ws_snapshot_payload() -> Dict[str, Any]:
    """Assemble compact real-time market + pressure + squeeze validation snapshot for WebSocket."""
    payload: Dict[str, Any] = {"symbols": {}}
    approved = validation_engine.get_approved_threshold_sync()
    active_params = validation_engine.get_active_parameters_sync()
    for sym in settings.SUPPORTED_SYMBOLS:
        agg = market_collector.build_aggregated_market_data(sym)
        if agg.get("price") is None:
            continue
        pressure = analyze_pressure(agg)
        agg["net_score"] = pressure.net_score
        val = validation_engine.preview_validation(agg, approved_threshold=approved, params=active_params)
        payload["symbols"][sym] = {
            "price": round(agg["price"], 4),
            "price_change_pct_24h": (
                round(agg["price_change_pct_24h"], 2)
                if agg.get("price_change_pct_24h") is not None
                else None
            ),
            "volume_24h": round(agg["volume_24h"], 2) if agg.get("volume_24h") is not None else None,
            "avg_funding_rate": agg.get("avg_funding_rate"),
            "buying_score": pressure.buying_score,
            "selling_score": pressure.selling_score,
            "net_score": pressure.net_score,
            "direction": pressure.direction,
            "squeeze_potential": val.conditions_passed >= 3,
            "squeeze_confirmed": val.squeeze_confirmed,
            "squeeze_strength": val.signal_strength,
            "approved_threshold": val.approved_threshold,
            "conditions_met": val.conditions_passed,
            "active_event_id": val.active_event_id,
            "lifecycle_status": val.lifecycle_status.value,
            "long_entry_confirmed": val.long_entry.confirmed,
            "data_status": pressure.data_status.value,
        }
    return payload


@router.websocket("/ws/market")
async def websocket_market(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        initial = build_ws_snapshot_payload()
        await ws_manager.send_personal(
            websocket,
            {
                "type": "market_update",
                "data": initial,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await ws_manager.send_personal(
                    websocket,
                    {"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()},
                )
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
    except Exception as exc:
        logger.debug("WebSocket session ended: %s", exc)
        await ws_manager.disconnect(websocket)


router.include_router(v1_router)
