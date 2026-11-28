"""Full 8-Phase Historical Parameter Optimization Engine, Public Data Reconstructor,
Signal Strength Weight Optimizer & Versioned Configuration Manager.

Strict Design Principles:
1. All 6 mandatory Short-Squeeze condition categories remain NON-NEGOTIABLE:
   - High Negative Funding Rate
   - Bullish Price Movement
   - Volume Spike
   - Order Book Buy Pressure
   - Short Squeeze Dominance
   - Open Interest Change (tests BOTH Positive buildup & Negative unwinding directions)
2. Zero fabricated market data: public exchange reconstruction loads real klines, OI history,
   and funding history + any recorded live DB liquidation / L2 snapshots. Missing historical L2
   order book depth or liquidations stay NULL and are explicitly reported as limitations.
3. Strict chronological Train / Validation / Test split & expanding walk-forward validation
   with ZERO look-ahead leakage.
4. Signal Strength weight & minimum threshold optimization run DOWNSTREAM after Phase 4
   joint 6-condition parameter optimization.
5. Recommendations NEVER overwrite live settings automatically; explicit user approval creates a
   new active OptimizationConfigVersion, and rollback restores prior configuration atomically.
6. Pure-Python statistical computations only (no native DLL dependencies).
"""

from __future__ import annotations

import asyncio
import json
import math
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, select

from app.analytics.backtesting import (
    BACKTEST_VERSION,
    deduplicate_chronological_events,
    is_successful_squeeze_outcome,
    run_walk_forward_and_optimize,
)
from app.analytics.outcome_evaluator import (
    backfill_observation_outcomes,
    compute_directional_return_pct,
    deduplicate_candles_by_open_ts,
    normalize_utc,
)
from app.analytics.squeeze import compute_signal_strength, default_squeeze_parameters
from app.analytics.validation import validation_engine
from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import (
    CandleHistory,
    LiquidationEvent,
    MarketFeatureObservation,
    MarketSnapshot,
    OptimizationConfigVersion,
    OptimizationReportCache,
    ThresholdChangeHistory,
    ThresholdConfigState,
)
from app.schemas.schemas import (
    CompleteObservationDiagnostic,
    ConditionCandidateMetric,
    ConditionParameterAnalysis,
    ConfigRollbackRequest,
    ConfigVersionItem,
    DataStatus,
    FullConfigApproveRequest,
    FullConfigStateResponse,
    FullOptimizationReport,
    HistoricalDataAuditSummary,
    JointComboResult,
    LiveSqueezeParameters,
    OptimizationStageStatus,
    ParameterComparisonRow,
    RegimeStats,
    ThresholdOptimizationReport,
    WeightSchemeResult,
)

logger = get_logger(__name__)

OPTIMIZER_VERSION = "opt-v2.0-chronological"

WEIGHT_SCHEMES: List[Tuple[str, Dict[str, float]]] = [
    (
        "Balanced Baseline",
        {
            "funding_crowding": 0.22,
            "oi_expansion": 0.20,
            "upward_price_momentum": 0.18,
            "volume_participation": 0.14,
            "orderbook_bid_depth": 0.13,
            "short_liquidation_dominance": 0.13,
        },
    ),
    (
        "Derivatives & Positioning Heavy",
        {
            "funding_crowding": 0.26,
            "oi_expansion": 0.24,
            "upward_price_momentum": 0.14,
            "volume_participation": 0.12,
            "orderbook_bid_depth": 0.12,
            "short_liquidation_dominance": 0.12,
        },
    ),
    (
        "Crowding & Liquidation Driven",
        {
            "funding_crowding": 0.25,
            "oi_expansion": 0.18,
            "upward_price_momentum": 0.12,
            "volume_participation": 0.12,
            "orderbook_bid_depth": 0.13,
            "short_liquidation_dominance": 0.20,
        },
    ),
    (
        "Momentum & Volume Confirmation",
        {
            "funding_crowding": 0.18,
            "oi_expansion": 0.18,
            "upward_price_momentum": 0.24,
            "volume_participation": 0.18,
            "orderbook_bid_depth": 0.12,
            "short_liquidation_dominance": 0.10,
        },
    ),
]


def _finite(v: Any) -> bool:
    return v is not None and isinstance(v, (int, float)) and math.isfinite(float(v))


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc)
    return dt.replace(tzinfo=timezone.utc)


def _safe_round(val: Optional[float], digits: int = 4) -> Optional[float]:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), digits)


def _classify_regime(volatility_pct: Optional[float], price_change_24h: Optional[float]) -> tuple[str, str]:
    vol_regime = "MEDIUM"
    if _finite(volatility_pct):
        v = float(volatility_pct)
        if v < 0.8:
            vol_regime = "LOW"
        elif v > 2.2:
            vol_regime = "HIGH"
    direction = "NEUTRAL"
    if _finite(price_change_24h):
        p = float(price_change_24h)
        if p > 1.0:
            direction = "BULLISH"
        elif p < -1.0:
            direction = "BEARISH"
    return vol_regime, direction


# ---------------------------------------------------------------------------
# Pure observation row serializer & market-data feature recorder
# ---------------------------------------------------------------------------

def obs_row_to_dict(row: MarketFeatureObservation) -> Dict[str, Any]:
    ts = _ensure_utc(row.timestamp)
    c_open = _ensure_utc(row.candle_open_timestamp) if row.candle_open_timestamp is not None else None
    eval_at = _ensure_utc(row.outcome_evaluated_at) if row.outcome_evaluated_at is not None else None
    d: Dict[str, Any] = {
        "id": row.id,
        "obs_key": row.obs_key,
        "symbol": row.symbol,
        "exchange": row.exchange,
        "timeframe": row.timeframe,
        "origin": row.origin,
        "timestamp": ts,
        "candle_open_timestamp": c_open,
        "signal_direction": row.signal_direction or "LONG",
        "price": float(row.price),
        "funding_rate": row.funding_rate,
        "price_change_pct_24h": row.price_change_pct_24h,
        "price_change_pct_1h": row.price_change_pct_1h,
        "volume_24h": row.volume_24h,
        "avg_volume_baseline": row.avg_volume_baseline,
        "volume_ratio": row.volume_ratio,
        "orderbook_imbalance": row.orderbook_imbalance,
        "short_liq_dominance": row.short_liq_dominance,
        "short_liq_count": row.short_liq_count,
        "long_liq_count": row.long_liq_count,
        "oi_change_pct": row.oi_change_pct,
        "open_interest_value": row.open_interest_value,
        "volatility_pct": row.volatility_pct,
        "volatility_regime": row.volatility_regime,
        "market_direction": row.market_direction,
        "spread": row.spread,
        "liquidity_bid_total": row.liquidity_bid_total,
        "liquidity_ask_total": row.liquidity_ask_total,
        "signal_strength": row.signal_strength,
        "net_score": row.net_score,
        "outcome_5m_pct": row.outcome_5m_pct,
        "outcome_15m_pct": row.outcome_15m_pct,
        "outcome_30m_pct": row.outcome_30m_pct,
        "outcome_60m_pct": row.outcome_60m_pct,
        "mfe_pct": row.mfe_pct,
        "mae_pct": row.mae_pct,
        "time_to_favorable_min": row.time_to_favorable_min,
        "time_to_adverse_min": row.time_to_adverse_min,
        "outcome_evaluated": bool(row.outcome_evaluated),
        "eval_status": row.eval_status or ("EVALUATED" if row.outcome_evaluated and row.outcome_60m_pct is not None else "PENDING_FORWARD_DATA"),
        "outcome_diagnostic": row.outcome_diagnostic,
        "outcome_source": row.outcome_source,
        "outcome_evaluated_at": eval_at,
    }
    # Require genuine 60-minute outcome verification before entering evaluated optimization set
    has_verified_60m = _finite(row.outcome_60m_pct) and bool(row.outcome_evaluated)
    d["success"] = is_successful_squeeze_outcome(d) if has_verified_60m else None
    return d


def build_live_observation_row(market_data: Dict[str, Any], *, now: Optional[datetime] = None) -> Optional[MarketFeatureObservation]:
    """Build a MarketFeatureObservation ORM row from a live collector cycle without fabricating missing feeds."""
    price = market_data.get("price")
    if not _finite(price) or float(price) <= 0:
        return None
    ts = _ensure_utc(now or market_data.get("timestamp") or datetime.now(timezone.utc))
    bucket = ts.replace(second=0, microsecond=0)
    symbol = str(market_data.get("symbol", "UNKNOWN")).upper()
    exchange = str(market_data.get("exchange", "aggregated")).lower()
    obs_key = f"{symbol}:{exchange}:{bucket.isoformat()}:LIVE_COLLECTOR"

    vol_24h = market_data.get("volume_24h")
    avg_vol = market_data.get("avg_volume")
    vol_ratio: Optional[float] = None
    if _finite(vol_24h) and _finite(avg_vol) and float(avg_vol) > 0:
        vol_ratio = round(float(vol_24h) / float(avg_vol), 4)

    short_cnt = market_data.get("short_liquidation_count")
    long_cnt = market_data.get("long_liquidation_count")
    has_rep = bool(market_data.get("has_reported_liquidations", False))
    short_dom: Optional[float] = None
    if has_rep and short_cnt is not None and long_cnt is not None and (int(short_cnt) + int(long_cnt)) >= settings.SQUEEZE_SHORT_LIQ_MIN_EVENTS:
        total = int(short_cnt) + int(long_cnt)
        short_dom = round(int(short_cnt) / total, 4)

    oi_chg = market_data.get("oi_change_pct")
    if not _finite(oi_chg):
        pts = market_data.get("oi_history") or []
        valid_pts = [p for p in pts if _finite(p.get("open_interest_value") or p.get("open_interest"))]
        if len(valid_pts) >= 2:
            if all(p.get("timestamp") is not None for p in valid_pts):
                valid_pts = sorted(valid_pts, key=lambda p: p["timestamp"])
            use_usd = all(_finite(p.get("open_interest_value")) for p in valid_pts)
            vals = [float(p["open_interest_value"] if use_usd else p["open_interest"]) for p in valid_pts]
            if vals[0] > 0:
                oi_chg = round(((vals[-1] - vals[0]) / vals[0]) * 100.0, 4)

    klines_15m = market_data.get("klines_15m") or []
    p1h: Optional[float] = None
    volatility_pct: Optional[float] = None
    if len(klines_15m) >= 5:
        c0 = klines_15m[-5].get("close")
        c1 = klines_15m[-1].get("close")
        if _finite(c0) and _finite(c1) and float(c0) > 0:
            p1h = round(((float(c1) - float(c0)) / float(c0)) * 100.0, 4)
        ranges = [
            ((float(c["high"]) - float(c["low"])) / float(c["close"])) * 100.0
            for c in klines_15m[-8:]
            if _finite(c.get("high")) and _finite(c.get("low")) and _finite(c.get("close")) and float(c["close"]) > 0
        ]
        if ranges:
            volatility_pct = round(sum(ranges) / len(ranges), 4)

    p24h = market_data.get("price_change_pct_24h")
    vol_regime, direction = _classify_regime(volatility_pct, p24h)
    raw_ds = market_data.get("data_status", DataStatus.LIVE)
    ds_str = raw_ds.value if isinstance(raw_ds, DataStatus) else str(raw_ds)
    bid_tot = market_data.get("liquidity_bid_total") if _finite(market_data.get("liquidity_bid_total")) else market_data.get("bid_total")
    ask_tot = market_data.get("liquidity_ask_total") if _finite(market_data.get("liquidity_ask_total")) else market_data.get("ask_total")
    active_params = validation_engine.get_active_parameters_sync()
    p_for_strength = p1h if (active_params.price_timeframe == "1h" and _finite(p1h)) else p24h
    strength_val, _ = compute_signal_strength(
        avg_funding=market_data.get("avg_funding_rate"),
        oi_change_pct=float(oi_chg) if _finite(oi_chg) else None,
        price_change_pct=float(p_for_strength) if _finite(p_for_strength) else None,
        volume_ratio=vol_ratio,
        orderbook_imbalance=market_data.get("orderbook_imbalance"),
        short_liq_share=short_dom,
        total_liq_count=(int(short_cnt or 0) + int(long_cnt or 0)) if has_rep else 0,
        has_reported_liqs=has_rep,
        freshness_seconds=market_data.get("data_freshness_seconds"),
        data_status=raw_ds if isinstance(raw_ds, DataStatus) else DataStatus.LIVE,
        params=active_params,
    )

    return MarketFeatureObservation(
        obs_key=obs_key[:80],
        symbol=symbol,
        exchange=exchange,
        timeframe=str(active_params.price_timeframe or settings.SQUEEZE_PRICE_TIMEFRAME),
        origin="LIVE_COLLECTOR",
        timestamp=ts,
        price=float(price),
        funding_rate=float(market_data["avg_funding_rate"]) if _finite(market_data.get("avg_funding_rate")) else None,
        price_change_pct_24h=float(p24h) if _finite(p24h) else None,
        price_change_pct_1h=p1h,
        volume_24h=float(vol_24h) if _finite(vol_24h) else None,
        avg_volume_baseline=float(avg_vol) if _finite(avg_vol) else None,
        volume_ratio=vol_ratio,
        orderbook_imbalance=float(market_data["orderbook_imbalance"]) if _finite(market_data.get("orderbook_imbalance")) else None,
        short_liq_dominance=short_dom,
        short_liq_count=int(short_cnt) if (has_rep and short_cnt is not None) else None,
        long_liq_count=int(long_cnt) if (has_rep and long_cnt is not None) else None,
        oi_change_pct=float(oi_chg) if _finite(oi_chg) else None,
        open_interest_value=float(market_data["total_open_interest_usd"]) if _finite(market_data.get("total_open_interest_usd")) else None,
        volatility_pct=volatility_pct,
        volatility_regime=vol_regime,
        market_direction=direction,
        spread=float(market_data["spread"]) if _finite(market_data.get("spread")) else None,
        liquidity_bid_total=float(bid_tot) if _finite(bid_tot) else None,
        liquidity_ask_total=float(ask_tot) if _finite(ask_tot) else None,
        signal_strength=strength_val,
        net_score=float(market_data["net_score"]) if _finite(market_data.get("net_score")) else None,
        original_parameters_json=active_params.model_dump_json(),
        data_source=str(market_data.get("data_source", exchange))[:120],
        data_freshness_seconds=float(market_data["data_freshness_seconds"]) if _finite(market_data.get("data_freshness_seconds")) else None,
        data_quality=ds_str,
        outcome_evaluated=False,
    )


# ---------------------------------------------------------------------------
# Phase 1 & 2: Historical Public Reconstruction & Audit
# ---------------------------------------------------------------------------

def _has_all_6_feeds(o: Dict[str, Any]) -> bool:
    return (
        _finite(o.get("funding_rate"))
        and (_finite(o.get("price_change_pct_24h")) or _finite(o.get("price_change_pct_1h")))
        and _finite(o.get("volume_ratio"))
        and _finite(o.get("oi_change_pct"))
        and _finite(o.get("orderbook_imbalance"))
        and _finite(o.get("short_liq_dominance"))
    )


def build_historical_audit(observations: List[Dict[str, Any]]) -> HistoricalDataAuditSummary:
    """Compute exact per-feed coverage %, 60m outcome backfill audit, and explicit limitations."""
    total = len(observations)
    if total == 0:
        return HistoricalDataAuditSummary(
            missing_data_limitations=[
                "No market feature observations collected or reconstructed yet.",
                "Exchange public APIs do NOT provide historical L2 order book depth or historical forced liquidation streams; live collector snapshots accumulate complete 6/6 samples over time.",
            ]
        )

    evaluated_list = [
        o for o in observations
        if o.get("outcome_evaluated") and _finite(o.get("outcome_60m_pct")) and o.get("success") is not None
    ]
    evaluated = len(evaluated_list)
    obs_60m_cov = sum(1 for o in observations if _finite(o.get("outcome_60m_pct")))
    live_cnt = sum(1 for o in observations if o.get("origin") == "LIVE_COLLECTOR")
    rec_cnt = sum(1 for o in observations if o.get("origin") == "HIST_RECONSTRUCTED")

    f_cnt = sum(1 for o in observations if _finite(o.get("funding_rate")))
    p_cnt = sum(1 for o in observations if _finite(o.get("price_change_pct_24h")) or _finite(o.get("price_change_pct_1h")))
    v_cnt = sum(1 for o in observations if _finite(o.get("volume_ratio")))
    oi_cnt = sum(1 for o in observations if _finite(o.get("oi_change_pct")))
    ob_cnt = sum(1 for o in observations if _finite(o.get("orderbook_imbalance")))
    liq_cnt = sum(1 for o in observations if _finite(o.get("short_liq_dominance")))

    complete_6_rows = [o for o in observations if _has_all_6_feeds(o)]
    complete_6 = len(complete_6_rows)
    complete_6_eval = sum(
        1 for o in complete_6_rows
        if o.get("outcome_evaluated") and _finite(o.get("outcome_60m_pct"))
    )
    complete_6_pending = sum(
        1 for o in complete_6_rows
        if not (o.get("outcome_evaluated") and _finite(o.get("outcome_60m_pct")))
        and o.get("eval_status") in (None, "PENDING", "PENDING_FORWARD_DATA")
    )
    excl_invalid_ts = sum(
        1 for o in observations
        if o.get("eval_status") in ("INVALID_TIMESTAMP", "INVALID_ENTRY_PRICE")
    )
    excl_insuff_cov = sum(
        1 for o in observations
        if o.get("eval_status") == "INSUFFICIENT_CANDLE_COVERAGE"
    )
    backfill_pct = round((obs_60m_cov / total) * 100.0, 2)
    eval_times = [
        o["outcome_evaluated_at"] for o in observations
        if o.get("outcome_evaluated_at") is not None
    ]
    last_eval_at = max(eval_times) if eval_times else None

    timestamps = [o["timestamp"] for o in observations if o.get("timestamp") is not None]
    f_pct = round((f_cnt / total) * 100.0, 2)
    p_pct = round((p_cnt / total) * 100.0, 2)
    v_pct = round((v_cnt / total) * 100.0, 2)
    oi_pct = round((oi_cnt / total) * 100.0, 2)
    ob_pct = round((ob_cnt / total) * 100.0, 2)
    liq_pct = round((liq_cnt / total) * 100.0, 2)

    limitations: List[str] = []
    if ob_pct < 50.0:
        limitations.append(
            f"Order Book Buy Pressure historical coverage is {ob_pct:.1f}% ({ob_cnt}/{total}): "
            "exchanges do not expose historical L2 order book snapshots via public REST; left UNAVAILABLE (never fabricated) outside live collector windows."
        )
    if liq_pct < 50.0:
        limitations.append(
            f"Short Squeeze Dominance historical coverage is {liq_pct:.1f}% ({liq_cnt}/{total}): "
            "Binance/Bybit public REST lacks full multi-day liquidation logs; historical liquidation labels exist only where live WebSocket liquidation collection was active."
        )
    if complete_6_eval < settings.OPTIMIZER_MIN_EVENTS_REQUIRED:
        limitations.append(
            f"Evaluated complete 6/6 setups ({complete_6_eval}/{settings.OPTIMIZER_MIN_EVENTS_REQUIRED} required; "
            f"total 6/6 recorded={complete_6}, pending forward={complete_6_pending}) remain below minimum statistical threshold."
        )

    return HistoricalDataAuditSummary(
        total_observations=total,
        evaluated_outcomes_count=evaluated,
        observations_with_60m_coverage_count=obs_60m_cov,
        live_collector_observations=live_cnt,
        reconstructed_bar_observations=rec_cnt,
        complete_all_6_conditions_count=complete_6,
        complete_6_evaluated_count=complete_6_eval,
        complete_6_pending_forward_count=complete_6_pending,
        excluded_invalid_timestamp_count=excl_invalid_ts,
        excluded_insufficient_coverage_count=excl_insuff_cov,
        backfill_progress_pct=backfill_pct,
        last_successful_evaluation_at=last_eval_at,
        date_start=min(timestamps) if timestamps else None,
        date_end=max(timestamps) if timestamps else None,
        funding_coverage_pct=f_pct,
        price_coverage_pct=p_pct,
        volume_coverage_pct=v_pct,
        oi_coverage_pct=oi_pct,
        orderbook_coverage_pct=ob_pct,
        liquidation_coverage_pct=liq_pct,
        missing_data_limitations=limitations,
    )


def build_complete_observation_diagnostics(
    observations: List[Dict[str, Any]],
    params: LiveSqueezeParameters,
    now_utc: Optional[datetime] = None,
) -> List[CompleteObservationDiagnostic]:
    """Build transparent per-record diagnostics for every observation where all 6 feeds are present."""
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    diags: List[CompleteObservationDiagnostic] = []
    for o in sorted((x for x in observations if _has_all_6_feeds(x)), key=lambda x: x["timestamp"]):
        ts = _ensure_utc(o["timestamp"])
        c_open = _ensure_utc(o["candle_open_timestamp"]) if o.get("candle_open_timestamp") else None
        # Effective eval timestamp: if legacy 15m HIST_RECONSTRUCTED without explicit candle_open_timestamp, note offset
        t_eff = ts
        if o.get("origin") == "HIST_RECONSTRUCTED" and c_open is None and o.get("outcome_diagnostic") and "shifted_to_close" in str(o.get("outcome_diagnostic")):
            t_eff = ts + timedelta(minutes=15)

        met_cnt = sum(
            1
            for flag in (
                _eval_cond_funding(o, params.funding_threshold),
                _eval_cond_price(o, params.price_change_threshold_pct, params.price_timeframe),
                _eval_cond_volume(o, params.volume_spike_threshold),
                _eval_cond_orderbook(o, params.orderbook_bid_threshold),
                _eval_cond_short_liq(o, params.short_liq_dominance_threshold),
                _eval_cond_oi(o, params.oi_change_threshold_pct, params.oi_direction),
            )
            if flag is True
        )
        out60 = o.get("outcome_60m_pct")
        reason = str(o.get("outcome_diagnostic") or "")
        if not reason:
            if out60 is None:
                elapsed = (ref_now - t_eff).total_seconds() / 60.0
                if elapsed < 60.0:
                    reason = f"Pending 60m window ({elapsed:.1f}m / 60.0m elapsed)."
                else:
                    reason = "60m outcome NULL: awaiting backfill or missing candle/snapshot coverage."
            else:
                reason = "Evaluated cleanly."

        diags.append(
            CompleteObservationDiagnostic(
                id=int(o.get("id") or 0),
                obs_key=str(o.get("obs_key") or ""),
                symbol=str(o.get("symbol") or ""),
                exchange=str(o.get("exchange") or "aggregated"),
                origin=str(o.get("origin") or "LIVE_COLLECTOR"),
                timestamp=ts,
                effective_eval_timestamp=t_eff,
                candle_open_timestamp=c_open,
                price=float(o["price"]),
                signal_strength=o.get("signal_strength"),
                conditions_met_baseline=met_cnt,
                eval_status=str(o.get("eval_status") or ("EVALUATED" if o.get("outcome_evaluated") and out60 is not None else "PENDING_FORWARD_DATA")),
                outcome_evaluated=bool(o.get("outcome_evaluated") and _finite(out60)),
                outcome_5m_pct=o.get("outcome_5m_pct"),
                outcome_15m_pct=o.get("outcome_15m_pct"),
                outcome_30m_pct=o.get("outcome_30m_pct"),
                outcome_60m_pct=out60,
                mfe_pct=o.get("mfe_pct"),
                mae_pct=o.get("mae_pct"),
                outcome_source=o.get("outcome_source"),
                outcome_evaluated_at=o.get("outcome_evaluated_at"),
                diagnostic_reason=reason,
            )
        )
    return diags


def _latest_at_or_before(
    sorted_points: List[Tuple[datetime, Any]], target_ts: datetime, max_age_seconds: Optional[int] = None
) -> Optional[Tuple[datetime, Any]]:
    """Chronological binary-ish lookup strictly returning point with ts <= target_ts."""
    chosen: Optional[Tuple[datetime, Any]] = None
    for ts, val in sorted_points:
        if ts <= target_ts:
            chosen = (ts, val)
        else:
            break
    if chosen is not None and max_age_seconds is not None:
        if (target_ts - chosen[0]).total_seconds() > max_age_seconds:
            return None
    return chosen


def reconstruct_symbol_bars_pure(
    *,
    symbol: str,
    exchange: str,
    klines_15m: List[Dict[str, Any]],
    oi_points: List[Dict[str, Any]],
    funding_points: List[Dict[str, Any]],
    liq_events: Optional[List[Dict[str, Any]]] = None,
    ob_snapshots: Optional[List[Dict[str, Any]]] = None,
    now_utc: Optional[datetime] = None,
) -> List[MarketFeatureObservation]:
    """Reconstruct strictly causal historical 15m observations (ZERO look-ahead leakage).

    - Excludes incomplete trailing candles (`bar_close > now_utc`).
    - Aligns observation `timestamp = bar_close` (`bar_open + 15m`) and records `candle_open_timestamp`.
    - Forward outcomes compare closed candles strictly AFTER `bar_close` (+15m, +30m, +60m,
      never fabricating `outcome_5m_pct` from 15m bars).
    - Missing orderbook/liquidation fields stay None unless genuine recorded DB rows exist
      strictly at or before bar_close.
    """
    ref_now = normalize_utc(now_utc) or datetime.now(timezone.utc)
    bars = deduplicate_candles_by_open_ts(klines_15m or [], interval_minutes=15, now_utc=ref_now)
    if len(bars) < 32:
        return []

    oi_sorted: List[Tuple[datetime, float]] = []
    for p in oi_points or []:
        val = p.get("open_interest_value") or p.get("open_interest")
        if _finite(val) and float(val) > 0 and p.get("timestamp") is not None:
            oi_sorted.append((_ensure_utc(p["timestamp"]), float(val)))
    oi_sorted.sort(key=lambda x: x[0])

    fund_sorted: List[Tuple[datetime, float]] = []
    for p in funding_points or []:
        if _finite(p.get("funding_rate")) and p.get("timestamp") is not None:
            fund_sorted.append((_ensure_utc(p["timestamp"]), float(p["funding_rate"])))
    fund_sorted.sort(key=lambda x: x[0])

    ob_sorted: List[Tuple[datetime, float]] = []
    for s in ob_snapshots or []:
        if _finite(s.get("orderbook_imbalance")) and s.get("timestamp") is not None:
            ob_sorted.append((_ensure_utc(s["timestamp"]), float(s["orderbook_imbalance"])))
    ob_sorted.sort(key=lambda x: x[0])

    liq_sorted: List[Tuple[datetime, str]] = []
    for lq in liq_events or []:
        if lq.get("timestamp") is not None and lq.get("side"):
            liq_sorted.append((_ensure_utc(lq["timestamp"]), str(lq["side"]).upper()))
    liq_sorted.sort(key=lambda x: x[0])

    # Precompute 15m bar quote volumes for causal baseline comparisons
    bar_qvols = [float(b["close"]) * float(b.get("volume") or 0.0) for b in bars]
    lookback_24h = 96
    results: List[MarketFeatureObservation] = []

    start_idx = 20  # Need causal lookback bars before computing baseline
    for i in range(start_idx, len(bars)):
        bar = bars[i]
        bar_open = bar["open_ts"]
        bar_ts = bar["close_ts"]  # True chronological completion time of the closed 15m bar
        px = float(bar["close"])

        # Causal price changes
        idx_24h = max(0, i - lookback_24h)
        c_24h = float(bars[idx_24h]["close"])
        p24h = round(((px - c_24h) / c_24h) * 100.0, 4) if (i >= 48 and c_24h > 0) else None
        p1h: Optional[float] = None
        if i >= 4:
            c_1h = float(bars[i - 4]["close"])
            if c_1h > 0:
                p1h = round(((px - c_1h) / c_1h) * 100.0, 4)

        # Causal trailing volume ratio: recent window vs multi-day strictly prior baseline window
        win = min(lookback_24h, i // 2)
        vol_24h = sum(bar_qvols[i - win + 1 : i + 1])
        prior_end = i - win + 1
        prior_start = max(0, prior_end - max(win, 288))
        prior_slice = bar_qvols[prior_start:prior_end]
        vol_ratio: Optional[float] = None
        avg_vol_base: Optional[float] = None
        if len(prior_slice) >= 8:
            mean_prior_bar = sum(prior_slice) / len(prior_slice)
            avg_vol_base = mean_prior_bar * win
            if avg_vol_base > 0:
                vol_ratio = round(vol_24h / avg_vol_base, 4)

        # Causal funding rate <= bar_ts (bar close)
        f_match = _latest_at_or_before(fund_sorted, bar_ts, max_age_seconds=9 * 3600)
        funding_val = f_match[1] if f_match else None

        # Causal 60m OI change <= bar_ts (bar close)
        oi_now = _latest_at_or_before(oi_sorted, bar_ts, max_age_seconds=1800)
        oi_prev = _latest_at_or_before(oi_sorted, bar_ts - timedelta(minutes=60), max_age_seconds=1800)
        oi_chg: Optional[float] = None
        oi_val: Optional[float] = None
        if oi_now is not None:
            oi_val = oi_now[1]
            if oi_prev is not None and oi_prev[1] > 0:
                oi_chg = round(((oi_now[1] - oi_prev[1]) / oi_prev[1]) * 100.0, 4)

        # Genuine DB L2 orderbook only if captured strictly within [bar_ts - 15m, bar_ts]
        ob_match = _latest_at_or_before(ob_sorted, bar_ts, max_age_seconds=900)
        ob_imb = ob_match[1] if ob_match else None

        # Genuine DB liquidation events strictly within [bar_ts - 60m, bar_ts]
        liq_win_start = bar_ts - timedelta(minutes=60)
        s_cnt = 0
        l_cnt = 0
        for lts, side in liq_sorted:
            if liq_win_start <= lts <= bar_ts:
                if side == "SHORT":
                    s_cnt += 1
                elif side == "LONG":
                    l_cnt += 1
            elif lts > bar_ts:
                break
        tot_liq = s_cnt + l_cnt
        short_dom = round(s_cnt / tot_liq, 4) if tot_liq >= settings.SQUEEZE_SHORT_LIQ_MIN_EVENTS else None

        # Volatility from trailing 8 closed bars (causal)
        ranges = [
            ((float(b["high"]) - float(b["low"])) / float(b["close"])) * 100.0
            for b in bars[max(0, i - 7) : i + 1]
            if _finite(b.get("high")) and _finite(b.get("low")) and float(b["close"]) > 0
        ]
        vol_pct = round(sum(ranges) / len(ranges), 4) if ranges else None
        vol_regime, direction = _classify_regime(vol_pct, p24h if p24h is not None else p1h)

        # Chronological forward outcome evaluation ONLY when 4 contiguous closed 15m future bars exist
        out_15: Optional[float] = None
        out_30: Optional[float] = None
        out_60: Optional[float] = None
        mfe_pct: Optional[float] = None
        mae_pct: Optional[float] = None
        t_fav: Optional[float] = None
        t_adv: Optional[float] = None
        evaluated = False
        eval_status = "PENDING_FORWARD_DATA"
        out_diag = f"Awaiting 4 closed 15m bars (60m) after {bar_ts.strftime('%Y-%m-%dT%H:%M:%SZ')}."
        out_source: Optional[str] = None
        out_eval_at: Optional[datetime] = None

        if i + 4 < len(bars):
            fwd_4 = bars[i + 1 : i + 5]
            contiguous = all(
                abs(((b["open_ts"] - prev["open_ts"]).total_seconds() / 60.0) - 15.0) <= 0.5
                for prev, b in zip([bar] + fwd_4[:-1], fwd_4)
            )
            if contiguous:
                evaluated = True
                eval_status = "EVALUATED"
                out_source = "CANDLE_15M"
                out_eval_at = ref_now
                out_diag = (
                    f"Evaluated via 4 contiguous closed 15m candles [{fwd_4[0]['open_ts'].strftime('%H:%MZ')}..{fwd_4[-1]['close_ts'].strftime('%H:%MZ')}]; "
                    "outcome_5m_pct kept NULL per 15m granularity."
                )
                c15 = float(fwd_4[0]["close"])
                c30 = float(fwd_4[1]["close"])
                c60 = float(fwd_4[3]["close"])
                out_15 = round(compute_directional_return_pct(px, c15, "LONG"), 4)
                out_30 = round(compute_directional_return_pct(px, c30, "LONG"), 4)
                out_60 = round(compute_directional_return_pct(px, c60, "LONG"), 4)

                best_hi = None
                worst_lo = None
                for step_idx, fb in enumerate(fwd_4, start=1):
                    hi_ret = compute_directional_return_pct(px, float(fb.get("high") or fb["close"]), "LONG")
                    lo_ret = compute_directional_return_pct(px, float(fb.get("low") or fb["close"]), "LONG")
                    if best_hi is None or hi_ret > best_hi:
                        best_hi = hi_ret
                        t_fav = float(step_idx * 15)
                    if worst_lo is None or lo_ret < worst_lo:
                        worst_lo = lo_ret
                        t_adv = float(step_idx * 15)
                mfe_pct = round(best_hi, 4) if best_hi is not None else None
                mae_pct = round(worst_lo, 4) if worst_lo is not None else None
            else:
                eval_status = "INSUFFICIENT_CANDLE_COVERAGE"
                out_diag = "Gap detected in 4 subsequent 15m candles; excluded until complete coverage."

        baseline_cfg = default_squeeze_parameters()
        bar_strength, _ = compute_signal_strength(
            avg_funding=funding_val,
            oi_change_pct=oi_chg,
            price_change_pct=p24h if p24h is not None else p1h,
            volume_ratio=vol_ratio,
            orderbook_imbalance=ob_imb,
            short_liq_share=short_dom,
            total_liq_count=tot_liq,
            has_reported_liqs=tot_liq > 0,
            freshness_seconds=0.0,
            data_status=DataStatus.LIVE,
            params=baseline_cfg,
        )

        obs_key = f"{symbol.upper()}:{exchange}:{bar_ts.isoformat()}:HIST_RECONSTRUCTED"
        results.append(
            MarketFeatureObservation(
                obs_key=obs_key[:80],
                symbol=symbol.upper(),
                exchange=exchange,
                timeframe="15m",
                origin="HIST_RECONSTRUCTED",
                timestamp=bar_ts,
                candle_open_timestamp=bar_open,
                signal_direction="LONG",
                price=px,
                funding_rate=funding_val,
                price_change_pct_24h=p24h,
                price_change_pct_1h=p1h,
                volume_24h=round(vol_24h, 2),
                avg_volume_baseline=round(avg_vol_base, 2) if avg_vol_base is not None else None,
                volume_ratio=vol_ratio,
                orderbook_imbalance=ob_imb,
                short_liq_dominance=short_dom,
                short_liq_count=s_cnt if tot_liq > 0 else None,
                long_liq_count=l_cnt if tot_liq > 0 else None,
                oi_change_pct=oi_chg,
                open_interest_value=oi_val,
                volatility_pct=vol_pct,
                volatility_regime=vol_regime,
                market_direction=direction,
                signal_strength=bar_strength,
                original_parameters_json=baseline_cfg.model_dump_json(),
                data_source=f"{exchange}_public_rest_hist",
                data_freshness_seconds=0.0,
                data_quality="HIST_RECONSTRUCTED",
                outcome_5m_pct=None,  # 15m bar granularity NEVER fabricates 5m ticks
                outcome_15m_pct=out_15,
                outcome_30m_pct=out_30,
                outcome_60m_pct=out_60,
                mfe_pct=mfe_pct,
                mae_pct=mae_pct,
                time_to_favorable_min=t_fav,
                time_to_adverse_min=t_adv,
                outcome_evaluated=evaluated,
                eval_status=eval_status,
                outcome_diagnostic=out_diag,
                outcome_source=out_source,
                outcome_evaluated_at=out_eval_at,
            )
        )
    return results


# ---------------------------------------------------------------------------
# Phase 3, 4, 5 Pure Statistical Sweep Engine
# ---------------------------------------------------------------------------

def _eval_cond_funding(obs: Dict[str, Any], thresh: float) -> Optional[bool]:
    v = obs.get("funding_rate")
    return (float(v) < thresh) if _finite(v) else None


def _eval_cond_price(obs: Dict[str, Any], thresh: float, timeframe: str = "24h") -> Optional[bool]:
    v = obs.get("price_change_pct_1h") if timeframe == "1h" else obs.get("price_change_pct_24h")
    if not _finite(v) and timeframe == "24h":
        v = obs.get("price_change_pct_1h")
    return (float(v) > thresh) if _finite(v) else None


def _eval_cond_volume(obs: Dict[str, Any], thresh: float) -> Optional[bool]:
    v = obs.get("volume_ratio")
    return (float(v) > thresh) if _finite(v) else None


def _eval_cond_orderbook(obs: Dict[str, Any], thresh: float) -> Optional[bool]:
    v = obs.get("orderbook_imbalance")
    return (float(v) > thresh) if _finite(v) else None


def _eval_cond_short_liq(obs: Dict[str, Any], thresh: float) -> Optional[bool]:
    v = obs.get("short_liq_dominance")
    return (float(v) > thresh) if _finite(v) else None


def _eval_cond_oi(obs: Dict[str, Any], thresh: float, direction: str = "POSITIVE") -> Optional[bool]:
    v = obs.get("oi_change_pct")
    if not _finite(v):
        return None
    if direction.upper() == "NEGATIVE":
        return float(v) < -abs(thresh)
    return float(v) > thresh


def _compute_candidate_metrics(
    observations: List[Dict[str, Any]],
    predicate,
    label: str,
    value: float,
    direction: Optional[str] = None,
) -> ConditionCandidateMetric:
    """Evaluate a single condition candidate on observations where that feed & outcome are known."""
    relevant: List[Dict[str, Any]] = []
    triggered: List[Dict[str, Any]] = []
    for obs in observations:
        if obs.get("success") is None:
            continue
        res = predicate(obs)
        if res is None:
            continue
        relevant.append(obs)
        if res:
            triggered.append(obs)

    total_rel = len(relevant)
    total_pos = sum(1 for o in relevant if o["success"] is True)
    trig_dedup = deduplicate_chronological_events(triggered, min_gap_seconds=300) if triggered else []
    eval_cnt = len(trig_dedup)
    succ = sum(1 for o in trig_dedup if o["success"] is True)
    fail = eval_cnt - succ
    missed = max(0, total_pos - succ)

    prec = (succ / eval_cnt) if eval_cnt > 0 else None
    fpr = (fail / eval_cnt) if eval_cnt > 0 else None
    freq_pct = (eval_cnt / total_rel) * 100.0 if total_rel > 0 else 0.0

    mfes = [float(o["mfe_pct"]) for o in trig_dedup if _finite(o.get("mfe_pct"))]
    maes = [float(o["mae_pct"]) for o in trig_dedup if _finite(o.get("mae_pct"))]
    avg_mfe = (sum(mfes) / len(mfes)) if mfes else None
    avg_mae = (sum(maes) / len(maes)) if maes else None

    robustness: Optional[float] = None
    if prec is not None and fpr is not None and eval_cnt >= 3:
        cov_factor = min(1.0, eval_cnt / max(6.0, total_rel * 0.12))
        risk_adj = max(0.0, min(1.0, ((avg_mfe or 0.0) - abs(avg_mae or 0.0) + 1.5) / 4.0))
        robustness = round(
            100.0 * (0.45 * prec + 0.25 * (1.0 - fpr) + 0.20 * cov_factor + 0.10 * risk_adj),
            2,
        )

    return ConditionCandidateMetric(
        candidate_label=label,
        candidate_value=float(value),
        direction=direction,
        triggered_count=len(triggered),
        evaluated_count=eval_cnt,
        successful_outcomes=succ,
        precision=_safe_round(prec, 4),
        false_positive_rate=_safe_round(fpr, 4),
        missed_opportunities=missed,
        signal_frequency_pct=round(freq_pct, 2),
        avg_mfe_pct=_safe_round(avg_mfe, 3),
        avg_mae_pct=_safe_round(avg_mae, 3),
        robustness_score=robustness,
    )


def _feed_tv_slice(pool: List[Dict[str, Any]], enabled: bool) -> List[Dict[str, Any]]:
    """Take strictly chronological first 75% (Train+Val) per feed to prevent Test leakage
    without starving newly-started live feeds behind older reconstructed bars."""
    if not enabled or len(pool) < 8:
        return pool
    ordered = sorted(pool, key=lambda o: o["timestamp"])
    return ordered[: max(1, int(len(ordered) * 0.75))]


def optimize_individual_conditions(
    train_obs: List[Dict[str, Any]],
    current_params: LiveSqueezeParameters,
    min_samples: int = 8,
    split_per_feed: bool = True,
) -> List[ConditionParameterAnalysis]:
    """Phase 3: Sweep each of the 6 Short-Squeeze condition thresholds independently on train/val."""
    analyses: List[ConditionParameterAnalysis] = []

    # 1. Funding Rate
    funding_obs = _feed_tv_slice(
        [o for o in train_obs if _finite(o.get("funding_rate")) and o.get("success") is not None],
        split_per_feed,
    )
    funding_grid = sorted(
        {current_params.funding_threshold, 0.0, -0.00005, -0.0001, -0.0002, -0.0003, -0.0005, -0.0008, -0.0010},
        reverse=True,
    )
    f_metrics = [
        _compute_candidate_metrics(
            funding_obs, lambda o, t=t: _eval_cond_funding(o, t), f"< {t*100:+.4f}%", t
        )
        for t in funding_grid
    ]
    analyses.append(
        _summarize_condition_analysis(
            condition_name="high_negative_funding",
            display_name="1. High Negative Funding Rate",
            current_value=f"< {current_params.funding_threshold * 100:+.4f}%",
            obs_count=len(funding_obs),
            min_samples=min_samples,
            candidates=f_metrics,
            higher_is_stricter=False,  # More negative threshold is stricter
            current_val=current_params.funding_threshold,
            no_data_note="Insufficient historical funding rate observations.",
        )
    )

    # 2. Bullish Price Movement (comparing both 1h and 24h windows)
    price_obs = _feed_tv_slice(
        [
            o for o in train_obs
            if (_finite(o.get("price_change_pct_24h")) or _finite(o.get("price_change_pct_1h")))
            and o.get("success") is not None
        ],
        split_per_feed,
    )
    p_metrics: List[ConditionCandidateMetric] = []
    for tf, grid in [("24h", sorted({current_params.price_change_threshold_pct, 0.5, 1.0, 1.5, 1.9, 2.5, 3.5})), ("1h", [0.3, 0.6, 1.0, 1.5])]:
        for t in grid:
            p_metrics.append(
                _compute_candidate_metrics(
                    price_obs,
                    lambda o, thr=t, win=tf: _eval_cond_price(o, thr, win),
                    f"> +{t:.2f}% ({tf})",
                    t,
                    direction=tf,
                )
            )
    analyses.append(
        _summarize_condition_analysis(
            condition_name="price_moving_up",
            display_name="2. Bullish Price Movement",
            current_value=f"> +{current_params.price_change_threshold_pct:.2f}% ({current_params.price_timeframe})",
            obs_count=len(price_obs),
            min_samples=min_samples,
            candidates=p_metrics,
            higher_is_stricter=True,
            current_val=current_params.price_change_threshold_pct,
            current_dir=current_params.price_timeframe,
            no_data_note="Insufficient historical price movement observations.",
        )
    )

    # 3. Volume Spike
    vol_obs = _feed_tv_slice(
        [o for o in train_obs if _finite(o.get("volume_ratio")) and o.get("success") is not None],
        split_per_feed,
    )
    vol_grid = sorted({current_params.volume_spike_threshold, 1.0, 1.15, 1.2, 1.3, 1.4, 1.48, 1.5, 1.8, 2.0, 2.5})
    v_metrics = [
        _compute_candidate_metrics(
            vol_obs, lambda o, t=t: _eval_cond_volume(o, t), f"> {t:.2f}x", t
        )
        for t in vol_grid
    ]
    analyses.append(
        _summarize_condition_analysis(
            condition_name="volume_spike",
            display_name="3. Volume Spike",
            current_value=f"> {current_params.volume_spike_threshold:.2f}x baseline",
            obs_count=len(vol_obs),
            min_samples=min_samples,
            candidates=v_metrics,
            higher_is_stricter=True,
            current_val=current_params.volume_spike_threshold,
            no_data_note="Insufficient historical volume ratio observations.",
        )
    )

    # 4. Order Book Buy Pressure
    ob_obs = _feed_tv_slice(
        [o for o in train_obs if _finite(o.get("orderbook_imbalance")) and o.get("success") is not None],
        split_per_feed,
    )
    ob_grid = sorted({current_params.orderbook_bid_threshold, 0.398, 0.50, 0.55, 0.58, 0.62, 0.68})
    ob_metrics = [
        _compute_candidate_metrics(
            ob_obs, lambda o, t=t: _eval_cond_orderbook(o, t), f"> {t*100:.1f}%", t
        )
        for t in ob_grid
    ]
    analyses.append(
        _summarize_condition_analysis(
            condition_name="orderbook_buy_pressure",
            display_name="4. Order Book Buy Pressure",
            current_value=f"> {current_params.orderbook_bid_threshold * 100:.1f}% bids",
            obs_count=len(ob_obs),
            min_samples=min_samples,
            candidates=ob_metrics,
            higher_is_stricter=True,
            current_val=current_params.orderbook_bid_threshold,
            no_data_note=(
                f"Only {len(ob_obs)} genuine historical L2 orderbook snapshots available "
                f"(need >= {min_samples}); exchanges do not expose historical L2 snapshots via REST."
            ),
        )
    )

    # 5. Short Squeeze Dominance
    liq_obs = _feed_tv_slice(
        [o for o in train_obs if _finite(o.get("short_liq_dominance")) and o.get("success") is not None],
        split_per_feed,
    )
    liq_grid = sorted({current_params.short_liq_dominance_threshold, 0.50, 0.55, 0.60, 0.68, 0.75})
    liq_metrics = [
        _compute_candidate_metrics(
            liq_obs, lambda o, t=t: _eval_cond_short_liq(o, t), f"> {t*100:.0f}%", t
        )
        for t in liq_grid
    ]
    analyses.append(
        _summarize_condition_analysis(
            condition_name="short_liquidation_dominance",
            display_name="5. Short Squeeze Dominance",
            current_value=f"> {current_params.short_liq_dominance_threshold * 100:.0f}% shorts",
            obs_count=len(liq_obs),
            min_samples=min_samples,
            candidates=liq_metrics,
            higher_is_stricter=True,
            current_val=current_params.short_liq_dominance_threshold,
            no_data_note=(
                f"Only {len(liq_obs)} historical forced liquidation windows captured "
                f"(need >= {min_samples}); multi-day WS liquidation capture still accumulating."
            ),
        )
    )

    # 6. Open Interest Change (tests BOTH Positive buildup AND Negative unwinding)
    oi_obs = _feed_tv_slice(
        [o for o in train_obs if _finite(o.get("oi_change_pct")) and o.get("success") is not None],
        split_per_feed,
    )
    oi_metrics: List[ConditionCandidateMetric] = []
    for direction, grid in [
        ("POSITIVE", sorted({current_params.oi_change_threshold_pct, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 5.0})),
        ("NEGATIVE", [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]),
    ]:
        prefix = "> +" if direction == "POSITIVE" else "< -"
        for t in grid:
            oi_metrics.append(
                _compute_candidate_metrics(
                    oi_obs,
                    lambda o, thr=t, d=direction: _eval_cond_oi(o, thr, d),
                    f"{prefix}{t:.2f}% ({direction})",
                    t,
                    direction=direction,
                )
            )
    analyses.append(
        _summarize_condition_analysis(
            condition_name="rising_open_interest",
            display_name="6. Open Interest Change",
            current_value=f"{'< -' if current_params.oi_direction == 'NEGATIVE' else '> +'}{current_params.oi_change_threshold_pct:.2f}% ({current_params.oi_direction})",
            obs_count=len(oi_obs),
            min_samples=min_samples,
            candidates=oi_metrics,
            higher_is_stricter=True,
            current_val=current_params.oi_change_threshold_pct,
            current_dir=current_params.oi_direction,
            no_data_note="Insufficient historical open interest change observations.",
        )
    )

    return analyses


def _summarize_condition_analysis(
    *,
    condition_name: str,
    display_name: str,
    current_value: str,
    obs_count: int,
    min_samples: int,
    candidates: List[ConditionCandidateMetric],
    higher_is_stricter: bool,
    current_val: float,
    current_dir: Optional[str] = None,
    no_data_note: str,
) -> ConditionParameterAnalysis:
    if obs_count < min_samples:
        return ConditionParameterAnalysis(
            condition_name=condition_name,
            display_name=display_name,
            current_value=current_value,
            recommended_value=None,
            status="INSUFFICIENT_HISTORICAL_DATA",
            observations_available=obs_count,
            is_too_strict_or_loose="INSUFFICIENT_DATA",
            candidates_tested=candidates,
            rationale=no_data_note,
        )

    scored = [c for c in candidates if c.robustness_score is not None and c.evaluated_count >= 3]
    if not scored:
        return ConditionParameterAnalysis(
            condition_name=condition_name,
            display_name=display_name,
            current_value=current_value,
            recommended_value=current_value,
            status="RETAIN_CURRENT",
            observations_available=obs_count,
            is_too_strict_or_loose="INSUFFICIENT_TRIGGERED_SAMPLES",
            candidates_tested=candidates,
            rationale="None of the candidates triggered >= 3 independent historical outcomes; retaining current baseline.",
        )

    best = max(scored, key=lambda c: (c.robustness_score or -1.0, c.precision or 0.0, c.evaluated_count))

    # Diagnose whether current setting looks too strict, too loose, or shifted in window/direction
    current_cand = next(
        (
            c
            for c in candidates
            if abs(c.candidate_value - current_val) < 1e-6
            and (current_dir is None or c.direction == current_dir)
        ),
        None,
    )
    diag = "CALIBRATED"
    if current_cand and best.candidate_label != current_cand.candidate_label:
        if current_dir is not None and best.direction != current_dir:
            diag = f"SHIFTED ({current_dir} -> {best.direction})"
        elif condition_name == "high_negative_funding":
            diag = "TOO_STRICT" if best.candidate_value > current_val else "TOO_LOOSE"
        else:
            diag = "TOO_STRICT" if (best.candidate_value < current_val if higher_is_stricter else best.candidate_value > current_val) else "TOO_LOOSE"

    changed = abs(best.candidate_value - current_val) > 1e-6 or (
        current_dir is not None and best.direction != current_dir
    )
    status = "OPTIMIZED" if changed else "RETAIN_CURRENT"
    rationale = (
        f"Best single-condition candidate `{best.candidate_label}` across {obs_count} historical obs: "
        f"precision={best.precision:.1%}, FPR={best.false_positive_rate:.1%}, "
        f"signals={best.evaluated_count}, missed wins={best.missed_opportunities}, "
        f"robustness={best.robustness_score:.1f}. Diagnosis: {diag}."
        if best.precision is not None and best.false_positive_rate is not None
        else f"Retaining current baseline `{current_value}`."
    )

    return ConditionParameterAnalysis(
        condition_name=condition_name,
        display_name=display_name,
        current_value=current_value,
        recommended_value=best.candidate_label,
        status=status,
        observations_available=obs_count,
        is_too_strict_or_loose=diag,
        candidates_tested=candidates,
        rationale=rationale,
    )


def _combo_matches_6(obs: Dict[str, Any], combo: Dict[str, Any]) -> bool:
    return (
        _eval_cond_funding(obs, combo["funding_threshold"]) is True
        and _eval_cond_price(obs, combo["price_change_threshold_pct"], combo["price_timeframe"]) is True
        and _eval_cond_volume(obs, combo["volume_spike_threshold"]) is True
        and _eval_cond_orderbook(obs, combo["orderbook_bid_threshold"]) is True
        and _eval_cond_short_liq(obs, combo["short_liq_dominance_threshold"]) is True
        and _eval_cond_oi(obs, combo["oi_change_threshold_pct"], combo["oi_direction"]) is True
    )


def _combo_matches_4(obs: Dict[str, Any], combo: Dict[str, Any]) -> bool:
    return (
        _eval_cond_funding(obs, combo["funding_threshold"]) is True
        and _eval_cond_price(obs, combo["price_change_threshold_pct"], combo["price_timeframe"]) is True
        and _eval_cond_volume(obs, combo["volume_spike_threshold"]) is True
        and _eval_cond_oi(obs, combo["oi_change_threshold_pct"], combo["oi_direction"]) is True
    )


def _evaluate_joint_combo(
    train_obs: List[Dict[str, Any]],
    val_obs: List[Dict[str, Any]],
    test_obs: List[Dict[str, Any]],
    combo: Dict[str, Any],
    mode: str,
) -> JointComboResult:
    matcher = _combo_matches_6 if mode == "ALL_6_CONDITIONS" else _combo_matches_4
    full_obs = train_obs + val_obs + test_obs

    tr_hits = deduplicate_chronological_events([o for o in train_obs if matcher(o, combo)], min_gap_seconds=300)
    va_hits = deduplicate_chronological_events([o for o in val_obs if matcher(o, combo)], min_gap_seconds=300)
    te_hits = deduplicate_chronological_events([o for o in test_obs if matcher(o, combo)], min_gap_seconds=300)
    all_hits = deduplicate_chronological_events([o for o in full_obs if matcher(o, combo)], min_gap_seconds=300)

    def _stats(hits: List[Dict[str, Any]], base_pool: List[Dict[str, Any]]) -> Tuple[int, int, Optional[float], Optional[float]]:
        ev_cnt = len(hits)
        if ev_cnt == 0:
            return 0, 0, None, None
        succ = sum(1 for h in hits if h["success"] is True)
        prec = succ / ev_cnt
        fpr = (ev_cnt - succ) / ev_cnt
        return ev_cnt, succ, prec, fpr

    tr_cnt, tr_succ, tr_prec, tr_fpr = _stats(tr_hits, train_obs)
    va_cnt, va_succ, va_prec, va_fpr = _stats(va_hits, val_obs)
    te_cnt, te_succ, te_prec, te_fpr = _stats(te_hits, test_obs)
    all_cnt, all_succ, all_prec, all_fpr = _stats(all_hits, full_obs)

    total_pos_pool = sum(1 for o in full_obs if o.get("success") is True)
    missed = max(0, total_pos_pool - all_succ)
    freq_pct = (all_cnt / max(1, len(full_obs))) * 100.0

    mfes = [float(h["mfe_pct"]) for h in all_hits if _finite(h.get("mfe_pct"))]
    maes = [float(h["mae_pct"]) for h in all_hits if _finite(h.get("mae_pct"))]
    m5s = [float(h["outcome_5m_pct"]) for h in all_hits if _finite(h.get("outcome_5m_pct"))]
    m15s = [float(h["outcome_15m_pct"]) for h in all_hits if _finite(h.get("outcome_15m_pct"))]
    m30s = [float(h["outcome_30m_pct"]) for h in all_hits if _finite(h.get("outcome_30m_pct"))]
    m60s = [float(h["outcome_60m_pct"]) for h in all_hits if _finite(h.get("outcome_60m_pct"))]
    tfavs = [float(h["time_to_favorable_min"]) for h in all_hits if _finite(h.get("time_to_favorable_min"))]
    tadvs = [float(h["time_to_adverse_min"]) for h in all_hits if _finite(h.get("time_to_adverse_min"))]

    avg_mfe = (sum(mfes) / len(mfes)) if mfes else None
    avg_mae = (sum(maes) / len(maes)) if maes else None

    reg_buckets: Dict[str, List[Dict[str, Any]]] = {}
    for h in all_hits:
        rk = f"{h.get('volatility_regime', 'MEDIUM')}/{h.get('market_direction', 'NEUTRAL')}"
        reg_buckets.setdefault(rk, []).append(h)
    regime_stats: List[RegimeStats] = []
    for rk, grp in sorted(reg_buckets.items(), key=lambda kv: -len(kv[1])):
        g_succ = sum(1 for x in grp if x.get("success") is True)
        regime_stats.append(
            RegimeStats(
                label=rk,
                count=len(grp),
                precision=round(g_succ / len(grp), 4) if grp else None,
            )
        )

    composite: Optional[float] = None
    # Strict anti-leakage ranking uses ONLY Train + Validation (Test stays completely held out)
    min_tr = 3 if mode == "ALL_6_CONDITIONS" else 2
    min_va = 2 if mode == "ALL_6_CONDITIONS" else 1
    if tr_cnt >= min_tr and (va_cnt >= min_va or len(val_obs) == 0):
        p_tr = tr_prec or 0.0
        p_va = va_prec if va_prec is not None else p_tr
        f_va = va_fpr if va_fpr is not None else (tr_fpr or 0.5)
        gap_penalty = abs(p_tr - p_va)
        tv_pool = max(1, len(train_obs) + len(val_obs))
        cov_ratio = min(1.0, (tr_cnt + va_cnt) / max(6.0, tv_pool * 0.10))
        risk_adj = max(0.0, min(1.0, ((avg_mfe or 0.0) - abs(avg_mae or 0.0) + 1.5) / 4.0))
        composite = round(
            100.0 * (
                0.42 * p_va
                + 0.18 * p_tr
                + 0.20 * (1.0 - f_va)
                + 0.12 * cov_ratio
                + 0.08 * risk_adj
                - 0.12 * gap_penalty
            ),
            2,
        )

    return JointComboResult(
        rank=0,
        params=combo,
        coverage_mode=mode,
        triggered_events=len([o for o in full_obs if matcher(o, combo)]),
        evaluated_events=all_cnt,
        successful_outcomes=all_succ,
        unsuccessful_outcomes=all_cnt - all_succ,
        precision=_safe_round(all_prec, 4),
        false_positive_rate=_safe_round(all_fpr, 4),
        missed_opportunities=missed,
        signal_frequency_pct=round(freq_pct, 2),
        avg_mfe_pct=_safe_round(avg_mfe, 3),
        avg_mae_pct=_safe_round(avg_mae, 3),
        avg_move_5m_pct=_safe_round((sum(m5s) / len(m5s)) if m5s else None, 3),
        avg_move_15m_pct=_safe_round((sum(m15s) / len(m15s)) if m15s else None, 3),
        avg_move_30m_pct=_safe_round((sum(m30s) / len(m30s)) if m30s else None, 3),
        avg_move_60m_pct=_safe_round((sum(m60s) / len(m60s)) if m60s else None, 3),
        avg_time_to_favorable_min=_safe_round((sum(tfavs) / len(tfavs)) if tfavs else None, 1),
        avg_time_to_adverse_min=_safe_round((sum(tadvs) / len(tadvs)) if tadvs else None, 1),
        oos_precision=_safe_round(te_prec, 4),
        oos_fpr=_safe_round(te_fpr, 4),
        composite_score=composite,
        regime_breakdown=regime_stats,
    )


def _pick_top_candidates(
    analyses: List[ConditionParameterAnalysis],
    cond_name: str,
    default_val: float,
    default_dir: Optional[str] = None,
    max_choices: int = 2,
) -> List[Tuple[float, Optional[str]]]:
    ana = next((a for a in analyses if a.condition_name == cond_name), None)
    out: List[Tuple[float, Optional[str]]] = [(default_val, default_dir)]
    if ana:
        scored = sorted(
            [c for c in ana.candidates_tested if c.robustness_score is not None],
            key=lambda c: c.robustness_score or -1.0,
            reverse=True,
        )
        for c in scored:
            pair = (float(c.candidate_value), c.direction)
            if not any(abs(pair[0] - e[0]) < 1e-6 and pair[1] == e[1] for e in out):
                out.append(pair)
            if len(out) >= max_choices + 1:
                break
    return out


async def optimize_joint_combinations(
    train_obs: List[Dict[str, Any]],
    val_obs: List[Dict[str, Any]],
    test_obs: List[Dict[str, Any]],
    analyses: List[ConditionParameterAnalysis],
    current_params: LiveSqueezeParameters,
    mode: str = "ALL_6_CONDITIONS",
) -> List[JointComboResult]:
    """Phase 4: Search combined multi-condition rules using chronological Train + Validation splits."""
    k = 2 if mode == "ALL_6_CONDITIONS" else 3
    f_choices = [v for v, _ in _pick_top_candidates(analyses, "high_negative_funding", current_params.funding_threshold, max_choices=k)]
    p_choices = [
        (v, d or current_params.price_timeframe)
        for v, d in _pick_top_candidates(analyses, "price_moving_up", current_params.price_change_threshold_pct, current_params.price_timeframe, max_choices=k)
    ]
    v_choices = [v for v, _ in _pick_top_candidates(analyses, "volume_spike", current_params.volume_spike_threshold, max_choices=k)]
    oi_choices = [
        (v, d or current_params.oi_direction)
        for v, d in _pick_top_candidates(analyses, "rising_open_interest", current_params.oi_change_threshold_pct, current_params.oi_direction, max_choices=k)
    ]
    if mode == "ALL_6_CONDITIONS":
        ob_choices = [v for v, _ in _pick_top_candidates(analyses, "orderbook_buy_pressure", current_params.orderbook_bid_threshold, max_choices=2)]
        liq_choices = [v for v, _ in _pick_top_candidates(analyses, "short_liquidation_dominance", current_params.short_liq_dominance_threshold, max_choices=2)]
    else:
        ob_choices = [current_params.orderbook_bid_threshold]
        liq_choices = [current_params.short_liq_dominance_threshold]

    combos: List[Dict[str, Any]] = []
    # Always include baseline first
    combos.append(
        {
            "funding_threshold": current_params.funding_threshold,
            "price_change_threshold_pct": current_params.price_change_threshold_pct,
            "price_timeframe": current_params.price_timeframe,
            "volume_spike_threshold": current_params.volume_spike_threshold,
            "orderbook_bid_threshold": current_params.orderbook_bid_threshold,
            "short_liq_dominance_threshold": current_params.short_liq_dominance_threshold,
            "oi_change_threshold_pct": current_params.oi_change_threshold_pct,
            "oi_direction": current_params.oi_direction,
        }
    )
    seen = {tuple(sorted(combos[0].items()))}
    for f in f_choices:
        for p_val, p_tf in p_choices:
            for v in v_choices:
                for ob in ob_choices:
                    for lq in liq_choices:
                        for oi_val, oi_dir in oi_choices:
                            c = {
                                "funding_threshold": f,
                                "price_change_threshold_pct": p_val,
                                "price_timeframe": p_tf,
                                "volume_spike_threshold": v,
                                "orderbook_bid_threshold": ob,
                                "short_liq_dominance_threshold": lq,
                                "oi_change_threshold_pct": oi_val,
                                "oi_direction": oi_dir,
                            }
                            key = tuple(sorted(c.items()))
                            if key not in seen:
                                seen.add(key)
                                combos.append(c)

    scored_results: List[JointComboResult] = []
    research_fallback: List[JointComboResult] = []
    for idx, combo in enumerate(combos):
        if idx % 50 == 0:
            await asyncio.sleep(0)  # Yield cleanly so FastAPI event loop stays responsive
        res = _evaluate_joint_combo(train_obs, val_obs, test_obs, combo, mode=mode)
        if res.composite_score is not None:
            scored_results.append(res)
        elif mode != "ALL_6_CONDITIONS" and res.evaluated_events >= 1:
            research_fallback.append(res)

    results = scored_results if scored_results else research_fallback
    results.sort(
        key=lambda r: (r.composite_score or -1.0, r.precision or 0.0, r.evaluated_events),
        reverse=True,
    )
    for i, item in enumerate(results, start=1):
        item.rank = i
    return results[:12]


def _strength_for_obs(obs: Dict[str, Any], params: LiveSqueezeParameters) -> float:
    p_val = obs.get("price_change_pct_1h") if params.price_timeframe == "1h" else obs.get("price_change_pct_24h")
    if not _finite(p_val) and params.price_timeframe == "24h":
        p_val = obs.get("price_change_pct_1h")
    s_cnt = int(obs.get("short_liq_count") or 0)
    l_cnt = int(obs.get("long_liq_count") or 0)
    tot = s_cnt + l_cnt
    if tot == 0 and _finite(obs.get("short_liq_dominance")):
        tot = settings.SQUEEZE_SHORT_LIQ_MIN_EVENTS
    strength, _ = compute_signal_strength(
        avg_funding=obs.get("funding_rate"),
        oi_change_pct=obs.get("oi_change_pct"),
        price_change_pct=p_val,
        volume_ratio=obs.get("volume_ratio"),
        orderbook_imbalance=obs.get("orderbook_imbalance"),
        short_liq_share=obs.get("short_liq_dominance"),
        total_liq_count=tot,
        has_reported_liqs=_finite(obs.get("short_liq_dominance")),
        freshness_seconds=0.0,
        data_status=DataStatus.LIVE,
        params=params,
    )
    return strength


def optimize_signal_strength_weights(
    train_obs: List[Dict[str, Any]],
    val_obs: List[Dict[str, Any]],
    test_obs: List[Dict[str, Any]],
    base_params: LiveSqueezeParameters,
) -> Tuple[List[WeightSchemeResult], LiveSqueezeParameters]:
    """Phase 5: Optimize Signal Strength component weights AFTER locking condition thresholds."""
    tv_matches = deduplicate_chronological_events(
        [o for o in (train_obs + val_obs) if _combo_matches_6(o, base_params.model_dump())],
        min_gap_seconds=300,
    )
    te_matches = deduplicate_chronological_events(
        [o for o in test_obs if _combo_matches_6(o, base_params.model_dump())],
        min_gap_seconds=300,
    )

    if len(tv_matches) < 6:
        return [], base_params

    results: List[WeightSchemeResult] = []
    best_scheme_params = base_params
    best_score = -999.0

    for name, weights in WEIGHT_SCHEMES:
        cand = base_params.model_copy(deep=True)
        cand.weight_funding = weights["funding_crowding"]
        cand.weight_oi = weights["oi_expansion"]
        cand.weight_price = weights["upward_price_momentum"]
        cand.weight_volume = weights["volume_participation"]
        cand.weight_orderbook = weights["orderbook_bid_depth"]
        cand.weight_short_liq = weights["short_liquidation_dominance"]

        scored_tv = [(_strength_for_obs(o, cand), o["success"]) for o in tv_matches if o["success"] is not None]
        wins = [s for s, ok in scored_tv if ok]
        losses = [s for s, ok in scored_tv if not ok]
        w_mean = (sum(wins) / len(wins)) if wins else None
        l_mean = (sum(losses) / len(losses)) if losses else None
        sep = ((w_mean - l_mean) if (w_mean is not None and l_mean is not None) else 0.0)

        scored_sorted = sorted(scored_tv, key=lambda x: x[0], reverse=True)
        top_n = max(1, len(scored_sorted) // 4)
        top_prec = sum(1 for _, ok in scored_sorted[:top_n] if ok) / top_n

        scored_te = [(_strength_for_obs(o, cand), o["success"]) for o in te_matches if o["success"] is not None]
        te_w = [s for s, ok in scored_te if ok]
        te_l = [s for s, ok in scored_te if not ok]
        oos_sep = ((sum(te_w) / len(te_w)) - (sum(te_l) / len(te_l))) if (te_w and te_l) else None

        sel_score = sep + (top_prec * 15.0)
        res = WeightSchemeResult(
            scheme_name=name,
            weights=weights,
            evaluated_events=len(scored_tv),
            win_mean_strength=_safe_round(w_mean, 2),
            loss_mean_strength=_safe_round(l_mean, 2),
            strength_separation=_safe_round(sep, 2),
            top_quartile_precision=_safe_round(top_prec, 4),
            oos_separation=_safe_round(oos_sep, 2),
            selected=False,
        )
        results.append(res)
        if sel_score > best_score:
            best_score = sel_score
            best_scheme_params = cand

    for r in results:
        if (
            abs(r.weights["funding_crowding"] - best_scheme_params.weight_funding) < 1e-6
            and abs(r.weights["oi_expansion"] - best_scheme_params.weight_oi) < 1e-6
            and abs(r.weights["upward_price_momentum"] - best_scheme_params.weight_price) < 1e-6
        ):
            r.selected = True
            break

    return results, best_scheme_params


# ---------------------------------------------------------------------------
# Phase 8: Comparison Table Builder
# ---------------------------------------------------------------------------

def _fmt_weights(p: LiveSqueezeParameters) -> str:
    return (
        f"F:{p.weight_funding:.0%} OI:{p.weight_oi:.0%} P:{p.weight_price:.0%} "
        f"V:{p.weight_volume:.0%} OB:{p.weight_orderbook:.0%} Liq:{p.weight_short_liq:.0%}"
    )


def _best_single_label(ana: Optional[ConditionParameterAnalysis], fallback: str) -> str:
    if ana is None:
        return fallback
    scored = [c for c in ana.candidates_tested if c.robustness_score is not None and c.evaluated_count >= 3]
    if not scored:
        return f"Unverified ({ana.observations_available} obs)"
    best = max(scored, key=lambda c: (c.robustness_score or -1.0, c.precision or 0.0, c.evaluated_count))
    return f"{best.candidate_label} (prec={best.precision:.0%}, n={best.evaluated_count})" if best.precision is not None else best.candidate_label


def _build_comparison_table(
    current: LiveSqueezeParameters,
    recommended: Optional[LiveSqueezeParameters],
    analyses: List[ConditionParameterAnalysis],
    top_joint: Optional[JointComboResult],
    threshold_rep: ThresholdOptimizationReport,
    gate_block_reason: Optional[str] = None,
) -> List[ParameterComparisonRow]:
    ana_map = {a.condition_name: a for a in analyses}
    wf_test_prec = top_joint.oos_precision if top_joint else None
    wf_fpr = top_joint.false_positive_rate if top_joint else None
    ev_cnt = top_joint.evaluated_events if top_joint else 0
    freq_str = f"{top_joint.signal_frequency_pct:.1f}% ({ev_cnt} ev)" if top_joint else "—"
    gate_passed = recommended is not None
    default_gate_status = (
        "GATE_BLOCKED_OOS_UNRELIABLE"
        if gate_block_reason == "REJECTED_UNRELIABLE"
        else "GATE_BLOCKED_INSUFFICIENT_DATA"
    )
    jp = top_joint.params if top_joint else {}

    def _row_status(cur_s: str, app_s: Optional[str]) -> str:
        if not gate_passed or app_s is None:
            return default_gate_status
        return "READY_FOR_APPROVAL" if app_s != cur_s else "NO_CHANGE_NEEDED"

    # Resolve research candidates transparently (from joint Phase 4 combo when available, else Phase 3 single sweep)
    res_fr = (
        f"< {float(jp['funding_threshold']) * 100:+.4f}% (Joint #{top_joint.rank})"
        if top_joint and "funding_threshold" in jp
        else _best_single_label(ana_map.get("high_negative_funding"), "No reliable candidate")
    )
    res_px = (
        f"> +{float(jp['price_change_threshold_pct']):.2f}% ({jp['price_timeframe']}) (Joint #{top_joint.rank})"
        if top_joint and "price_change_threshold_pct" in jp
        else _best_single_label(ana_map.get("price_moving_up"), "No reliable candidate")
    )
    res_vol = (
        f"> {float(jp['volume_spike_threshold']):.2f}x (Joint #{top_joint.rank})"
        if top_joint and "volume_spike_threshold" in jp
        else _best_single_label(ana_map.get("volume_spike"), "No reliable candidate")
    )
    res_ob = (
        f"> {float(jp['orderbook_bid_threshold']) * 100:.1f}%"
        if gate_passed and recommended
        else _best_single_label(ana_map.get("orderbook_buy_pressure"), "Insufficient L2 obs")
    )
    res_liq = (
        f"> {float(jp['short_liq_dominance_threshold']) * 100:.0f}%"
        if gate_passed and recommended
        else _best_single_label(ana_map.get("short_liquidation_dominance"), "Insufficient Liq obs")
    )
    res_oi = (
        f"{'< -' if jp.get('oi_direction') == 'NEGATIVE' else '> +'}{float(jp['oi_change_threshold_pct']):.2f}% ({jp.get('oi_direction')}) (Joint #{top_joint.rank})"
        if top_joint and "oi_change_threshold_pct" in jp
        else _best_single_label(ana_map.get("rising_open_interest"), "No reliable candidate")
    )

    cur_oi_str = f"{'< -' if current.oi_direction == 'NEGATIVE' else '> +'}{current.oi_change_threshold_pct:.2f}% ({current.oi_direction})"
    cur_w_str = _fmt_weights(current)

    app_fr = f"< {recommended.funding_threshold * 100:+.4f}%" if recommended else None
    app_px = f"> +{recommended.price_change_threshold_pct:.2f}% ({recommended.price_timeframe})" if recommended else None
    app_vol = f"> {recommended.volume_spike_threshold:.2f}x" if recommended else None
    app_ob = f"> {recommended.orderbook_bid_threshold * 100:.1f}%" if recommended else None
    app_liq = f"> {recommended.short_liq_dominance_threshold * 100:.0f}%" if recommended else None
    app_oi = (
        f"{'< -' if recommended.oi_direction == 'NEGATIVE' else '> +'}{recommended.oi_change_threshold_pct:.2f}% ({recommended.oi_direction})"
        if recommended
        else None
    )
    app_w = _fmt_weights(recommended) if recommended else None
    app_thr = f"{recommended.min_signal_strength:.0f}/100" if recommended else None

    cur_fr = f"< {current.funding_threshold * 100:+.4f}%"
    cur_px = f"> +{current.price_change_threshold_pct:.2f}% ({current.price_timeframe})"
    cur_vol = f"> {current.volume_spike_threshold:.2f}x"
    cur_ob = f"> {current.orderbook_bid_threshold * 100:.1f}%"
    cur_liq = f"> {current.short_liq_dominance_threshold * 100:.0f}%"
    cur_thr = f"{current.min_signal_strength:.0f}/100"

    blocked_label = "None (Gate Blocked — Live Kept)"

    rows: List[ParameterComparisonRow] = [
        ParameterComparisonRow(
            parameter="1. High Negative Funding Rate",
            current_value=cur_fr,
            research_candidate_value=res_fr,
            approved_recommended_value=app_fr or blocked_label,
            recommended_value=app_fr or blocked_label,
            approval_status=_row_status(cur_fr, app_fr),
            difference=(f"{(recommended.funding_threshold - current.funding_threshold) * 100:+.4f} pp" if recommended else f"Research vs Live: {res_fr}"),
            events_evaluated=ana_map["high_negative_funding"].observations_available if "high_negative_funding" in ana_map else ev_cnt,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["high_negative_funding"].rationale if "high_negative_funding" in ana_map else "",
            limitations="Reconstructed from exchange settled 8h funding history + live snapshots.",
        ),
        ParameterComparisonRow(
            parameter="2. Bullish Price Movement",
            current_value=cur_px,
            research_candidate_value=res_px,
            approved_recommended_value=app_px or blocked_label,
            recommended_value=app_px or blocked_label,
            approval_status=_row_status(cur_px, app_px),
            difference=(f"{recommended.price_change_threshold_pct - current.price_change_threshold_pct:+.2f}% ({recommended.price_timeframe})" if recommended else f"Research vs Live: {res_px}"),
            events_evaluated=ana_map["price_moving_up"].observations_available if "price_moving_up" in ana_map else ev_cnt,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["price_moving_up"].rationale if "price_moving_up" in ana_map else "",
            limitations="Tested across both 1h and 24h momentum windows.",
        ),
        ParameterComparisonRow(
            parameter="3. Volume Spike",
            current_value=cur_vol,
            research_candidate_value=res_vol,
            approved_recommended_value=app_vol or blocked_label,
            recommended_value=app_vol or blocked_label,
            approval_status=_row_status(cur_vol, app_vol),
            difference=(f"{recommended.volume_spike_threshold - current.volume_spike_threshold:+.2f}x" if recommended else f"Research vs Live: {res_vol}"),
            events_evaluated=ana_map["volume_spike"].observations_available if "volume_spike" in ana_map else ev_cnt,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["volume_spike"].rationale if "volume_spike" in ana_map else "",
            limitations="Normalized against causal trailing baseline volume.",
        ),
        ParameterComparisonRow(
            parameter="4. Order Book Buy Pressure",
            current_value=cur_ob,
            research_candidate_value=res_ob,
            approved_recommended_value=app_ob or blocked_label,
            recommended_value=app_ob or blocked_label,
            approval_status=_row_status(cur_ob, app_ob),
            difference=(f"{(recommended.orderbook_bid_threshold - current.orderbook_bid_threshold) * 100:+.1f} pp" if recommended else "Fixed baseline in 4-feed study"),
            events_evaluated=ana_map["orderbook_buy_pressure"].observations_available if "orderbook_buy_pressure" in ana_map else 0,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["orderbook_buy_pressure"].rationale if "orderbook_buy_pressure" in ana_map else "",
            limitations="Public REST lacks historical L2 snapshots; requires live collector coverage.",
        ),
        ParameterComparisonRow(
            parameter="5. Short Squeeze Dominance",
            current_value=cur_liq,
            research_candidate_value=res_liq,
            approved_recommended_value=app_liq or blocked_label,
            recommended_value=app_liq or blocked_label,
            approval_status=_row_status(cur_liq, app_liq),
            difference=(f"{(recommended.short_liq_dominance_threshold - current.short_liq_dominance_threshold) * 100:+.0f} pp" if recommended else "Fixed baseline in 4-feed study"),
            events_evaluated=ana_map["short_liquidation_dominance"].observations_available if "short_liquidation_dominance" in ana_map else 0,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["short_liquidation_dominance"].rationale if "short_liquidation_dominance" in ana_map else "",
            limitations="Measured strictly from genuine WS / DB liquidation events (never estimated).",
        ),
        ParameterComparisonRow(
            parameter="6. Open Interest Change",
            current_value=cur_oi_str,
            research_candidate_value=res_oi,
            approved_recommended_value=app_oi or blocked_label,
            recommended_value=app_oi or blocked_label,
            approval_status=_row_status(cur_oi_str, app_oi),
            difference=(f"{recommended.oi_change_threshold_pct - current.oi_change_threshold_pct:+.2f}% ({recommended.oi_direction})" if recommended else f"Research vs Live: {res_oi}"),
            events_evaluated=ana_map["rising_open_interest"].observations_available if "rising_open_interest" in ana_map else ev_cnt,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale=ana_map["rising_open_interest"].rationale if "rising_open_interest" in ana_map else "",
            limitations="Evaluated BOTH POSITIVE buildup and NEGATIVE unwinding directions.",
        ),
        ParameterComparisonRow(
            parameter="7. Signal Strength Formula Weights",
            current_value=cur_w_str,
            research_candidate_value=(app_w or "Deferred (needs >=6 joint 6/6 events)"),
            approved_recommended_value=app_w or blocked_label,
            recommended_value=app_w or blocked_label,
            approval_status=_row_status(cur_w_str, app_w),
            difference=("Optimized" if (recommended is not None and app_w != cur_w_str) else ("Pending 6/6 gate" if not recommended else "No change")),
            events_evaluated=ev_cnt,
            oos_precision=wf_test_prec,
            false_positive_rate=wf_fpr,
            signal_frequency=freq_str,
            rationale="Weights strictly sum to 1.00 across 6 non-double-counted feeds; zero missing-data inflation.",
            limitations="Evaluated strictly downstream after 6-condition joint lock.",
        ),
        ParameterComparisonRow(
            parameter="8. Min Signal Strength Threshold",
            current_value=cur_thr,
            research_candidate_value=(
                f"{threshold_rep.recommended_threshold:.0f}/100"
                if threshold_rep.recommended_threshold is not None
                else "Unresolved (<20 evaluated 6/6)"
            ),
            approved_recommended_value=app_thr or blocked_label,
            recommended_value=app_thr or blocked_label,
            approval_status=_row_status(cur_thr, app_thr),
            difference=(f"{recommended.min_signal_strength - current.min_signal_strength:+.0f} pts" if recommended else "Pending 6/6 gate"),
            events_evaluated=threshold_rep.distribution.evaluated_outcomes_count if threshold_rep.distribution else ev_cnt,
            oos_precision=threshold_rep.walk_forward.out_of_sample_precision if threshold_rep.walk_forward else wf_test_prec,
            false_positive_rate=threshold_rep.walk_forward.out_of_sample_fpr if threshold_rep.walk_forward else wf_fpr,
            signal_frequency=freq_str,
            rationale=threshold_rep.recommendation_explanation or "Evaluated downstream after joint 6-condition optimization.",
            limitations="Subject to minimum 6/6 mandatory confirmation rule.",
        ),
    ]
    return rows


# ---------------------------------------------------------------------------
# Stateful Parameter Optimization Coordinator
# ---------------------------------------------------------------------------

class ParameterOptimizationCoordinator:
    """Orchestrates Phases 1-8 non-blockingly and manages approved config versions & rollback."""

    def __init__(self) -> None:
        self._is_running: bool = False
        self._bg_task: Optional[asyncio.Task[None]] = None
        self._latest_report: Optional[FullOptimizationReport] = None

    def get_latest_report(self) -> FullOptimizationReport:
        if self._latest_report is not None:
            rep = self._latest_report.model_copy(deep=True)
            rep.is_running = self._is_running
            rep.current_parameters = validation_engine.get_active_parameters_sync()
            return rep
        return FullOptimizationReport(
            status="INSUFFICIENT_HISTORICAL_DATA",
            is_running=self._is_running,
            current_parameters=validation_engine.get_active_parameters_sync(),
            reliability_note="Full optimization has not run yet. Click 'Run Full Optimization' to audit & analyze historical data.",
            stages=[
                OptimizationStageStatus(phase=p, name=n, status="PENDING", detail="Not yet executed.")
                for p, n in _STAGE_NAMES
            ],
        )

    async def _persist_report_cache(self, rep: FullOptimizationReport) -> None:
        try:
            payload_json = rep.model_dump_json()
            async with async_session_factory() as session:
                res = await session.execute(
                    select(OptimizationReportCache).where(OptimizationReportCache.id == 1)
                )
                row = res.scalar_one_or_none()
                if row is not None:
                    row.report_json = payload_json
                    row.updated_at = datetime.now(timezone.utc)
                else:
                    session.add(OptimizationReportCache(id=1, report_json=payload_json))
                await session.commit()
        except Exception as exc:
            logger.debug("Failed to persist optimization report cache: %s", exc)

    async def get_latest_report_async(self) -> FullOptimizationReport:
        """Return in-memory report, restore cached DB report across restarts, or return live DB audit."""
        await validation_engine.load_approved_threshold()
        if self._latest_report is not None:
            return self.get_latest_report()

        try:
            async with async_session_factory() as session:
                cache_res = await session.execute(
                    select(OptimizationReportCache).where(OptimizationReportCache.id == 1)
                )
                cache_row = cache_res.scalar_one_or_none()
                if cache_row is not None and cache_row.report_json:
                    parsed = FullOptimizationReport.model_validate_json(cache_row.report_json)
                    if not parsed.complete_observations_diagnostics:
                        obs_res = await session.execute(
                            select(MarketFeatureObservation).order_by(MarketFeatureObservation.timestamp)
                        )
                        raw_rows = obs_res.scalars().all()
                        if raw_rows:
                            parsed_obs = [obs_row_to_dict(r) for r in raw_rows]
                            parsed.complete_observations_diagnostics = build_complete_observation_diagnostics(
                                parsed_obs, validation_engine.get_active_parameters_sync()
                            )
                    self._latest_report = parsed
                    return self.get_latest_report()

                obs_res = await session.execute(
                    select(MarketFeatureObservation).order_by(MarketFeatureObservation.timestamp)
                )
                raw_rows = obs_res.scalars().all()
                if raw_rows:
                    parsed_obs = [obs_row_to_dict(r) for r in raw_rows]
                    audit = build_historical_audit(parsed_obs)
                    rep = self.get_latest_report()
                    rep.data_audit = audit
                    rep.complete_observations_diagnostics = build_complete_observation_diagnostics(
                        parsed_obs, rep.current_parameters
                    )
                    if audit.total_observations > 0:
                        rep.reliability_note = (
                            f"Audited {audit.total_observations} historical observations "
                            f"({audit.evaluated_outcomes_count} evaluated, complete 6/6={audit.complete_all_6_conditions_count}, "
                            f"complete evaluated={audit.complete_6_evaluated_count}). "
                            "Click 'Run Full Optimization' to run Phases 1–8."
                        )
                    return rep
        except Exception as exc:
            logger.debug("Async optimization report load fallback: %s", exc)
        return self.get_latest_report()

    def start_background_optimization(self, min_events_required: Optional[int] = None) -> FullOptimizationReport:
        """Launch full optimization non-blockingly if not already running."""
        if not self._is_running:
            self._is_running = True
            self._bg_task = asyncio.create_task(
                self._bg_runner(min_events_required=min_events_required)
            )
        return self.get_latest_report()

    async def _bg_runner(self, min_events_required: Optional[int] = None) -> None:
        try:
            await self.run_full_optimization(min_events_required=min_events_required)
        except Exception as exc:
            logger.error("Background optimization error: %s", exc)
        finally:
            self._is_running = False

    async def persist_live_observation(self, market_data: Dict[str, Any], *, now: Optional[datetime] = None) -> None:
        row = build_live_observation_row(market_data, now=now)
        if row is None:
            return
        try:
            async with async_session_factory() as session:
                exists = await session.execute(
                    select(MarketFeatureObservation.id).where(MarketFeatureObservation.obs_key == row.obs_key)
                )
                if exists.scalar_one_or_none() is None:
                    session.add(row)
                    await session.commit()
        except Exception as exc:
            logger.debug("Live feature observation insert skipped: %s", exc)

    async def update_observation_outcomes(self, *, fetch_missing_candles: bool = False) -> int:
        """Strictly chronological outcome updater & repairer delegating to canonical backfill engine."""
        try:
            res = await backfill_observation_outcomes(
                dry_run=False,
                force_repair=False,
                fetch_missing_candles=fetch_missing_candles,
            )
            return int(res.evaluated_count + res.repaired_count)
        except Exception as exc:
            logger.debug("Observation outcome updater skipped: %s", exc)
            return 0

    async def reconstruct_historical_observations(
        self, symbols: Optional[List[str]] = None, limit_15m: int = 500
    ) -> Dict[str, Any]:
        """Phase 2: Reconstruct causal historical 15m observations + closed CandleHistory + outcome backfill."""
        from app.collectors.market_collector import market_collector

        syms = symbols or settings.SUPPORTED_SYMBOLS
        inserted = 0
        fetched_bars = 0
        errors: List[str] = []
        now_utc = datetime.now(timezone.utc)

        adapters = market_collector.adapters
        binance = adapters.get("binance")
        bybit = adapters.get("bybit")
        okx = adapters.get("okx")

        for sym in syms:
            await asyncio.sleep(0)
            klines = None
            oi_pts = None
            fund_pts = None
            src_ex = "binance"

            if binance is not None and not market_collector.should_skip_rest("binance"):
                try:
                    klines = await binance.get_klines(sym, interval="15m", limit=limit_15m)
                    if klines:
                        oi_pts = await binance.get_open_interest_history(sym, period="15m", limit=limit_15m)
                        fund_pts = await binance.get_funding_history(sym, limit=200)
                except Exception as exc:
                    errors.append(f"{sym}:binance:{exc}")

            if (not klines or not oi_pts) and bybit is not None and not market_collector.should_skip_rest("bybit"):
                try:
                    src_ex = "bybit"
                    if not klines:
                        klines = await bybit.get_klines(sym, interval="15m", limit=min(1000, limit_15m))
                    if klines and not oi_pts:
                        hint = klines[-1]["close"]
                        oi_pts = await bybit.get_open_interest_history(sym, interval="15min", limit=min(200, limit_15m), price_hint=hint)
                    if klines and not fund_pts:
                        fund_pts = await bybit.get_funding_history(sym, limit=200)
                except Exception as exc:
                    errors.append(f"{sym}:bybit:{exc}")

            if not klines and okx is not None and not market_collector.should_skip_rest("okx"):
                try:
                    src_ex = "okx"
                    klines = await okx.get_klines(sym, interval="15m", limit=min(300, limit_15m))
                    if klines and not fund_pts and hasattr(okx, "get_funding_history"):
                        fund_pts = await okx.get_funding_history(sym, limit=100)
                except Exception as exc:
                    errors.append(f"{sym}:okx:{exc}")

            if not klines:
                continue

            closed_bars = deduplicate_candles_by_open_ts(klines, interval_minutes=15, now_utc=now_utc)
            if not closed_bars:
                continue

            # Persist closed 15m candles into CandleHistory cleanly (deduplicated) for local offline backfill
            async with async_session_factory() as session:
                min_c_open = closed_bars[0]["open_ts"]
                existing_c = set(
                    normalize_utc(t)
                    for t in (
                        await session.execute(
                            select(CandleHistory.timestamp).where(
                                CandleHistory.symbol == sym.upper(),
                                CandleHistory.exchange == src_ex,
                                CandleHistory.interval == "15m",
                                CandleHistory.timestamp >= min_c_open,
                            )
                        )
                    ).scalars().all()
                    if normalize_utc(t) is not None
                )
                new_candles = [
                    CandleHistory(
                        symbol=sym.upper(),
                        exchange=src_ex,
                        timestamp=cb["open_ts"],
                        interval="15m",
                        open=cb["open"],
                        high=cb["high"],
                        low=cb["low"],
                        close=cb["close"],
                        volume=cb["volume"],
                        data_status=DataStatus.LIVE.value,
                    )
                    for cb in closed_bars
                    if cb["open_ts"] not in existing_c
                ]
                if new_candles:
                    session.add_all(new_candles)
                    await session.commit()

            # Query DB for any genuine liquidation or L2 orderbook snapshots within the reconstructed horizon
            min_ts = closed_bars[0]["open_ts"] - timedelta(hours=2)
            max_ts = closed_bars[-1]["close_ts"] + timedelta(hours=1)
            liq_dicts: List[Dict[str, Any]] = []
            ob_dicts: List[Dict[str, Any]] = []
            async with async_session_factory() as session:
                lq_res = await session.execute(
                    select(LiquidationEvent).where(
                        LiquidationEvent.symbol == sym.upper(),
                        LiquidationEvent.timestamp >= min_ts,
                        LiquidationEvent.timestamp <= max_ts,
                    )
                )
                for lq in lq_res.scalars().all():
                    liq_dicts.append({"timestamp": lq.timestamp, "side": lq.side})

                ob_res = await session.execute(
                    select(MarketFeatureObservation).where(
                        MarketFeatureObservation.symbol == sym.upper(),
                        MarketFeatureObservation.origin == "LIVE_COLLECTOR",
                        MarketFeatureObservation.timestamp >= min_ts,
                        MarketFeatureObservation.timestamp <= max_ts,
                        MarketFeatureObservation.orderbook_imbalance.is_not(None),
                    )
                )
                for sn in ob_res.scalars().all():
                    ob_dicts.append({"timestamp": sn.timestamp, "orderbook_imbalance": sn.orderbook_imbalance})

            built = reconstruct_symbol_bars_pure(
                symbol=sym,
                exchange=src_ex,
                klines_15m=klines,
                oi_points=oi_pts or [],
                funding_points=fund_pts or [],
                liq_events=liq_dicts,
                ob_snapshots=ob_dicts,
                now_utc=now_utc,
            )
            fetched_bars += len(built)
            if not built:
                continue

            async with async_session_factory() as session:
                keys = [r.obs_key for r in built]
                existing_res = await session.execute(
                    select(MarketFeatureObservation.obs_key).where(MarketFeatureObservation.obs_key.in_(keys))
                )
                existing_set = {row[0] for row in existing_res.all()}
                # Also prevent duplicating legacy open-time-indexed HIST_RECONSTRUCTED rows already stored
                legacy_res = await session.execute(
                    select(MarketFeatureObservation.timestamp).where(
                        MarketFeatureObservation.symbol == sym.upper(),
                        MarketFeatureObservation.exchange == src_ex,
                        MarketFeatureObservation.origin == "HIST_RECONSTRUCTED",
                        MarketFeatureObservation.candle_open_timestamp.is_(None),
                        MarketFeatureObservation.timestamp >= min_ts,
                    )
                )
                legacy_open_ts = {
                    normalize_utc(t) for t in legacy_res.scalars().all() if normalize_utc(t) is not None
                }
                new_rows = [
                    r
                    for r in built
                    if r.obs_key not in existing_set
                    and (r.candle_open_timestamp is None or normalize_utc(r.candle_open_timestamp) not in legacy_open_ts)
                ]
                if new_rows:
                    session.add_all(new_rows)
                    await session.commit()
                    inserted += len(new_rows)

        # Immediately backfill any newly matured pending outcomes using newly stored 15m candles
        backfill_res = await backfill_observation_outcomes(
            dry_run=False, force_repair=False, fetch_missing_candles=False, now_utc=now_utc
        )

        return {
            "symbols_processed": len(syms),
            "reconstructed_bars": fetched_bars,
            "newly_inserted": inserted,
            "backfill_evaluated": backfill_res.evaluated_count,
            "backfill_repaired": backfill_res.repaired_count,
            "errors": errors,
        }

    async def run_full_optimization(
        self, min_events_required: Optional[int] = None
    ) -> FullOptimizationReport:
        """Execute all 8 optimization phases cleanly and return transparent report (never auto-applies)."""
        await validation_engine.load_approved_threshold()
        current_params = validation_engine.get_active_parameters_sync()
        min_req = min_events_required or settings.OPTIMIZER_MIN_EVENTS_REQUIRED
        now = datetime.now(timezone.utc)
        self._is_running = True

        try:
            # Always backfill newly matured >=60m observations & repair incomplete flags before auditing
            backfill_info: Optional[Dict[str, Any]] = None
            try:
                bf = await backfill_observation_outcomes(
                    dry_run=False, force_repair=False, fetch_missing_candles=True, now_utc=now
                )
                backfill_info = {
                    "evaluated_count": bf.evaluated_count,
                    "repaired_count": bf.repaired_count,
                    "skipped_valid_count": bf.skipped_valid_count,
                    "skipped_pending_count": bf.skipped_pending_count,
                    "skipped_insufficient_coverage_count": bf.skipped_insufficient_coverage_count,
                    "failed_count": bf.failed_count,
                    "evaluated_at": bf.evaluated_at.isoformat() if bf.evaluated_at else None,
                }
            except Exception as exc:
                logger.debug("Pre-optimization outcome backfill skipped: %s", exc)

            async with async_session_factory() as session:
                res = await session.execute(
                    select(MarketFeatureObservation).order_by(MarketFeatureObservation.timestamp)
                )
                raw_rows = res.scalars().all()

            all_obs = [obs_row_to_dict(r) for r in raw_rows]
            audit = build_historical_audit(all_obs)
            complete_diags = build_complete_observation_diagnostics(all_obs, current_params, now_utc=now)
            eval_obs = sorted(
                [o for o in all_obs if o.get("success") is not None],
                key=lambda o: o["timestamp"],
            )

            stages: List[OptimizationStageStatus] = [
                OptimizationStageStatus(
                    phase=1,
                    name="Codebase & Historical Audit",
                    status="COMPLETED",
                    detail=(
                        f"{audit.total_observations} total obs ({audit.evaluated_outcomes_count} evaluated), "
                        f"complete 6/6={audit.complete_all_6_conditions_count} (evaluated={audit.complete_6_evaluated_count})."
                    ),
                ),
                OptimizationStageStatus(
                    phase=2,
                    name="Historical Collection & Reconstruction",
                    status="COMPLETED" if audit.total_observations > 0 else "SKIPPED_INSUFFICIENT_DATA",
                    detail=(
                        f"Funding={audit.funding_coverage_pct:.0f}%, Price={audit.price_coverage_pct:.0f}%, "
                        f"Vol={audit.volume_coverage_pct:.0f}%, OI={audit.oi_coverage_pct:.0f}%, "
                        f"OB={audit.orderbook_coverage_pct:.0f}%, Liq={audit.liquidation_coverage_pct:.0f}%."
                    ),
                ),
            ]

            if len(eval_obs) < min_req:
                stages.extend(
                    OptimizationStageStatus(
                        phase=p,
                        name=n,
                        status="SKIPPED_INSUFFICIENT_DATA",
                        detail=f"Need >= {min_req} evaluated historical observations (have {len(eval_obs)}).",
                    )
                    for p, n in _STAGE_NAMES[2:]
                )
                rep = FullOptimizationReport(
                    status="INSUFFICIENT_HISTORICAL_DATA",
                    optimization_version=OPTIMIZER_VERSION,
                    optimization_timestamp=now,
                    is_running=False,
                    pending_user_approval=False,
                    stages=stages,
                    data_audit=audit,
                    current_parameters=current_params,
                    recommended_parameters=None,
                    complete_observations_diagnostics=complete_diags,
                    last_backfill_summary=backfill_info,
                    reliability_note=(
                        f"Insufficient evaluated historical dataset ({len(eval_obs)}/{min_req}). "
                        "Trigger 'Reconstruct Public Bars' or allow live collector accumulation; live configuration preserved untouched."
                    ),
                )
                self._latest_report = rep
                await self._persist_report_cache(rep)
                return rep

            # Strict chronological 50 / 25 / 25 split
            n = len(eval_obs)
            t_end = max(1, int(n * 0.50))
            v_end = max(t_end + 1, int(n * 0.75))
            train_all = eval_obs[:t_end]
            val_all = eval_obs[t_end:v_end]
            test_all = eval_obs[v_end:]

            # Phase 3: Individual 6-condition sweeps on chronological Train+Val per feed
            cond_min_samples = max(5, min_req // 2)
            analyses = optimize_individual_conditions(
                eval_obs, current_params, min_samples=cond_min_samples, split_per_feed=True
            )
            await asyncio.sleep(0)
            stages.append(
                OptimizationStageStatus(
                    phase=3,
                    name="Individual 6-Condition Sweeps",
                    status="COMPLETED",
                    detail=", ".join(f"{a.display_name.split('.')[0]}:{a.status[:3]}" for a in analyses),
                )
            )

            # Separate complete 6/6 dataset vs 4-observable dataset
            complete_6 = [
                o
                for o in eval_obs
                if _finite(o.get("funding_rate"))
                and (_finite(o.get("price_change_pct_24h")) or _finite(o.get("price_change_pct_1h")))
                and _finite(o.get("volume_ratio"))
                and _finite(o.get("oi_change_pct"))
                and _finite(o.get("orderbook_imbalance"))
                and _finite(o.get("short_liq_dominance"))
            ]
            four_feed_obs = [
                o
                for o in eval_obs
                if _finite(o.get("funding_rate"))
                and (_finite(o.get("price_change_pct_24h")) or _finite(o.get("price_change_pct_1h")))
                and _finite(o.get("volume_ratio"))
                and _finite(o.get("oi_change_pct"))
            ]

            substudy_note: Optional[str] = None
            joint_results: List[JointComboResult] = []
            has_complete_6 = len(complete_6) >= min_req

            if not has_complete_6:
                # Honest 4-observable research sub-study while strictly blocking unverified 6/6 recommendation
                if len(four_feed_obs) >= min_req:
                    f_n = len(four_feed_obs)
                    f_t = max(1, int(f_n * 0.50))
                    f_v = max(f_t + 1, int(f_n * 0.75))
                    joint_results = await optimize_joint_combinations(
                        four_feed_obs[:f_t],
                        four_feed_obs[f_t:f_v],
                        four_feed_obs[f_v:],
                        analyses,
                        current_params,
                        mode="4_OBSERVABLE_FEEDS_RESEARCH",
                    )
                    substudy_note = (
                        f"4-Observable Public Feed Research Sub-Study evaluated {f_n} causal bars (Funding + Price + Volume + OI); "
                        f"complete 6/6 historical depth currently has {len(complete_6)}/{min_req} rows because public REST omits L2 Order Book "
                        "and forced liquidation history. Orderbook & Short-Liq thresholds remain conservatively fixed at baseline."
                    )
                else:
                    substudy_note = (
                        f"Only {len(complete_6)}/{min_req} complete 6/6 samples and {len(four_feed_obs)}/{min_req} 4-feed samples."
                    )

                stages.extend([
                    OptimizationStageStatus(
                        phase=4,
                        name="Joint 6-Condition Optimization",
                        status="SKIPPED_INSUFFICIENT_DATA",
                        detail=(
                            f"Only {len(complete_6)}/{min_req} evaluated complete 6/6 samples "
                            f"(total 6/6 recorded={audit.complete_all_6_conditions_count}; ran 4-feed research sub-study)."
                        ),
                    ),
                    OptimizationStageStatus(phase=5, name="Signal Strength Weight Optimization", status="SKIPPED_INSUFFICIENT_DATA", detail="Blocked until complete 6/6 sample threshold reached."),
                    OptimizationStageStatus(phase=6, name="Downstream Threshold Backtesting", status="SKIPPED_INSUFFICIENT_DATA", detail="Blocked until complete 6/6 sample threshold reached."),
                    OptimizationStageStatus(phase=7, name="Walk-Forward Unseen Validation", status="SKIPPED_INSUFFICIENT_DATA", detail="Blocked until complete 6/6 sample threshold reached."),
                    OptimizationStageStatus(phase=8, name="Comparison Table & Governance", status="COMPLETED", detail="Live baseline configuration untouched."),
                ])
                empty_thresh = ThresholdOptimizationReport(
                    status="INSUFFICIENT_HISTORICAL_DATA",
                    backtest_version=BACKTEST_VERSION,
                    current_approved_threshold=current_params.min_signal_strength,
                    sample_size_warning=substudy_note,
                    recommendation_explanation=substudy_note or "",
                )
                comp_rows = _build_comparison_table(
                    current_params, None, analyses, joint_results[0] if joint_results else None, empty_thresh,
                    gate_block_reason="INSUFFICIENT_HISTORICAL_DATA",
                )
                rep = FullOptimizationReport(
                    status="INSUFFICIENT_HISTORICAL_DATA",
                    optimization_version=OPTIMIZER_VERSION,
                    optimization_timestamp=now,
                    is_running=False,
                    pending_user_approval=False,
                    stages=stages,
                    data_audit=audit,
                    current_parameters=current_params,
                    recommended_parameters=None,
                    parameter_comparison=comp_rows,
                    condition_analyses=analyses,
                    joint_results=joint_results,
                    observable_substudy_note=substudy_note,
                    weight_scheme_results=[],
                    threshold_report=empty_thresh,
                    complete_observations_diagnostics=complete_diags,
                    last_backfill_summary=backfill_info,
                    reliability_note=(
                        substudy_note
                        or f"Insufficient complete 6/6 historical depth ({len(complete_6)}/{min_req}); live baseline preserved."
                    ),
                )
                self._latest_report = rep
                await self._persist_report_cache(rep)
                return rep

            # Full 6/6 dataset exists -> split chronologically 50/25/25 strictly on complete 6/6 set
            n6 = len(complete_6)
            t6 = max(1, int(n6 * 0.50))
            v6 = max(t6 + 1, int(n6 * 0.75))
            c_train, c_val, c_test = complete_6[:t6], complete_6[t6:v6], complete_6[v6:]

            joint_results = await optimize_joint_combinations(
                c_train, c_val, c_test, analyses, current_params, mode="ALL_6_CONDITIONS"
            )
            if not joint_results:
                stages.extend([
                    OptimizationStageStatus(phase=4, name="Joint 6-Condition Optimization", status="REJECTED_UNRELIABLE", detail="No joint combination triggered minimum training/validation samples."),
                    OptimizationStageStatus(phase=5, name="Signal Strength Weight Optimization", status="SKIPPED_INSUFFICIENT_DATA", detail="Skipped."),
                    OptimizationStageStatus(phase=6, name="Downstream Threshold Backtesting", status="SKIPPED_INSUFFICIENT_DATA", detail="Skipped."),
                    OptimizationStageStatus(phase=7, name="Walk-Forward Unseen Validation", status="SKIPPED_INSUFFICIENT_DATA", detail="Skipped."),
                    OptimizationStageStatus(phase=8, name="Comparison Table & Governance", status="COMPLETED", detail="Current baseline retained."),
                ])
                empty_thresh = ThresholdOptimizationReport(
                    status="NO_RELIABLE_THRESHOLD",
                    backtest_version=BACKTEST_VERSION,
                    current_approved_threshold=current_params.min_signal_strength,
                    recommendation_explanation="No joint 6-condition candidate met minimum statistical frequency.",
                )
                rep = FullOptimizationReport(
                    status="REJECTED_UNRELIABLE",
                    optimization_version=OPTIMIZER_VERSION,
                    optimization_timestamp=now,
                    is_running=False,
                    pending_user_approval=False,
                    stages=stages,
                    data_audit=audit,
                    current_parameters=current_params,
                    recommended_parameters=None,
                    parameter_comparison=_build_comparison_table(
                        current_params, None, analyses, None, empty_thresh,
                        gate_block_reason="REJECTED_UNRELIABLE",
                    ),
                    condition_analyses=analyses,
                    joint_results=[],
                    weight_scheme_results=[],
                    threshold_report=empty_thresh,
                    complete_observations_diagnostics=complete_diags,
                    last_backfill_summary=backfill_info,
                    reliability_note="No 6/6 parameter combo achieved reliable trigger volume across Train+Validation splits.",
                )
                self._latest_report = rep
                await self._persist_report_cache(rep)
                return rep

            best_joint = joint_results[0]
            stages.append(
                OptimizationStageStatus(
                    phase=4,
                    name="Joint 6-Condition Optimization",
                    status="COMPLETED",
                    detail=(
                        f"Top combo across {len(complete_6)} 6/6 samples: {best_joint.evaluated_events} setups, "
                        f"full prec={best_joint.precision:.1%}, unseen OOS prec={f'{best_joint.oos_precision:.1%}' if best_joint.oos_precision is not None else 'N/A'}."
                        if best_joint.precision is not None else "Evaluated."
                    ),
                )
            )

            # Build intermediate params from Phase 4 before running Phase 5 weight optimization
            rec_params = current_params.model_copy(deep=True)
            jp = best_joint.params
            rec_params.funding_threshold = float(jp["funding_threshold"])
            rec_params.price_change_threshold_pct = float(jp["price_change_threshold_pct"])
            rec_params.price_timeframe = str(jp["price_timeframe"])
            rec_params.volume_spike_threshold = float(jp["volume_spike_threshold"])
            rec_params.orderbook_bid_threshold = float(jp["orderbook_bid_threshold"])
            rec_params.short_liq_dominance_threshold = float(jp["short_liq_dominance_threshold"])
            rec_params.oi_change_threshold_pct = float(jp["oi_change_threshold_pct"])
            rec_params.oi_direction = str(jp["oi_direction"])

            # Phase 5: Downstream Signal Strength Weight Optimization
            weight_results, rec_params = optimize_signal_strength_weights(
                c_train, c_val, c_test, rec_params
            )
            sel_weight = next((w for w in weight_results if w.selected), None)
            stages.append(
                OptimizationStageStatus(
                    phase=5,
                    name="Signal Strength Weight Optimization",
                    status="COMPLETED" if weight_results else "SKIPPED_INSUFFICIENT_DATA",
                    detail=(
                        f"Selected `{sel_weight.scheme_name}` (win-loss separation {sel_weight.strength_separation:+.1f} pts)."
                        if sel_weight and sel_weight.strength_separation is not None
                        else "Retained baseline weights."
                    ),
                )
            )

            # Phases 6 & 7: Downstream Minimum Signal Strength Backtesting + Walk-Forward on 6/6 matches
            matched_events: List[Dict[str, Any]] = []
            for o in complete_6:
                if _combo_matches_6(o, jp):
                    ev = dict(o)
                    ev["event_id"] = o["obs_key"]
                    ev["signal_strength"] = _strength_for_obs(o, rec_params)
                    matched_events.append(ev)
            matched_events = deduplicate_chronological_events(matched_events, min_gap_seconds=300)

            wf_min_req = max(8, min(min_req, len(matched_events) if len(matched_events) >= 12 else min_req))
            thresh_rep = run_walk_forward_and_optimize(
                matched_events,
                current_approved_threshold=current_params.min_signal_strength,
                min_events_required=wf_min_req,
            )

            # Enforce rigorous unseen Test Gate across BOTH Phase 4 OOS & Phase 7 Walk-Forward
            oos_prec = best_joint.oos_precision
            oos_fpr = best_joint.oos_fpr
            joint_oos_failed = (
                oos_prec is None
                or oos_fpr is None
                or oos_prec < settings.OPTIMIZER_MIN_TEST_PRECISION
                or oos_fpr > settings.OPTIMIZER_MAX_TEST_FPR
            )
            wf_failed = thresh_rep.status in ("NO_RELIABLE_THRESHOLD", "INSUFFICIENT_HISTORICAL_DATA")

            if joint_oos_failed or wf_failed:
                status_final = "REJECTED_UNRELIABLE"
                pending_approval = False
                stages.extend([
                    OptimizationStageStatus(phase=6, name="Downstream Threshold Backtesting", status="COMPLETED", detail=f"Evaluated {len(matched_events)} 6/6 setups."),
                    OptimizationStageStatus(
                        phase=7,
                        name="Walk-Forward Unseen Validation",
                        status="REJECTED_UNRELIABLE",
                        detail=(
                            f"Rejected unseen test performance: Joint OOS prec={f'{oos_prec:.1%}' if oos_prec is not None else 'N/A'}, "
                            f"Joint OOS FPR={f'{oos_fpr:.1%}' if oos_fpr is not None else 'N/A'}, WF status={thresh_rep.status}."
                        ),
                    ),
                    OptimizationStageStatus(phase=8, name="Comparison Table & Governance", status="COMPLETED", detail="Baseline retained; unsafe candidate blocked."),
                ])
                rel_note = (
                    f"Candidate configuration REJECTED on unseen out-of-sample test validation "
                    f"(OOS prec={f'{oos_prec:.1%}' if oos_prec is not None else 'N/A'} < min {settings.OPTIMIZER_MIN_TEST_PRECISION:.0%} "
                    f"or FPR={f'{oos_fpr:.1%}' if oos_fpr is not None else 'N/A'} > max {settings.OPTIMIZER_MAX_TEST_FPR:.0%}). "
                    "Current baseline parameters preserved untouched."
                )
                rec_out: Optional[LiveSqueezeParameters] = None
            else:
                if thresh_rep.recommended_threshold is not None:
                    rec_params.min_signal_strength = float(thresh_rep.recommended_threshold)
                has_changes = rec_params.model_dump() != current_params.model_dump()
                status_final = "READY_FOR_APPROVAL" if has_changes else "NO_CHANGE_NEEDED"
                pending_approval = has_changes
                rec_out = rec_params
                stages.extend([
                    OptimizationStageStatus(
                        phase=6,
                        name="Downstream Threshold Backtesting",
                        status="COMPLETED",
                        detail=f"Evaluated {len(matched_events)} post-joint 6/6 setups; best min threshold={rec_params.min_signal_strength:.0f}/100.",
                    ),
                    OptimizationStageStatus(
                        phase=7,
                        name="Walk-Forward Unseen Validation",
                        status="COMPLETED",
                        detail=(
                            f"PASSED unseen Test gate: OOS prec={oos_prec:.1%}, OOS FPR={oos_fpr:.1%}, "
                            f"Overfitting Risk={thresh_rep.walk_forward.overfitting_risk if thresh_rep.walk_forward else 'N/A'}."
                        ),
                    ),
                    OptimizationStageStatus(
                        phase=8,
                        name="Comparison Table & Governance",
                        status="COMPLETED",
                        detail=(
                            "Ready for explicit user approval (live config untouched)."
                            if pending_approval
                            else "Recommended parameters match current active configuration."
                        ),
                    ),
                ])
                rel_note = (
                    f"Verified on {len(complete_6)} complete 6/6 samples (OOS Precision {oos_prec:.1%}, "
                    f"OOS FPR {oos_fpr:.1%}). Pending explicit user approval before modifying live detector parameters."
                    if pending_approval
                    else f"Verified on {len(complete_6)} complete 6/6 samples; current configuration already optimal."
                )

            comp_rows = _build_comparison_table(
                current_params,
                rec_out,
                analyses,
                best_joint,
                thresh_rep,
                gate_block_reason=status_final if rec_out is None else None,
            )
            rep = FullOptimizationReport(
                status=status_final,
                optimization_version=OPTIMIZER_VERSION,
                optimization_timestamp=now,
                is_running=False,
                pending_user_approval=pending_approval,
                stages=stages,
                data_audit=audit,
                current_parameters=current_params,
                recommended_parameters=rec_out,
                parameter_comparison=comp_rows,
                condition_analyses=analyses,
                joint_results=joint_results,
                observable_substudy_note=None,
                weight_scheme_results=weight_results,
                threshold_report=thresh_rep,
                complete_observations_diagnostics=complete_diags,
                last_backfill_summary=backfill_info,
                reliability_note=rel_note,
            )
            self._latest_report = rep
            await self._persist_report_cache(rep)
            return rep
        finally:
            self._is_running = False

    # -----------------------------------------------------------------------
    # Explicit Approval, Config Versioning & Rollback
    # -----------------------------------------------------------------------

    async def get_config_state(self) -> FullConfigStateResponse:
        await validation_engine.load_approved_threshold()
        active_params = validation_engine.get_active_parameters_sync()
        versions: List[ConfigVersionItem] = []
        active_tag = "baseline-v1.0"

        try:
            async with async_session_factory() as session:
                res = await session.execute(
                    select(OptimizationConfigVersion).order_by(desc(OptimizationConfigVersion.id)).limit(30)
                )
                for row in res.scalars().all():
                    try:
                        parsed = LiveSqueezeParameters.model_validate_json(row.parameters_json)
                    except Exception:
                        parsed = default_squeeze_parameters()
                    if row.is_active:
                        active_tag = row.version_tag
                    bt = json.loads(row.backtest_summary_json) if row.backtest_summary_json else None
                    vs = json.loads(row.validation_summary_json) if row.validation_summary_json else None
                    versions.append(
                        ConfigVersionItem(
                            id=row.id,
                            version_tag=row.version_tag,
                            is_active=row.is_active,
                            approval_status=row.approval_status,
                            approved_by=row.approved_by,
                            parameters=parsed,
                            backtest_summary=bt,
                            validation_summary=vs,
                            rationale=row.rationale,
                            created_at=_ensure_utc(row.created_at),
                        )
                    )
        except Exception as exc:
            logger.debug("Failed to read OptimizationConfigVersion history: %s", exc)

        return FullConfigStateResponse(
            active_version_tag=active_tag,
            active_parameters=active_params,
            versions=versions,
        )

    async def approve_configuration(self, req: FullConfigApproveRequest) -> FullConfigStateResponse:
        """Persist explicit user-approved full 6-condition + weight + threshold config as a new active version."""
        await validation_engine.load_approved_threshold()
        prev_params = validation_engine.get_active_parameters_sync()
        new_params = req.parameters.model_copy(deep=True)
        w_sum = (
            new_params.weight_funding
            + new_params.weight_oi
            + new_params.weight_price
            + new_params.weight_volume
            + new_params.weight_orderbook
            + new_params.weight_short_liq
        )
        if abs(w_sum - 1.0) > 0.02:
            raise ValueError(f"Signal Strength component weights must sum to 1.00 (got {w_sum:.4f}).")

        async with async_session_factory() as session:
            cnt_res = await session.execute(select(func.count()).select_from(OptimizationConfigVersion))
            next_num = int(cnt_res.scalar() or 0) + 1
            ver_tag = f"opt-v{next_num}.0"

            prev_rows = await session.execute(
                select(OptimizationConfigVersion).where(OptimizationConfigVersion.is_active == True)  # noqa: E712
            )
            for pr in prev_rows.scalars().all():
                pr.is_active = False

            session.add(
                OptimizationConfigVersion(
                    version_tag=ver_tag,
                    is_active=True,
                    approval_status="APPROVED",
                    approved_by=req.approved_by,
                    parameters_json=new_params.model_dump_json(),
                    previous_parameters_json=prev_params.model_dump_json(),
                    backtest_summary_json=json.dumps(req.backtest_summary) if req.backtest_summary else None,
                    validation_summary_json=json.dumps(req.validation_summary) if req.validation_summary else None,
                    rationale=req.rationale or "User explicitly approved full optimized 6-condition configuration.",
                )
            )

            t_row_res = await session.execute(select(ThresholdConfigState).where(ThresholdConfigState.id == 1))
            t_row = t_row_res.scalar_one_or_none()
            if t_row is not None:
                t_row.approved_threshold = float(new_params.min_signal_strength)
                t_row.updated_by = req.approved_by
                t_row.updated_at = datetime.now(timezone.utc)
            else:
                session.add(
                    ThresholdConfigState(
                        id=1,
                        approved_threshold=float(new_params.min_signal_strength),
                        updated_by=req.approved_by,
                        optimization_status="READY",
                    )
                )

            session.add(
                ThresholdChangeHistory(
                    previous_threshold=float(prev_params.min_signal_strength),
                    new_threshold=float(new_params.min_signal_strength),
                    approved_by=req.approved_by,
                    rationale=f"[{ver_tag}] " + (req.rationale or "Approved via Parameter Optimization Center."),
                )
            )
            await session.commit()

        validation_engine.set_active_parameters_sync(new_params)
        if self._latest_report is not None:
            self._latest_report.current_parameters = new_params
            self._latest_report.pending_user_approval = False
        return await self.get_config_state()

    async def rollback_configuration(self, req: ConfigRollbackRequest) -> FullConfigStateResponse:
        """Roll back live configuration to previous or explicitly targeted OptimizationConfigVersion."""
        await validation_engine.load_approved_threshold()
        current_params = validation_engine.get_active_parameters_sync()

        async with async_session_factory() as session:
            all_res = await session.execute(
                select(OptimizationConfigVersion).order_by(desc(OptimizationConfigVersion.id))
            )
            all_rows = all_res.scalars().all()
            if not all_rows:
                raise ValueError("No configuration versions recorded to roll back.")

            active_row = next((r for r in all_rows if r.is_active), all_rows[0])
            target_params: Optional[LiveSqueezeParameters] = None
            target_label = req.target_version_tag or "previous"

            if req.target_version_tag:
                target_row = next((r for r in all_rows if r.version_tag == req.target_version_tag), None)
                if target_row is None:
                    raise ValueError(f"Configuration version '{req.target_version_tag}' not found.")
                if target_row.id == active_row.id:
                    raise ValueError(f"Configuration '{req.target_version_tag}' is already active.")
                target_params = LiveSqueezeParameters.model_validate_json(target_row.parameters_json)
            else:
                if active_row.previous_parameters_json:
                    target_params = LiveSqueezeParameters.model_validate_json(active_row.previous_parameters_json)
                else:
                    prior = next((r for r in all_rows if r.id < active_row.id), None)
                    if prior is not None:
                        target_params = LiveSqueezeParameters.model_validate_json(prior.parameters_json)
                        target_label = prior.version_tag
                if target_params is None:
                    raise ValueError("No prior configuration version available for rollback.")

            for r in all_rows:
                r.is_active = False

            next_num = len(all_rows) + 1
            rb_tag = f"rollback-v{next_num}.0"
            session.add(
                OptimizationConfigVersion(
                    version_tag=rb_tag,
                    is_active=True,
                    approval_status="ROLLED_BACK",
                    approved_by=req.approved_by,
                    parameters_json=target_params.model_dump_json(),
                    previous_parameters_json=current_params.model_dump_json(),
                    rationale=req.rationale or f"Rolled back from {active_row.version_tag} to {target_label}.",
                )
            )

            t_row_res = await session.execute(select(ThresholdConfigState).where(ThresholdConfigState.id == 1))
            t_row = t_row_res.scalar_one_or_none()
            if t_row is not None:
                t_row.approved_threshold = float(target_params.min_signal_strength)
                t_row.updated_by = req.approved_by
                t_row.updated_at = datetime.now(timezone.utc)

            session.add(
                ThresholdChangeHistory(
                    previous_threshold=float(current_params.min_signal_strength),
                    new_threshold=float(target_params.min_signal_strength),
                    approved_by=req.approved_by,
                    rationale=f"[{rb_tag}] Rollback to {target_label}: " + (req.rationale or "User requested rollback."),
                )
            )
            await session.commit()

        validation_engine.set_active_parameters_sync(target_params)
        if self._latest_report is not None:
            self._latest_report.current_parameters = target_params
        return await self.get_config_state()


_STAGE_NAMES: List[Tuple[int, str]] = [
    (1, "Codebase & Historical Audit"),
    (2, "Historical Collection & Reconstruction"),
    (3, "Individual 6-Condition Sweeps"),
    (4, "Joint 6-Condition Optimization"),
    (5, "Signal Strength Weight Optimization"),
    (6, "Downstream Threshold Backtesting"),
    (7, "Walk-Forward Unseen Validation"),
    (8, "Comparison Table & Governance"),
]


parameter_optimizer = ParameterOptimizationCoordinator()
