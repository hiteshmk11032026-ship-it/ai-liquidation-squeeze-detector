"""6-condition short-squeeze analysis with normalized Signal Strength (0-100).

Design principles:
- Every condition yields TRUE, FALSE, or UNKNOWN along with measured value,
  configured threshold, timestamp, source, and freshness.
- UNKNOWN is NEVER treated as TRUE.
- Signal Strength (0-100) uses documented fixed weights summing to 1.00, smooth
  continuous input normalization, and zero artificial inflation from missing data.
- Signal Strength measures setup quality ONLY; never predicts or guarantees squeeze.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.logging_config import get_logger
from app.schemas.schemas import (
    ConditionState,
    ConditionStatus,
    DataStatus,
    LiveSqueezeParameters,
    SignalStrengthComponent,
    SqueezeAnalysisResponse,
    SqueezeCondition,
)


def default_squeeze_parameters() -> LiveSqueezeParameters:
    return LiveSqueezeParameters(
        funding_threshold=settings.SQUEEZE_FUNDING_THRESHOLD,
        price_change_threshold_pct=settings.SQUEEZE_PRICE_CHANGE_THRESHOLD_PCT,
        price_timeframe=settings.SQUEEZE_PRICE_TIMEFRAME,
        volume_spike_threshold=settings.SQUEEZE_VOLUME_SPIKE_THRESHOLD,
        orderbook_bid_threshold=settings.SQUEEZE_ORDERBOOK_BID_THRESHOLD,
        short_liq_dominance_threshold=settings.SQUEEZE_SHORT_LIQ_DOMINANCE_THRESHOLD,
        oi_change_threshold_pct=settings.SQUEEZE_OI_CHANGE_THRESHOLD_PCT,
        oi_direction="POSITIVE",
        oi_lookback_minutes=settings.SQUEEZE_OI_LOOKBACK_MINUTES,
        weight_funding=0.22,
        weight_oi=0.20,
        weight_price=0.18,
        weight_volume=0.14,
        weight_orderbook=0.13,
        weight_short_liq=0.13,
        min_signal_strength=settings.DEFAULT_APPROVED_SQUEEZE_THRESHOLD,
    )

logger = get_logger(__name__)

# Documented Signal Strength component weights (fixed sum = 1.00; zero missing-data rescaling)
STRENGTH_WEIGHTS: Dict[str, float] = {
    "funding_crowding": 0.22,
    "oi_expansion": 0.20,
    "upward_price_momentum": 0.18,
    "volume_participation": 0.14,
    "orderbook_bid_depth": 0.13,
    "short_liquidation_dominance": 0.13,
}


def _is_finite(val: Optional[float]) -> bool:
    return val is not None and isinstance(val, (int, float)) and math.isfinite(float(val))


def _piecewise_norm(
    val: float,
    floor_val: float,
    thresh_val: float,
    ceil_val: float,
    score_at_thresh: float = 0.42,
) -> float:
    """Monotonic [0, 1] normalization anchored at the condition threshold."""
    if val <= floor_val:
        return 0.0
    if val >= ceil_val:
        return 1.0
    if val <= thresh_val:
        span = max(1e-9, thresh_val - floor_val)
        return ((val - floor_val) / span) * score_at_thresh
    span = max(1e-9, ceil_val - thresh_val)
    return score_at_thresh + ((val - thresh_val) / span) * (1.0 - score_at_thresh)


def _check_high_funding(
    avg_funding: Optional[float],
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
) -> SqueezeCondition:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_FUNDING_THRESHOLD
    thresh_disp = f"< {thresh * 100:+.4f}%"
    if is_stale or not _is_finite(avg_funding):
        return SqueezeCondition(
            name="high_negative_funding",
            status=ConditionStatus.INSUFFICIENT_DATA,
            state=ConditionState.UNKNOWN,
            met=False,
            measured_value=None,
            metric_value=None,
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description="Funding rate data unavailable or stale." if is_stale else "Funding rate data unavailable.",
        )
    val = float(avg_funding)  # type: ignore[arg-type]
    met = val < thresh
    return SqueezeCondition(
        name="high_negative_funding",
        status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
        state=ConditionState.TRUE if met else ConditionState.FALSE,
        met=met,
        measured_value=round(val, 8),
        metric_value=f"{val * 100:+.4f}%",
        threshold=thresh,
        threshold_display=thresh_disp,
        source=source,
        freshness_seconds=freshness,
        timestamp=now,
        description=(
            f"Average funding rate is {val * 100:+.4f}% (threshold {thresh_disp}) — "
            f"{'negative funding indicates crowded shorts paying longs' if met else 'funding is not significantly negative'}."
        ),
    )


def _check_rising_oi(
    oi_history: List[Dict[str, Any]],
    explicit_oi_change_pct: Optional[float],
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
    oi_direction: str = "POSITIVE",
) -> tuple[SqueezeCondition, Optional[float]]:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_OI_CHANGE_THRESHOLD_PCT
    sign_prefix = "< -" if oi_direction.upper() == "NEGATIVE" else "> +"
    thresh_disp = f"{sign_prefix}{abs(thresh):.2f}% ({settings.SQUEEZE_OI_LOOKBACK_MINUTES}m window)"

    if is_stale:
        return (
            SqueezeCondition(
                name="rising_open_interest",
                status=ConditionStatus.INSUFFICIENT_DATA,
                state=ConditionState.UNKNOWN,
                met=False,
                measured_value=None,
                metric_value=None,
                threshold=thresh,
                threshold_display=thresh_disp,
                source=source,
                freshness_seconds=freshness,
                timestamp=now,
                description="Open interest data stale.",
            ),
            None,
        )

    pct_change: Optional[float] = None
    if _is_finite(explicit_oi_change_pct):
        pct_change = float(explicit_oi_change_pct)  # type: ignore[arg-type]
    else:
        pts = [d for d in oi_history if d.get("open_interest_value") is not None or d.get("open_interest") is not None]
        if pts and all(d.get("timestamp") is not None for d in pts):
            pts = sorted(pts, key=lambda d: d["timestamp"])
        # Guard against mixed multi-exchange raw list passed without time spread
        unique_ex = {d.get("exchange") for d in pts if d.get("exchange")}
        unique_ts = {d.get("timestamp") for d in pts if d.get("timestamp")}
        has_time_series = not (len(unique_ex) > 1 and len(unique_ts) <= 1)

        if has_time_series and len(pts) >= 2:
            use_usd = all(_is_finite(d.get("open_interest_value")) for d in pts)
            vals = [float(d["open_interest_value"] if use_usd else d["open_interest"]) for d in pts]
            if vals[0] > 0:
                pct_change = ((vals[-1] - vals[0]) / vals[0]) * 100.0

    if pct_change is None or not _is_finite(pct_change):
        return (
            SqueezeCondition(
                name="rising_open_interest",
                status=ConditionStatus.INSUFFICIENT_DATA,
                state=ConditionState.UNKNOWN,
                met=False,
                measured_value=None,
                metric_value=None,
                threshold=thresh,
                threshold_display=thresh_disp,
                source=source,
                freshness_seconds=freshness,
                timestamp=now,
                description="Insufficient time-series open interest history to measure buildup.",
            ),
            None,
        )

    met = (pct_change < -abs(thresh)) if oi_direction.upper() == "NEGATIVE" else (pct_change > thresh)
    return (
        SqueezeCondition(
            name="rising_open_interest",
            status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
            state=ConditionState.TRUE if met else ConditionState.FALSE,
            met=met,
            measured_value=round(pct_change, 4),
            metric_value=f"{pct_change:+.2f}%",
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description=(
                f"Time-series OI changed {pct_change:+.2f}% (threshold {thresh_disp}) — "
                f"{'OI condition satisfied for squeeze positioning' if met else 'OI change threshold not satisfied'}."
            ),
        ),
        pct_change,
    )


def _check_price_up(
    price_change_pct: Optional[float],
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
    timeframe: Optional[str] = None,
) -> SqueezeCondition:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_PRICE_CHANGE_THRESHOLD_PCT
    tf = timeframe or settings.SQUEEZE_PRICE_TIMEFRAME
    thresh_disp = f"> +{thresh:.2f}% ({tf})"

    if is_stale or not _is_finite(price_change_pct):
        return SqueezeCondition(
            name="price_moving_up",
            status=ConditionStatus.INSUFFICIENT_DATA,
            state=ConditionState.UNKNOWN,
            met=False,
            measured_value=None,
            metric_value=None,
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description="Price change data unavailable or stale." if is_stale else "Price change data unavailable.",
        )
    val = float(price_change_pct)  # type: ignore[arg-type]
    met = val > thresh
    return SqueezeCondition(
        name="price_moving_up",
        status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
        state=ConditionState.TRUE if met else ConditionState.FALSE,
        met=met,
        measured_value=round(val, 4),
        metric_value=f"{val:+.2f}%",
        threshold=thresh,
        threshold_display=thresh_disp,
        source=source,
        freshness_seconds=freshness,
        timestamp=now,
        description=(
            f"{tf} price change is {val:+.2f}% (threshold > +{thresh:.2f}%) — "
            f"{'upward move puts short positions under pressure' if met else 'price is not pressuring shorts upward'}."
        ),
    )


def _check_short_liquidations(
    short_count: int,
    long_count: int,
    has_reported: bool,
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
) -> tuple[SqueezeCondition, Optional[float]]:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_SHORT_LIQ_DOMINANCE_THRESHOLD
    thresh_disp = f"> {thresh * 100:.0f}% shorts (min {settings.SQUEEZE_SHORT_LIQ_MIN_EVENTS} evt)"
    total = int(short_count) + int(long_count)

    if is_stale or (not has_reported and total == 0):
        return (
            SqueezeCondition(
                name="short_liquidation_dominance",
                status=ConditionStatus.INSUFFICIENT_DATA,
                state=ConditionState.UNKNOWN,
                met=False,
                measured_value=None,
                metric_value=None,
                threshold=thresh,
                threshold_display=thresh_disp,
                source=source,
                freshness_seconds=freshness,
                timestamp=now,
                description="Public liquidation feeds are unavailable or stale across reporting exchanges.",
            ),
            None,
        )
    if total < settings.SQUEEZE_SHORT_LIQ_MIN_EVENTS:
        return (
            SqueezeCondition(
                name="short_liquidation_dominance",
                status=ConditionStatus.NOT_MET,
                state=ConditionState.FALSE,
                met=False,
                measured_value=0.0,
                metric_value="0 events",
                threshold=thresh,
                threshold_display=thresh_disp,
                source=source,
                freshness_seconds=freshness,
                timestamp=now,
                description="Live liquidation stream connected, but no recent forced liquidations observed.",
            ),
            0.0,
        )
    short_pct = short_count / total
    met = short_pct > thresh
    return (
        SqueezeCondition(
            name="short_liquidation_dominance",
            status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
            state=ConditionState.TRUE if met else ConditionState.FALSE,
            met=met,
            measured_value=round(short_pct, 4),
            metric_value=f"{short_pct:.0%} shorts ({short_count}/{total})",
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description=(
                f"Short liquidations account for {short_pct:.0%} ({short_count}/{total}) of reported events "
                f"(threshold > {thresh:.0%}) — "
                f"{'shorts are being forced out' if met else 'short liquidations are not dominant'}."
            ),
        ),
        short_pct,
    )


def _check_volume_spike(
    volume: Optional[float],
    avg_volume: Optional[float],
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
) -> tuple[SqueezeCondition, Optional[float]]:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_VOLUME_SPIKE_THRESHOLD
    thresh_disp = f"> {thresh:.2f}x 24h baseline"
    if is_stale or not _is_finite(volume) or not _is_finite(avg_volume) or float(avg_volume or 0.0) <= 0:
        return (
            SqueezeCondition(
                name="volume_spike",
                status=ConditionStatus.INSUFFICIENT_DATA,
                state=ConditionState.UNKNOWN,
                met=False,
                measured_value=None,
                metric_value=None,
                threshold=thresh,
                threshold_display=thresh_disp,
                source=source,
                freshness_seconds=freshness,
                timestamp=now,
                description="Volume baseline unavailable or stale for spike comparison.",
            ),
            None,
        )
    ratio = float(volume) / float(avg_volume)  # type: ignore[arg-type]
    met = ratio > thresh
    return (
        SqueezeCondition(
            name="volume_spike",
            status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
            state=ConditionState.TRUE if met else ConditionState.FALSE,
            met=met,
            measured_value=round(ratio, 4),
            metric_value=f"{ratio:.2f}x",
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description=(
                f"Normalized volume is {ratio:.2f}x baseline (threshold > {thresh:.2f}x) — "
                f"{'elevated turnover confirms active participation' if met else 'volume remains near baseline'}."
            ),
        ),
        ratio,
    )


def _check_orderbook_pressure(
    imbalance: Optional[float],
    now: datetime,
    source: str,
    freshness: Optional[float],
    is_stale: bool,
    thresh_val: Optional[float] = None,
) -> SqueezeCondition:
    thresh = thresh_val if thresh_val is not None else settings.SQUEEZE_ORDERBOOK_BID_THRESHOLD
    thresh_disp = f"> {thresh * 100:.1f}% bid share (top {settings.SQUEEZE_ORDERBOOK_DEPTH})"
    if is_stale or not _is_finite(imbalance):
        return SqueezeCondition(
            name="orderbook_buy_pressure",
            status=ConditionStatus.INSUFFICIENT_DATA,
            state=ConditionState.UNKNOWN,
            met=False,
            measured_value=None,
            metric_value=None,
            threshold=thresh,
            threshold_display=thresh_disp,
            source=source,
            freshness_seconds=freshness,
            timestamp=now,
            description="Orderbook depth imbalance unavailable or stale.",
        )
    val = float(imbalance)  # type: ignore[arg-type]
    met = val > thresh
    return SqueezeCondition(
        name="orderbook_buy_pressure",
        status=ConditionStatus.MET if met else ConditionStatus.NOT_MET,
        state=ConditionState.TRUE if met else ConditionState.FALSE,
        met=met,
        measured_value=round(val, 4),
        metric_value=f"{val * 100:.1f}% bids",
        threshold=thresh,
        threshold_display=thresh_disp,
        source=source,
        freshness_seconds=freshness,
        timestamp=now,
        description=(
            f"Orderbook bid share is {val * 100:.1f}% (threshold > {thresh * 100:.1f}%) — "
            f"{'bid liquidity outweighs asks' if met else 'no strong bid-side dominance'}."
        ),
    )


def compute_signal_strength(
    *,
    avg_funding: Optional[float],
    oi_change_pct: Optional[float],
    price_change_pct: Optional[float],
    volume_ratio: Optional[float],
    orderbook_imbalance: Optional[float],
    short_liq_share: Optional[float],
    total_liq_count: int = 0,
    has_reported_liqs: bool = False,
    freshness_seconds: Optional[float] = None,
    data_status: DataStatus = DataStatus.LIVE,
    params: Optional[LiveSqueezeParameters] = None,
) -> tuple[float, List[SignalStrengthComponent]]:
    """
    Compute continuous normalized Signal Strength (0..100).
    - Zero artificial inflation when data is unavailable (missing components contribute 0).
    - Fixed/approved weights sum to 1.00 across 6 orthogonal structural squeeze components.
    - Never forces scores toward any target; honors market reality and data staleness.
    """
    cfg = params or default_squeeze_parameters()
    components: List[SignalStrengthComponent] = []

    w_fr = cfg.weight_funding
    if _is_finite(avg_funding):
        neg_funding = max(0.0, -float(avg_funding))  # type: ignore[arg-type]
        n_fr = _piecewise_norm(
            neg_funding,
            floor_val=0.0,
            thresh_val=max(1e-6, abs(cfg.funding_threshold)),
            ceil_val=max(0.0015, abs(cfg.funding_threshold) * 3.0),
            score_at_thresh=0.40,
        )
        avail_fr = True
        note_fr = f"funding={float(avg_funding) * 100:+.4f}%"  # type: ignore[arg-type]
    else:
        n_fr, avail_fr, note_fr = 0.0, False, "funding unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="funding_crowding",
            weight=w_fr,
            normalized_score=round(n_fr, 4),
            weighted_contribution=round(w_fr * n_fr * 100.0, 2),
            is_available=avail_fr,
            note=note_fr,
        )
    )

    w_oi = cfg.weight_oi
    if _is_finite(oi_change_pct):
        oi_mag = (
            max(0.0, -float(oi_change_pct))  # type: ignore[arg-type]
            if cfg.oi_direction.upper() == "NEGATIVE"
            else max(0.0, float(oi_change_pct))  # type: ignore[arg-type]
        )
        n_oi = _piecewise_norm(
            oi_mag,
            floor_val=0.0,
            thresh_val=max(0.25, abs(cfg.oi_change_threshold_pct)),
            ceil_val=max(12.0, abs(cfg.oi_change_threshold_pct) * 3.0),
            score_at_thresh=0.42,
        )
        avail_oi = True
        note_oi = f"oi_delta={float(oi_change_pct):+.2f}%"  # type: ignore[arg-type]
    else:
        n_oi, avail_oi, note_oi = 0.0, False, "OI change unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="oi_expansion",
            weight=w_oi,
            normalized_score=round(n_oi, 4),
            weighted_contribution=round(w_oi * n_oi * 100.0, 2),
            is_available=avail_oi,
            note=note_oi,
        )
    )

    w_px = cfg.weight_price
    if _is_finite(price_change_pct):
        n_px = _piecewise_norm(
            float(price_change_pct),  # type: ignore[arg-type]
            floor_val=0.0,
            thresh_val=max(0.25, cfg.price_change_threshold_pct),
            ceil_val=max(7.0, cfg.price_change_threshold_pct * 2.5),
            score_at_thresh=0.42,
        )
        avail_px = True
        note_px = f"price_chg={float(price_change_pct):+.2f}%"  # type: ignore[arg-type]
    else:
        n_px, avail_px, note_px = 0.0, False, "price move unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="upward_price_momentum",
            weight=w_px,
            normalized_score=round(n_px, 4),
            weighted_contribution=round(w_px * n_px * 100.0, 2),
            is_available=avail_px,
            note=note_px,
        )
    )

    w_vol = cfg.weight_volume
    if _is_finite(volume_ratio):
        n_vol = _piecewise_norm(
            float(volume_ratio),  # type: ignore[arg-type]
            floor_val=1.0,
            thresh_val=max(1.05, cfg.volume_spike_threshold),
            ceil_val=max(3.0, cfg.volume_spike_threshold * 1.8),
            score_at_thresh=0.42,
        )
        avail_vol = True
        note_vol = f"vol_ratio={float(volume_ratio):.2f}x"  # type: ignore[arg-type]
    else:
        n_vol, avail_vol, note_vol = 0.0, False, "volume baseline unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="volume_participation",
            weight=w_vol,
            normalized_score=round(n_vol, 4),
            weighted_contribution=round(w_vol * n_vol * 100.0, 2),
            is_available=avail_vol,
            note=note_vol,
        )
    )

    w_ob = cfg.weight_orderbook
    if _is_finite(orderbook_imbalance):
        n_ob = _piecewise_norm(
            float(orderbook_imbalance),  # type: ignore[arg-type]
            floor_val=0.45,
            thresh_val=max(0.46, cfg.orderbook_bid_threshold),
            ceil_val=0.82,
            score_at_thresh=0.44,
        )
        avail_ob = True
        note_ob = f"bid_share={float(orderbook_imbalance) * 100:.1f}%"  # type: ignore[arg-type]
    else:
        n_ob, avail_ob, note_ob = 0.0, False, "orderbook unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="orderbook_bid_depth",
            weight=w_ob,
            normalized_score=round(n_ob, 4),
            weighted_contribution=round(w_ob * n_ob * 100.0, 2),
            is_available=avail_ob,
            note=note_ob,
        )
    )

    w_lq = cfg.weight_short_liq
    if has_reported_liqs and total_liq_count > 0 and _is_finite(short_liq_share):
        raw_n_lq = _piecewise_norm(
            float(short_liq_share),  # type: ignore[arg-type]
            floor_val=0.50,
            thresh_val=max(0.51, cfg.short_liq_dominance_threshold),
            ceil_val=0.95,
            score_at_thresh=0.45,
        )
        sample_scale = min(1.0, total_liq_count / 3.0)
        n_lq = raw_n_lq * (0.65 + 0.35 * sample_scale)
        avail_lq = True
        note_lq = f"short_liq={float(short_liq_share):.0%} (n={total_liq_count})"  # type: ignore[arg-type]
    else:
        n_lq, avail_lq, note_lq = 0.0, False, "reported short liquidations unavailable (0 contribution)"
    components.append(
        SignalStrengthComponent(
            name="short_liquidation_dominance",
            weight=w_lq,
            normalized_score=round(n_lq, 4),
            weighted_contribution=round(w_lq * n_lq * 100.0, 2),
            is_available=avail_lq,
            note=note_lq,
        )
    )

    weight_sum = max(1e-9, w_fr + w_oi + w_px + w_vol + w_ob + w_lq)
    raw_total = sum(c.weighted_contribution for c in components) / weight_sum

    fresh_mult = 1.0
    if data_status == DataStatus.UNAVAILABLE:
        fresh_mult = 0.0
    elif data_status == DataStatus.STALE or (
        freshness_seconds is not None and freshness_seconds > settings.DATA_FRESHNESS_MAX_AGE_SECONDS
    ):
        fresh_mult = 0.5
    elif data_status == DataStatus.DELAYED:
        fresh_mult = 0.85

    final_strength = round(max(0.0, min(100.0, raw_total * fresh_mult)), 2)
    return final_strength, components


def analyze_squeeze(
    market_data: Dict[str, Any],
    approved_threshold: Optional[float] = None,
    params: Optional[LiveSqueezeParameters] = None,
) -> SqueezeAnalysisResponse:
    """
    Evaluate 6 structural short-squeeze conditions and normalized Signal Strength.
    Note: Real-time confirmation requires ALL 6 TRUE + Signal Strength >= approved threshold
    + valid fresh data + non-duplicate active event (enforced by validation engine).
    """
    cfg = params or default_squeeze_parameters()
    now = datetime.now(timezone.utc)
    symbol = str(market_data.get("symbol", "UNKNOWN")).upper()
    threshold = float(
        approved_threshold
        if approved_threshold is not None
        else cfg.min_signal_strength
    )
    freshness: Optional[float] = market_data.get("data_freshness_seconds")
    raw_status = market_data.get("data_status")
    is_stale = bool(
        raw_status in (DataStatus.STALE, DataStatus.STALE.value, "STALE")
        or (freshness is not None and freshness > settings.DATA_FRESHNESS_MAX_AGE_SECONDS)
    )
    sources_map: Dict[str, str] = market_data.get("sources") or {}
    default_source = str(market_data.get("data_source", market_data.get("exchange", "aggregated")))

    price_chg_val = (
        market_data.get("price_change_pct_1h")
        if cfg.price_timeframe == "1h" and market_data.get("price_change_pct_1h") is not None
        else market_data.get("price_change_pct_24h")
    )

    cond_funding = _check_high_funding(
        market_data.get("avg_funding_rate"),
        now,
        sources_map.get("funding", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.funding_threshold,
    )
    cond_oi, oi_change_pct = _check_rising_oi(
        market_data.get("oi_history", []),
        market_data.get("oi_change_pct"),
        now,
        sources_map.get("open_interest", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.oi_change_threshold_pct,
        oi_direction=cfg.oi_direction,
    )
    cond_price = _check_price_up(
        price_chg_val,
        now,
        sources_map.get("price", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.price_change_threshold_pct,
        timeframe=cfg.price_timeframe,
    )
    short_cnt = int(market_data.get("short_liquidation_count", 0) or 0)
    long_cnt = int(market_data.get("long_liquidation_count", 0) or 0)
    has_rep = bool(market_data.get("has_reported_liquidations", False))
    cond_liq, short_liq_share = _check_short_liquidations(
        short_cnt,
        long_cnt,
        has_rep,
        now,
        sources_map.get("liquidations", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.short_liq_dominance_threshold,
    )
    cond_vol, vol_ratio = _check_volume_spike(
        market_data.get("volume_24h"),
        market_data.get("avg_volume"),
        now,
        sources_map.get("volume", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.volume_spike_threshold,
    )
    cond_ob = _check_orderbook_pressure(
        market_data.get("orderbook_imbalance"),
        now,
        sources_map.get("orderbook", default_source),
        freshness,
        is_stale,
        thresh_val=cfg.orderbook_bid_threshold,
    )

    conditions: List[SqueezeCondition] = [
        cond_funding,
        cond_oi,
        cond_price,
        cond_liq,
        cond_vol,
        cond_ob,
    ]

    supporting_evidence = [c.description for c in conditions if c.state == ConditionState.TRUE]
    contradicting_evidence = [c.description for c in conditions if c.state == ConditionState.FALSE]
    unknown_conds = [c for c in conditions if c.state == ConditionState.UNKNOWN]

    met_count = len(supporting_evidence)
    evaluated_count = len(conditions) - len(unknown_conds)

    if evaluated_count == 0 or raw_status in (DataStatus.UNAVAILABLE, DataStatus.UNAVAILABLE.value):
        data_status = DataStatus.UNAVAILABLE
    elif is_stale:
        data_status = DataStatus.STALE
    elif freshness is not None and freshness > settings.COLLECTION_INTERVAL_SECONDS * 2.5:
        data_status = DataStatus.DELAYED
    else:
        data_status = DataStatus.LIVE

    strength, breakdown = compute_signal_strength(
        avg_funding=market_data.get("avg_funding_rate") if not is_stale else None,
        oi_change_pct=oi_change_pct,
        price_change_pct=price_chg_val if not is_stale else None,
        volume_ratio=vol_ratio,
        orderbook_imbalance=market_data.get("orderbook_imbalance") if not is_stale else None,
        short_liq_share=short_liq_share,
        total_liq_count=short_cnt + long_cnt,
        has_reported_liqs=has_rep and not is_stale,
        freshness_seconds=freshness,
        data_status=data_status,
        params=cfg,
    )

    net_score = market_data.get("net_score")
    conflicting_risk: Optional[str] = None
    if net_score is not None and float(net_score) < 0:
        conflicting_risk = (
            f"Contextual divergence: Net Score is {float(net_score):+.1f} (selling/bearish bias) "
            "even as squeeze structure is evaluated; inspect orderflow before acting."
        )

    all_six_true = met_count == 6 and len(unknown_conds) == 0
    squeeze_confirmed_gate = (
        all_six_true
        and strength >= threshold
        and data_status in (DataStatus.LIVE, DataStatus.DELAYED)
    )
    has_potential = met_count >= 3

    if evaluated_count == 0:
        assessment = "INSUFFICIENT DATA"
        explanation = f"Insufficient market inputs for {symbol} to assess short-squeeze conditions."
    elif is_stale:
        assessment = "STALE DATA — REJECTED"
        explanation = (
            f"Market data age ({freshness:.0f}s) exceeds freshness limit; confirmation disabled."
            if freshness
            else "Stale market data."
        )
    elif squeeze_confirmed_gate:
        assessment = "CONFIRMED SQUEEZE SETUP"
        explanation = (
            f"6 of 6 mandatory short-squeeze conditions TRUE with Signal Strength {strength:.1f}/100 "
            f"(>= {threshold:.0f} approved threshold). Potential setup only — NOT a price prediction."
        )
    elif met_count == 0:
        assessment = "LOW / NO SQUEEZE POTENTIAL"
        explanation = (
            f"0 of 6 short-squeeze conditions TRUE ({len(unknown_conds)} unknown). "
            f"Signal Strength {strength:.1f}/100 (requires 6/6 AND >= {threshold:.0f} to confirm)."
        )
    elif met_count < 6:
        assessment = "MONITORING / PARTIAL SETUP" if met_count < 3 else "DEVELOPING (UNCONFIRMED)"
        explanation = (
            f"{met_count} of 6 mandatory conditions TRUE ({len(unknown_conds)} unknown). "
            f"Signal Strength {strength:.1f}/100 — rejected for confirmation until ALL 6/6 are TRUE and >= {threshold:.0f}."
        )
    else:
        assessment = "6/6 BELOW THRESHOLD"
        explanation = (
            f"6 of 6 conditions TRUE, but Signal Strength {strength:.1f}/100 is below the "
            f"approved threshold ({threshold:.0f}/100). Potential setup logged for historical backtesting only."
        )

    return SqueezeAnalysisResponse(
        symbol=symbol,
        squeeze_potential=has_potential,
        squeeze_confirmed=squeeze_confirmed_gate,
        conditions_met=met_count,
        conditions_total=len(conditions),
        strength=strength,
        approved_threshold=threshold,
        net_score=float(net_score) if net_score is not None else None,
        conflicting_net_score_risk=conflicting_risk,
        strength_breakdown=breakdown,
        conditions=conditions,
        supporting_evidence=supporting_evidence,
        contradicting_evidence=contradicting_evidence,
        assessment=assessment,
        explanation=explanation,
        data_freshness_seconds=freshness,
        timestamp=now,
        data_status=data_status,
    )
