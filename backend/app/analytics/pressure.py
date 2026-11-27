"""Weighted buying/selling pressure analysis across 7 market microstructure indicators."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.core.logging_config import get_logger
from app.schemas.schemas import (
    DataStatus,
    PressureAnalysisResponse,
    PressureDirection,
    PressureIndicator,
)

logger = get_logger(__name__)

INDICATOR_WEIGHTS: Dict[str, float] = {
    "multi_window_momentum": 0.18,
    "taker_buy_sell_flow": 0.20,
    "orderbook_imbalance": 0.17,
    "oi_price_context": 0.15,
    "funding_rate": 0.12,
    "liquidation_activity": 0.10,
    "volatility_regime": 0.08,
}


def _direction_label(score: float) -> str:
    if score >= 56.0:
        return PressureDirection.BUYING_HIGHER.value
    if score <= 44.0:
        return PressureDirection.SELLING_HIGHER.value
    return PressureDirection.NEUTRAL_MIXED.value


def _score_multi_window_momentum(
    klines_15m: List[Dict[str, Any]],
    klines_1h: List[Dict[str, Any]],
    price_change_24h: Optional[float],
) -> Tuple[float, str, str, DataStatus]:
    """Evaluate 15m, 1h, and 24h momentum together."""
    changes: List[Tuple[str, float, float]] = []  # (label, pct, weight)

    if len(klines_15m) >= 2:
        c0 = klines_15m[-2].get("close")
        c1 = klines_15m[-1].get("close")
        if c0 and c1 and c0 > 0:
            changes.append(("15m", ((c1 - c0) / c0) * 100.0, 0.45))

    if len(klines_1h) >= 2:
        c0 = klines_1h[-2].get("close")
        c1 = klines_1h[-1].get("close")
        if c0 and c1 and c0 > 0:
            changes.append(("1h", ((c1 - c0) / c0) * 100.0, 0.35))

    if price_change_24h is not None:
        changes.append(("24h", float(price_change_24h), 0.20))

    if not changes:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE

    weighted_pct = sum(pct * w for _, pct, w in changes) / sum(w for _, _, w in changes)
    score = max(5.0, min(95.0, 50.0 + weighted_pct * 6.0))
    raw = ", ".join(f"{lbl}={pct:+.2f}%" for lbl, pct, _ in changes)
    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE


def _score_taker_flow(
    taker_ratio: Optional[float],
    klines_15m: List[Dict[str, Any]],
) -> Tuple[float, str, str, DataStatus]:
    """Evaluate aggressive taker buy vs sell flow."""
    ratio = taker_ratio
    if ratio is None and klines_15m:
        recent = klines_15m[-4:]
        buy_sum = sum(c.get("taker_buy_volume") or 0.0 for c in recent)
        sell_sum = sum(c.get("taker_sell_volume") or 0.0 for c in recent)
        if sell_sum > 0:
            ratio = buy_sum / sell_sum

    if ratio is None or ratio <= 0:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE

    # ratio == 1.0 -> balanced (50); > 1.25 -> strong buying; < 0.80 -> strong selling
    score = max(5.0, min(95.0, 50.0 + (ratio - 1.0) * 80.0))
    raw = f"buy/sell ratio={ratio:.3f}"
    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE


def _score_orderbook(imbalance_ratio: Optional[float]) -> Tuple[float, str, str, DataStatus]:
    """Score based on orderbook bid/ask depth imbalance (0..1, 0.5=balanced)."""
    if imbalance_ratio is None:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE
    score = max(5.0, min(95.0, imbalance_ratio * 100.0))
    raw = f"bid share={imbalance_ratio * 100:.1f}%"
    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE


def _score_oi_price_context(
    oi_history: List[Dict[str, Any]],
    price_change_pct: Optional[float],
) -> Tuple[float, str, str, DataStatus, str]:
    """
    Interpret OI change alongside price direction:
    - Rising OI + Rising Price -> new long positioning / bullish build (buying pressure)
    - Rising OI + Falling Price -> new short positioning / bearish build (selling pressure)
    - Falling OI + Rising Price -> short covering
    - Falling OI + Falling Price -> long capitulation / deleveraging
    """
    values = [d.get("open_interest") for d in oi_history if d.get("open_interest") is not None]
    if len(values) < 2 or price_change_pct is None or values[0] == 0:
        return (
            50.0,
            "insufficient OI history",
            PressureDirection.NEUTRAL_MIXED.value,
            DataStatus.UNAVAILABLE if not values else DataStatus.DELAYED,
            "OI change with price context unavailable.",
        )

    oi_pct = ((values[-1] - values[0]) / values[0]) * 100.0
    raw = f"OI {oi_pct:+.2f}% / Price {price_change_pct:+.2f}%"

    if oi_pct > 0.5 and price_change_pct > 0.5:
        score = min(88.0, 58.0 + min(20.0, oi_pct * 2.0 + price_change_pct * 1.5))
        note = "Rising OI with rising price suggests fresh long build-up."
    elif oi_pct > 0.5 and price_change_pct < -0.5:
        score = max(12.0, 42.0 - min(20.0, oi_pct * 2.0 + abs(price_change_pct) * 1.5))
        note = "Rising OI with falling price suggests aggressive short build-up."
    elif oi_pct < -0.5 and price_change_pct > 0.5:
        score = 62.0
        note = "Falling OI with rising price suggests short covering rather than fresh longs."
    elif oi_pct < -0.5 and price_change_pct < -0.5:
        score = 38.0
        note = "Falling OI with falling price suggests long deleveraging."
    else:
        score = 50.0
        note = "OI and price are largely range-bound."

    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE, note


def _score_funding_rate(avg_funding: Optional[float]) -> Tuple[float, str, str, DataStatus]:
    if avg_funding is None:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE
    # Positive funding indicates net long demand; extreme negative indicates heavy short crowding
    score = max(10.0, min(90.0, 50.0 + avg_funding * 25000.0))
    raw = f"{avg_funding * 100:+.4f}%"
    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE


def _score_liquidations(
    long_usd: float,
    short_usd: float,
    has_reported_liqs: bool,
) -> Tuple[float, str, str, DataStatus]:
    total = long_usd + short_usd
    if not has_reported_liqs and total == 0:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE
    if total == 0:
        return 50.0, "$0 reported", PressureDirection.NEUTRAL_MIXED.value, DataStatus.EXCHANGE_REPORTED

    short_share = short_usd / total
    score = max(10.0, min(90.0, short_share * 100.0))
    raw = f"shorts=${short_usd:,.0f} vs longs=${long_usd:,.0f}"
    return round(score, 2), raw, _direction_label(score), DataStatus.EXCHANGE_REPORTED


def _score_volatility(
    high_24h: Optional[float],
    low_24h: Optional[float],
    price: Optional[float],
    price_change_pct: Optional[float],
) -> Tuple[float, str, str, DataStatus]:
    if not high_24h or not low_24h or not price or price <= 0:
        return 50.0, "unavailable", PressureDirection.NEUTRAL_MIXED.value, DataStatus.UNAVAILABLE
    range_pct = ((high_24h - low_24h) / price) * 100.0
    # Volatility amplifies directional conviction modestly or signals caution if extreme
    bias = 0.0
    if price_change_pct is not None and range_pct > 0:
        bias = max(-15.0, min(15.0, price_change_pct * 2.0))
    score = max(20.0, min(80.0, 50.0 + bias))
    raw = f"24h range={range_pct:.2f}%"
    return round(score, 2), raw, _direction_label(score), DataStatus.LIVE


def analyze_pressure(market_data: Dict[str, Any]) -> PressureAnalysisResponse:
    """
    Analyze buying vs selling pressure using 7 weighted indicators.
    Forces NEUTRAL / MIXED CONDITIONS when active indicators strongly disagree.
    """
    symbol = market_data.get("symbol", "UNKNOWN")
    exchange = market_data.get("exchange", "aggregated")

    klines_15m = market_data.get("klines_15m", [])
    klines_1h = market_data.get("klines_1h", [])
    pct_24h = market_data.get("price_change_pct_24h")

    s_mom, r_mom, d_mom, st_mom = _score_multi_window_momentum(klines_15m, klines_1h, pct_24h)
    s_tkr, r_tkr, d_tkr, st_tkr = _score_taker_flow(market_data.get("taker_buy_sell_ratio"), klines_15m)
    s_ob, r_ob, d_ob, st_ob = _score_orderbook(market_data.get("orderbook_imbalance"))
    s_oi, r_oi, d_oi, st_oi, oi_note = _score_oi_price_context(
        market_data.get("oi_history", []), pct_24h
    )
    s_fr, r_fr, d_fr, st_fr = _score_funding_rate(market_data.get("avg_funding_rate"))
    s_lq, r_lq, d_lq, st_lq = _score_liquidations(
        market_data.get("long_liquidations_usd", 0.0),
        market_data.get("short_liquidations_usd", 0.0),
        bool(market_data.get("has_reported_liquidations", False)),
    )
    s_vol, r_vol, d_vol, st_vol = _score_volatility(
        market_data.get("high_24h"),
        market_data.get("low_24h"),
        market_data.get("price"),
        pct_24h,
    )

    raw_specs = [
        ("multi_window_momentum", s_mom, r_mom, d_mom, st_mom),
        ("taker_buy_sell_flow", s_tkr, r_tkr, d_tkr, st_tkr),
        ("orderbook_imbalance", s_ob, r_ob, d_ob, st_ob),
        ("oi_price_context", s_oi, r_oi, d_oi, st_oi),
        ("funding_rate", s_fr, r_fr, d_fr, st_fr),
        ("liquidation_activity", s_lq, r_lq, d_lq, st_lq),
        ("volatility_regime", s_vol, r_vol, d_vol, st_vol),
    ]

    indicators: List[PressureIndicator] = []
    indicators_detail: Dict[str, Any] = {}
    available_weights = 0.0
    weighted_sum = 0.0

    for name, score_val, raw_metric, sig, status in raw_specs:
        w = INDICATOR_WEIGHTS[name]
        # Only count weights from indicators that actually have data if available; fallback to full if none
        contribution = round((score_val - 50.0) * w, 3)
        ind = PressureIndicator(
            name=name,
            raw_metric=raw_metric,
            value=score_val,
            score=score_val,
            weight=w,
            contribution=contribution,
            signal=sig,
            status=status,
        )
        indicators.append(ind)
        indicators_detail[name] = ind.model_dump()
        if status != DataStatus.UNAVAILABLE:
            available_weights += w
            weighted_sum += score_val * w

    if available_weights > 0:
        buying_score = round(weighted_sum / available_weights, 2)
    else:
        buying_score = 50.0
    buying_score = max(0.0, min(100.0, buying_score))
    selling_score = round(100.0 - buying_score, 2)
    net_score = round(buying_score - selling_score, 2)

    # Disagreement check across available directional indicators
    active_dirs = [
        ind.signal
        for ind in indicators
        if ind.status != DataStatus.UNAVAILABLE
        and ind.signal != PressureDirection.NEUTRAL_MIXED.value
    ]
    buy_votes = sum(1 for d in active_dirs if d == PressureDirection.BUYING_HIGHER.value)
    sell_votes = sum(1 for d in active_dirs if d == PressureDirection.SELLING_HIGHER.value)
    total_votes = buy_votes + sell_votes

    agreement = (max(buy_votes, sell_votes) / total_votes) if total_votes > 0 else 0.0
    strength = round(abs(buying_score - 50.0) * 2.0, 2)

    core_live = any(
        ind.status != DataStatus.UNAVAILABLE
        for ind in indicators
        if ind.name != "liquidation_activity"
    )

    if available_weights == 0 or not core_live:
        direction = PressureDirection.NEUTRAL_MIXED.value
        confidence = 0.0
        explanation = f"No live market inputs available for {symbol}; defaulting to neutral."
        data_status = DataStatus.UNAVAILABLE
    elif total_votes >= 2 and agreement < 0.6:
        # Force NEUTRAL when indicators disagree strongly
        direction = PressureDirection.NEUTRAL_MIXED.value
        confidence = round(agreement * 0.5, 3)
        explanation = (
            f"Indicators disagree ({buy_votes} bullish vs {sell_votes} bearish). "
            f"Forcing {direction}. {oi_note}"
        )
        data_status = DataStatus.LIVE
    elif buying_score >= 56.0:
        direction = PressureDirection.BUYING_HIGHER.value
        confidence = round(min(1.0, (buying_score - 50.0) / 35.0 * max(0.5, agreement)), 3)
        explanation = (
            f"Buying pressure leads ({buying_score:.1f} vs {selling_score:.1f}) with "
            f"{buy_votes}/{max(1, total_votes)} directional indicators aligned. {oi_note}"
        )
        data_status = DataStatus.LIVE
    elif buying_score <= 44.0:
        direction = PressureDirection.SELLING_HIGHER.value
        confidence = round(min(1.0, (50.0 - buying_score) / 35.0 * max(0.5, agreement)), 3)
        explanation = (
            f"Selling pressure leads ({selling_score:.1f} vs {buying_score:.1f}) with "
            f"{sell_votes}/{max(1, total_votes)} directional indicators aligned. {oi_note}"
        )
        data_status = DataStatus.LIVE
    else:
        direction = PressureDirection.NEUTRAL_MIXED.value
        confidence = round(0.35 * max(0.3, agreement), 3)
        explanation = (
            f"Market flow is balanced (buying {buying_score:.1f} / selling {selling_score:.1f}). {oi_note}"
        )
        data_status = DataStatus.LIVE

    return PressureAnalysisResponse(
        symbol=symbol,
        exchange=exchange,
        buying_score=buying_score,
        selling_score=selling_score,
        score=buying_score,
        net_score=net_score,
        direction=direction,
        strength=strength,
        indicators=indicators,
        indicators_detail=indicators_detail,
        confidence=confidence,
        explanation=explanation,
        timestamp=datetime.now(timezone.utc),
        data_status=data_status,
    )
