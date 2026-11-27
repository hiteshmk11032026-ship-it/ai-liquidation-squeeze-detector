"""Signal generation, lifecycle resolution, deduplication, and historical queries."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, or_, select

from app.analytics.pressure import analyze_pressure
from app.analytics.validation import validation_engine
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import Signal
from app.schemas.schemas import DataStatus, PressureDirection, SignalResponse

logger = get_logger(__name__)

# Track last emitted scores/directions for deduplication
_last_state: Dict[str, Tuple[float, str]] = {}
DEDUP_THRESHOLD = 15.0  # Emit when score shifts >15 pts OR direction flips


def _row_to_schema(row: Signal) -> SignalResponse:
    indicators = None
    if row.indicators:
        try:
            indicators = json.loads(row.indicators)
        except json.JSONDecodeError:
            indicators = None

    dq = DataStatus.LIVE
    try:
        dq = DataStatus(row.data_quality)
    except ValueError:
        pass

    return SignalResponse(
        id=row.id,
        symbol=row.symbol,
        exchange=row.exchange,
        timestamp=row.timestamp,
        signal_type=row.signal_type,
        direction=row.direction,
        previous_direction=row.previous_direction,
        strength=row.strength,
        score=row.score,
        indicators=indicators,
        explanation=row.explanation,
        data_quality=dq,
        data_status=dq,
        resolved_at=row.resolved_at,
        resolution_note=row.resolution_note,
        duration_seconds=row.duration_seconds,
        event_id=row.event_id,
        approved_threshold=row.approved_threshold,
        lifecycle_status=row.lifecycle_status,
        long_entry_status=row.long_entry_status,
        invalidation_reason=row.invalidation_reason,
    )


async def generate_signals(
    symbol: str, market_data: Dict[str, Any]
) -> List[SignalResponse]:
    """
    Generate pressure signals and run Centralized Validation Engine for Short Squeeze setups.
    - Weak/rejected Squeeze candidates (7/100, 16/100, < threshold, < 6/6) are NEVER written
      to Recent Signal History; they go to separated rejected diagnostics audit logs.
    - Only fully CONFIRMED 6/6 qualifying Short Squeeze events enter Signal History.
    """
    exchange = market_data.get("exchange", "aggregated")
    emitted: List[SignalResponse] = []

    # 1. Pressure Signal (directional regime shifts; suppress low-strength NEUTRAL churn)
    pressure = analyze_pressure(market_data)
    p_key = f"PRESSURE:{symbol}:{exchange}"
    prev_p = _last_state.get(p_key)

    is_significant_shift = (
        prev_p is None
        or pressure.direction != prev_p[1]
        or (
            abs(pressure.score - prev_p[0]) > DEDUP_THRESHOLD
            and pressure.direction != PressureDirection.NEUTRAL_MIXED.value
        )
    )

    if is_significant_shift and pressure.data_status != DataStatus.UNAVAILABLE:
        prev_dir = prev_p[1] if prev_p else None
        _last_state[p_key] = (pressure.score, pressure.direction)
        sig = SignalResponse(
            symbol=symbol,
            exchange=exchange,
            timestamp=datetime.now(timezone.utc),
            signal_type="PRESSURE",
            direction=pressure.direction,
            previous_direction=prev_dir,
            strength=pressure.strength,
            score=pressure.score,
            indicators=pressure.indicators_detail,
            explanation=pressure.explanation,
            data_quality=pressure.data_status,
            data_status=pressure.data_status,
        )
        saved = await _persist_and_resolve(sig)
        emitted.append(saved or sig)

    # 2. Centralized Squeeze Validation Gate (all 6/6 TRUE + Strength >= threshold + Fresh + Dedup)
    val_res = await validation_engine.evaluate_and_persist(market_data)
    if val_res.decision == "CONFIRMED" and val_res.active_event_id:
        emitted.append(
            SignalResponse(
                symbol=symbol,
                exchange=exchange,
                timestamp=val_res.timestamp or datetime.now(timezone.utc),
                signal_type="SQUEEZE",
                direction="SHORT SQUEEZE CONFIRMED",
                previous_direction=None,
                strength=val_res.signal_strength,
                score=val_res.net_score,
                indicators={c.name: c.model_dump(mode="json") for c in val_res.conditions},
                explanation=val_res.explanation,
                data_quality=val_res.data_status,
                data_status=val_res.data_status,
                event_id=val_res.active_event_id,
                approved_threshold=val_res.approved_threshold,
                lifecycle_status=val_res.lifecycle_status.value,
                long_entry_status=val_res.long_entry.status,
            )
        )

    return emitted


async def _persist_and_resolve(signal: SignalResponse) -> Optional[SignalResponse]:
    """Resolve prior open signal of same symbol/type/exchange if direction changed, then insert new signal."""
    now = signal.timestamp or datetime.now(timezone.utc)
    try:
        async with async_session_factory() as session:
            async with session.begin():
                # Look up latest unresolved signal of same (symbol, signal_type, exchange)
                stmt = (
                    select(Signal)
                    .where(
                        Signal.symbol == signal.symbol,
                        Signal.signal_type == signal.signal_type,
                        Signal.exchange == signal.exchange,
                        Signal.resolved_at.is_(None),
                    )
                    .order_by(desc(Signal.timestamp))
                    .limit(1)
                )
                res = await session.execute(stmt)
                prev_row = res.scalar_one_or_none()
                prev_dir = signal.previous_direction

                if prev_row is not None and prev_row.direction != signal.direction:
                    prev_ts = prev_row.timestamp
                    if prev_ts.tzinfo is None:
                        prev_ts = prev_ts.replace(tzinfo=timezone.utc)
                    duration = max(0.0, (now - prev_ts).total_seconds())
                    prev_row.resolved_at = now
                    prev_row.duration_seconds = round(duration, 2)
                    prev_row.resolution_note = (
                        f"Transitioned from {prev_row.direction} to {signal.direction}"
                    )
                    prev_dir = prev_row.direction

                db_signal = Signal(
                    symbol=signal.symbol,
                    exchange=signal.exchange,
                    timestamp=now,
                    signal_type=signal.signal_type,
                    direction=signal.direction,
                    previous_direction=prev_dir,
                    strength=signal.strength,
                    score=signal.score,
                    indicators=json.dumps(signal.indicators) if signal.indicators else None,
                    explanation=signal.explanation,
                    data_quality=signal.data_quality.value
                    if isinstance(signal.data_quality, DataStatus)
                    else str(signal.data_quality),
                )
                session.add(db_signal)
                await session.flush()
                return _row_to_schema(db_signal)
    except Exception as exc:
        logger.error("Failed to persist signal for %s: %s", signal.symbol, exc)
        return None


async def get_signal_history(
    symbol: Optional[str] = None,
    signal_type: Optional[str] = None,
    exchange: Optional[str] = None,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    page: int = 1,
    size: int = 50,
) -> Tuple[List[SignalResponse], int, int]:
    """Query historical signals with filtering and pagination."""
    page = max(1, page)
    size = max(1, min(200, size))
    offset = (page - 1) * size

    async with async_session_factory() as session:
        # Exclude legacy unconfirmed SQUEEZE noise rows; only confirmed Squeeze events (with event_id) appear
        stmt = select(Signal).where(
            or_(Signal.signal_type != "SQUEEZE", Signal.event_id.is_not(None))
        )
        if symbol:
            stmt = stmt.where(Signal.symbol == symbol.upper())
        if signal_type:
            stmt = stmt.where(Signal.signal_type == signal_type.upper())
        if exchange:
            stmt = stmt.where(Signal.exchange == exchange.lower())
        if start:
            start_utc = start.astimezone(timezone.utc) if start.tzinfo else start.replace(tzinfo=timezone.utc)
            stmt = stmt.where(Signal.timestamp >= start_utc)
        if end:
            end_utc = end.astimezone(timezone.utc) if end.tzinfo else end.replace(tzinfo=timezone.utc)
            stmt = stmt.where(Signal.timestamp <= end_utc)

        count_result = await session.execute(
            select(func.count()).select_from(stmt.subquery())
        )
        total = int(count_result.scalar() or 0)
        pages = max(1, math.ceil(total / size)) if total > 0 else 1

        rows_result = await session.execute(
            stmt.order_by(desc(Signal.timestamp)).offset(offset).limit(size)
        )
        rows = rows_result.scalars().all()
        return [_row_to_schema(r) for r in rows], total, pages
