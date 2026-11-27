"""Rule-based AI assistant that answers questions strictly from live/cached/DB market data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.analytics.pressure import analyze_pressure
from app.analytics.squeeze import analyze_squeeze
from app.analytics.validation import validation_engine
from app.collectors.market_collector import market_collector
from app.core.logging_config import get_logger
from app.schemas.schemas import AIExplainResponse, DataStatus

logger = get_logger(__name__)


async def explain_market(
    question: str,
    symbol: str = "BTCUSDT",
    exchange: Optional[str] = None,
) -> AIExplainResponse:
    """
    Generate a deterministic, zero-cost, data-grounded explanation from actual
    cached/live market metrics. Never fabricates prices or predictions.
    Explicitly cites unavailable or missing data sources.
    """
    sym = symbol.upper()
    agg = market_collector.build_aggregated_market_data(sym, exchange=exchange)
    pressure = analyze_pressure(agg)
    approved_thresh = await validation_engine.load_approved_threshold()
    active_params = validation_engine.get_active_parameters_sync()
    agg["net_score"] = pressure.net_score
    squeeze = analyze_squeeze(agg, approved_threshold=approved_thresh, params=active_params)
    val = validation_engine.preview_validation(agg, approved_threshold=approved_thresh, params=active_params)
    records = market_collector.get_cached_symbol(sym, exchange=exchange)
    unavailable_liqs = market_collector.get_unavailable_liquidation_feeds(sym)

    sources: List[str] = []
    missing_data: List[str] = []

    reporting_exchanges = [
        name
        for key, rec in records.items()
        if (name := rec.get("exchange")) and rec.get("ticker") is not None
    ]
    if reporting_exchanges:
        sources.append(f"Live tickers: {', '.join(sorted(set(reporting_exchanges)))}")
    else:
        missing_data.append("Live ticker feeds (no exchanges currently reporting)")

    if agg.get("avg_funding_rate") is not None:
        sources.append("Perpetual funding rates")
    else:
        missing_data.append("Funding rate data")

    if agg.get("oi_history"):
        sources.append("Open interest snapshots")
    else:
        missing_data.append("Open interest data")

    if agg.get("orderbook_imbalance") is not None:
        sources.append("Orderbook depth imbalance")
    else:
        missing_data.append("Orderbook depth")

    for u in unavailable_liqs:
        missing_data.append(f"{u.exchange} liquidations ({u.reason})")

    q_lower = question.lower()
    price_str = f"${agg['price']:,.2f}" if agg.get("price") else "UNAVAILABLE"
    pct_str = (
        f"{agg['price_change_pct_24h']:+.2f}%"
        if agg.get("price_change_pct_24h") is not None
        else "UNAVAILABLE"
    )
    funding_str = (
        f"{agg['avg_funding_rate'] * 100:+.4f}%"
        if agg.get("avg_funding_rate") is not None
        else "UNAVAILABLE"
    )

    sections: List[str] = []

    if pressure.data_status == DataStatus.UNAVAILABLE:
        return AIExplainResponse(
            question=question,
            symbol=sym,
            answer=(
                f"Live market data for {sym} is currently UNAVAILABLE from all configured exchanges. "
                "Cannot provide a data-grounded assessment until at least one exchange reports."
            ),
            sources=sources,
            missing_data=missing_data,
            confidence=0.0,
            timestamp=datetime.now(timezone.utc),
            data_status=DataStatus.UNAVAILABLE,
        )

    # Route explanation emphasis based on question intent
    if any(k in q_lower for k in ("squeeze", "short", "shorts", "threshold", "validat", "confirm")):
        sections.append(
            f"**Short-Squeeze Validation ({sym})**: Decision **{val.decision}** ({val.reason_code}) | "
            f"Conditions {val.conditions_passed}/6 TRUE | Signal Strength **{val.signal_strength:.1f}/100** "
            f"(Approved Threshold: {val.approved_threshold:.0f}/100) | LONG Entry: {val.long_entry.status}."
        )
        if squeeze.supporting_evidence:
            sections.append("Supporting: " + "; ".join(squeeze.supporting_evidence))
        if squeeze.contradicting_evidence:
            sections.append("Contradicting: " + "; ".join(squeeze.contradicting_evidence))
        if val.conflicting_net_score_risk:
            sections.append(val.conflicting_net_score_risk)
    elif any(k in q_lower for k in ("liquidation", "liquidated", "liq", "zone")):
        zones = market_collector.estimate_liquidation_zones(sym)
        sections.append(
            f"**Liquidation Context ({sym} @ {price_str})**: "
            f"Reported long liqs=${agg['long_liquidations_usd']:,.0f}, "
            f"short liqs=${agg['short_liquidations_usd']:,.0f}."
        )
        if zones:
            sample = ", ".join(
                f"{z.leverage_tier} {z.side} ~${z.estimated_price:,.0f}" for z in zones[:4]
            )
            sections.append(f"Estimated leverage zones (ESTIMATED, not guaranteed): {sample}.")
    elif any(k in q_lower for k in ("funding", "oi", "open interest")):
        oi_chg = agg.get("oi_change_pct")
        oi_chg_str = f"{oi_chg:+.2f}%" if oi_chg is not None else "INSUFFICIENT_HISTORY"
        sections.append(
            f"**Derivatives Positioning ({sym})**: Price {price_str} ({pct_str} 24h), "
            f"Avg Funding {funding_str}, Time-Series OI Change ({agg['sources'].get('open_interest')}): {oi_chg_str}."
        )
    else:
        # General pressure / market summary
        sections.append(
            f"**Market & Pressure Summary ({sym})**: Current price {price_str} ({pct_str} 24h). "
            f"Direction: **{pressure.direction}** (Buying {pressure.buying_score:.1f} vs "
            f"Selling {pressure.selling_score:.1f}, Net Score {pressure.net_score:+.1f}, confidence {pressure.confidence:.0%})."
        )
        sections.append(pressure.explanation)
        sections.append(
            f"Squeeze validation: {val.decision} ({val.conditions_passed}/6 TRUE, strength {val.signal_strength:.1f}/{val.approved_threshold:.0f}, reason {val.reason_code})."
        )

    if missing_data:
        sections.append(f"**Data Gaps**: {'; '.join(missing_data)}.")

    sections.append(
        "*Note: Observations reflect current measured market conditions only — not predictions or financial advice.*"
    )

    return AIExplainResponse(
        question=question,
        symbol=sym,
        answer="\n\n".join(sections),
        sources=sources,
        missing_data=missing_data,
        confidence=pressure.confidence,
        timestamp=datetime.now(timezone.utc),
        data_status=pressure.data_status,
    )
