"""Centralized Short-Squeeze Signal Validation Engine, Lifecycle Manager & Deduplicator.

Non-negotiable confirmation rules (ALL must pass; ZERO bypasses allowed):
  RULE A: All 6 mandatory conditions == TRUE (FALSE or UNKNOWN rejects).
  RULE B: Signal Strength >= currently approved threshold (default 65.0).
  RULE C: Market data is valid and fresh (not STALE / UNAVAILABLE).
  RULE D: No duplicate active event exists (Event ID lifecycle + cooldown).
  RULE E: All required calculations are valid and finite.

Also evaluates LONG Entry Confirmation strictly separately from Short Squeeze Confirmation
(never generates SHORT signals; squeeze != automatic LONG entry).
"""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, select

from app.analytics.pressure import analyze_pressure
from app.analytics.squeeze import analyze_squeeze, default_squeeze_parameters
from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import (
    OptimizationConfigVersion,
    QualifyingSqueezeSnapshot,
    Signal,
    SignalValidationAudit,
    SqueezeEventRecord,
    ThresholdConfigState,
)
from app.schemas.schemas import (
    ConditionState,
    DataStatus,
    EventLifecycleState,
    LiveSqueezeParameters,
    LongEntryEvaluation,
    PressureAnalysisResponse,
    RuleCheckResult,
    SignalValidationResponse,
    SqueezeAnalysisResponse,
    SqueezeEventListResponse,
    SqueezeEventResponse,
    ValidationAuditItem,
    ValidationAuditListResponse,
    ValidationReasonCode,
)

logger = get_logger(__name__)


@dataclass
class _ActiveEventState:
    event_id: str
    symbol: str
    exchange: str
    status: EventLifecycleState
    confirmed_at: datetime
    updated_at: datetime
    signal_strength: float
    approved_threshold: float
    lifecycle_history: List[Dict[str, Any]] = field(default_factory=list)


class CentralizedValidationEngine:
    """Single source of truth for squeeze confirmation, deduplication, lifecycle, and audit logs."""

    def __init__(self) -> None:
        self._active_params: LiveSqueezeParameters = default_squeeze_parameters()
        self._approved_threshold: float = float(self._active_params.min_signal_strength)
        self._threshold_loaded: bool = False
        self._active_events: Dict[str, _ActiveEventState] = {}  # key: f"{symbol}:{exchange}"
        self._last_ended_at: Dict[str, datetime] = {}
        self._last_qualifying_snapshot_ts: Dict[str, datetime] = {}
        self._last_rejected_audit: Dict[str, tuple[datetime, int]] = {}  # key -> (ts, audit_row_id)

    def reset_runtime_state(self) -> None:
        """Reset in-memory active event cache (useful for clean test isolation)."""
        self._active_events.clear()
        self._last_ended_at.clear()
        self._last_qualifying_snapshot_ts.clear()
        self._last_rejected_audit.clear()
        self._active_params = default_squeeze_parameters()
        self._approved_threshold = float(self._active_params.min_signal_strength)
        self._threshold_loaded = False

    def get_approved_threshold_sync(self) -> float:
        return self._approved_threshold

    def set_approved_threshold_sync(self, threshold: float) -> None:
        self._approved_threshold = float(threshold)
        self._active_params.min_signal_strength = float(threshold)
        self._threshold_loaded = True

    def get_active_parameters_sync(self) -> LiveSqueezeParameters:
        """Return a deep copy of the currently active full 6-condition + threshold config."""
        return self._active_params.model_copy(deep=True)

    def set_active_parameters_sync(self, params: LiveSqueezeParameters) -> None:
        """Apply an explicit approved configuration in memory and align min_signal_strength."""
        self._active_params = params.model_copy(deep=True)
        self._approved_threshold = float(self._active_params.min_signal_strength)
        self._threshold_loaded = True

    async def load_approved_threshold(self) -> float:
        """Load active full configuration & threshold from DB (defaults to baseline 65.0)."""
        if self._threshold_loaded:
            return self._approved_threshold
        try:
            async with async_session_factory() as session:
                ver_res = await session.execute(
                    select(OptimizationConfigVersion)
                    .where(OptimizationConfigVersion.is_active == True)  # noqa: E712
                    .order_by(desc(OptimizationConfigVersion.id))
                    .limit(1)
                )
                ver_row = ver_res.scalar_one_or_none()

                res = await session.execute(
                    select(ThresholdConfigState).where(ThresholdConfigState.id == 1)
                )
                row = res.scalar_one_or_none()

                if ver_row is not None and ver_row.parameters_json:
                    try:
                        parsed = LiveSqueezeParameters.model_validate_json(ver_row.parameters_json)
                        self._active_params = parsed
                        self._approved_threshold = float(parsed.min_signal_strength)
                        if row is not None and abs(float(row.approved_threshold) - self._approved_threshold) > 1e-6:
                            self._approved_threshold = float(row.approved_threshold)
                            self._active_params.min_signal_strength = self._approved_threshold
                    except Exception:
                        pass
                else:
                    if row is not None:
                        self._approved_threshold = float(row.approved_threshold)
                    else:
                        session.add(
                            ThresholdConfigState(
                                id=1,
                                approved_threshold=settings.DEFAULT_APPROVED_SQUEEZE_THRESHOLD,
                                optimization_status="INSUFFICIENT_HISTORICAL_DATA",
                            )
                        )
                        await session.commit()
                        self._approved_threshold = settings.DEFAULT_APPROVED_SQUEEZE_THRESHOLD
                    self._active_params = default_squeeze_parameters()
                    self._active_params.min_signal_strength = self._approved_threshold
                    any_ver_res = await session.execute(
                        select(func.count()).select_from(OptimizationConfigVersion)
                    )
                    if (any_ver_res.scalar() or 0) == 0:
                        session.add(
                            OptimizationConfigVersion(
                                version_tag="baseline-v1.0",
                                is_active=True,
                                approval_status="BASELINE",
                                approved_by="system_default",
                                parameters_json=self._active_params.model_dump_json(),
                                rationale="Initial baseline configuration (system default thresholds, 65.0 min strength)",
                            )
                        )
                        await session.commit()
                self._threshold_loaded = True
        except Exception as exc:
            logger.debug("Threshold DB load skipped/fallback to default: %s", exc)
        return self._approved_threshold

    async def hydrate_active_events(self) -> None:
        """Restore active squeeze events on backend startup to prevent duplicate IDs across restarts."""
        try:
            async with async_session_factory() as session:
                res = await session.execute(
                    select(SqueezeEventRecord).where(
                        SqueezeEventRecord.status.in_(
                            [EventLifecycleState.CONFIRMED.value, EventLifecycleState.ACTIVE.value]
                        )
                    )
                )
                for row in res.scalars().all():
                    key = f"{row.symbol}:{row.exchange}"
                    history = []
                    if row.lifecycle_history_json:
                        try:
                            history = json.loads(row.lifecycle_history_json)
                        except json.JSONDecodeError:
                            history = []
                    c_at = row.confirmed_at
                    if c_at.tzinfo is None:
                        c_at = c_at.replace(tzinfo=timezone.utc)
                    u_at = row.updated_at
                    if u_at.tzinfo is None:
                        u_at = u_at.replace(tzinfo=timezone.utc)
                    self._active_events[key] = _ActiveEventState(
                        event_id=row.event_id,
                        symbol=row.symbol,
                        exchange=row.exchange,
                        status=EventLifecycleState(row.status),
                        confirmed_at=c_at,
                        updated_at=u_at,
                        signal_strength=row.signal_strength,
                        approved_threshold=row.approved_threshold,
                        lifecycle_history=history,
                    )
        except Exception as exc:
            logger.debug("Active event hydration skipped: %s", exc)

    def _evaluate_long_entry(
        self,
        market_data: Dict[str, Any],
        pressure: PressureAnalysisResponse,
        squeeze_confirmed_or_active: bool,
    ) -> LongEntryEvaluation:
        """
        Separate LONG Entry Confirmation (Section 14).
        A confirmed Short Squeeze does NOT automatically mean a LONG entry is suitable.
        Never generates SHORT signals.
        """
        net_score = pressure.net_score
        klines_15m = market_data.get("klines_15m") or []
        mom_15m: Optional[float] = None
        if len(klines_15m) >= 2:
            c0 = klines_15m[-2].get("close")
            c1 = klines_15m[-1].get("close")
            if c0 and c1 and c0 > 0:
                mom_15m = round(((c1 - c0) / c0) * 100.0, 4)
        elif market_data.get("momentum_15m_pct") is not None:
            mom_15m = float(market_data["momentum_15m_pct"])

        spread_pct: Optional[float] = None
        px = market_data.get("price")
        spr = market_data.get("spread")
        if px and spr is not None and px > 0:
            spread_pct = round((float(spr) / float(px)) * 100.0, 4)

        if not squeeze_confirmed_or_active:
            return LongEntryEvaluation(
                confirmed=False,
                status="NOT_CONFIRMED",
                net_score=net_score,
                momentum_15m_pct=mom_15m,
                spread_pct=spread_pct,
                reason="Short squeeze is not confirmed; LONG entry evaluation inactive.",
            )

        reasons: List[str] = []
        if net_score < settings.LONG_ENTRY_MIN_NET_SCORE:
            reasons.append(
                f"Net Score {net_score:+.1f} below min {settings.LONG_ENTRY_MIN_NET_SCORE:+.1f}"
            )
        if mom_15m is not None and mom_15m < settings.LONG_ENTRY_MIN_15M_MOMENTUM_PCT:
            reasons.append(
                f"15m momentum {mom_15m:+.2f}% below min {settings.LONG_ENTRY_MIN_15M_MOMENTUM_PCT:+.2f}%"
            )
        elif mom_15m is None:
            reasons.append("15m candle confirmation unavailable")
        if spread_pct is not None and spread_pct > settings.LONG_ENTRY_MAX_SPREAD_PCT:
            reasons.append(
                f"Bid/ask spread {spread_pct:.3f}% exceeds {settings.LONG_ENTRY_MAX_SPREAD_PCT:.2f}%"
            )

        if reasons:
            return LongEntryEvaluation(
                confirmed=False,
                status="NOT_CONFIRMED",
                net_score=net_score,
                momentum_15m_pct=mom_15m,
                spread_pct=spread_pct,
                reason="Squeeze active, but LONG entry withheld: " + "; ".join(reasons) + ".",
            )

        return LongEntryEvaluation(
            confirmed=True,
            status="LONG_ENTRY_CONFIRMED",
            net_score=net_score,
            momentum_15m_pct=mom_15m,
            spread_pct=spread_pct,
            reason=(
                f"Independent LONG entry criteria passed (Net Score {net_score:+.1f}, "
                f"15m momentum {mom_15m:+.2f}%). Research confirmation only — not financial advice."
            ),
        )

    def _compute_validation_core(
        self,
        market_data: Dict[str, Any],
        *,
        approved_threshold: Optional[float] = None,
        strength_override: Optional[float] = None,
        params: Optional[LiveSqueezeParameters] = None,
        now: Optional[datetime] = None,
    ) -> tuple[
        SqueezeAnalysisResponse,
        PressureAnalysisResponse,
        SignalValidationResponse,
        Optional[_ActiveEventState],
    ]:
        """Pure deterministic core evaluation for Rules A-E without mutating DB."""
        ts = now or datetime.now(timezone.utc)
        symbol = str(market_data.get("symbol", "UNKNOWN")).upper()
        exchange = str(market_data.get("exchange", "aggregated")).lower()
        key = f"{symbol}:{exchange}"
        eff_params = (params or self._active_params).model_copy(deep=True)
        threshold = float(
            approved_threshold
            if approved_threshold is not None
            else (params.min_signal_strength if params is not None else self._approved_threshold)
        )
        eff_params.min_signal_strength = threshold

        pressure = analyze_pressure(market_data)
        enriched_md = dict(market_data)
        enriched_md.setdefault("net_score", pressure.net_score)
        squeeze = analyze_squeeze(enriched_md, approved_threshold=threshold, params=eff_params)

        eff_strength = float(
            strength_override if strength_override is not None else squeeze.strength
        )
        squeeze.strength = eff_strength

        # Inspect Rule A..E strictly
        all_six_true = (
            len(squeeze.conditions) == 6
            and all(c.state == ConditionState.TRUE for c in squeeze.conditions)
        )
        any_unknown = any(c.state == ConditionState.UNKNOWN for c in squeeze.conditions)

        freshness = market_data.get("data_freshness_seconds")
        raw_ds = market_data.get("data_status", squeeze.data_status)
        if isinstance(raw_ds, DataStatus):
            ds_enum = raw_ds
        else:
            try:
                ds_enum = DataStatus(str(raw_ds))
            except ValueError:
                ds_enum = DataStatus.UNAVAILABLE

        sources_list = list(
            market_data.get("data_sources")
            or ([str(market_data.get("exchange"))] if market_data.get("exchange") else ["aggregated"])
        )
        source_invalid = bool(
            market_data.get("invalid_data_source")
            or ds_enum == DataStatus.UNAVAILABLE
            or not sources_list
        )
        is_stale = bool(
            ds_enum == DataStatus.STALE
            or (freshness is not None and float(freshness) > settings.DATA_FRESHNESS_MAX_AGE_SECONDS)
        )
        data_valid_and_fresh = (not source_invalid) and (not is_stale) and (
            ds_enum in (DataStatus.LIVE, DataStatus.DELAYED, DataStatus.EXCHANGE_REPORTED)
        )

        # Rule E: Finite math & valid domain
        calc_valid = (
            math.isfinite(eff_strength)
            and 0.0 <= eff_strength <= 100.0
            and math.isfinite(pressure.net_score)
            and (market_data.get("price") is None or float(market_data["price"]) > 0)
        )

        # Rule B: Approved threshold gate (Rule A + C must also pass!)
        strength_passes = calc_valid and (eff_strength >= threshold)

        # Rule D: Duplicate active event / cooldown gate
        active = self._active_events.get(key)
        cooldown_rem = 0.0
        last_ended = self._last_ended_at.get(key)
        if active is None and last_ended is not None:
            elapsed_since_end = (ts - last_ended).total_seconds()
            cooldown_sec = float(
                market_data.get("cooldown_seconds_override", settings.SQUEEZE_EVENT_COOLDOWN_SECONDS)
            )
            if elapsed_since_end < cooldown_sec:
                cooldown_rem = round(cooldown_sec - elapsed_since_end, 1)

        core_setup_valid = all_six_true and strength_passes and data_valid_and_fresh and calc_valid
        duplicate_suppressed = bool(active is not None and core_setup_valid)
        in_cooldown = bool(active is None and cooldown_rem > 0 and core_setup_valid)
        no_duplicate_rule_passed = (active is None) and (not in_cooldown)

        rule_checks = [
            RuleCheckResult(
                rule="RULE_A_ALL_SIX_CONDITIONS",
                passed=all_six_true,
                detail=f"{squeeze.conditions_met}/6 conditions TRUE"
                + (" (contains UNKNOWN)" if any_unknown else ""),
            ),
            RuleCheckResult(
                rule="RULE_B_MIN_STRENGTH_THRESHOLD",
                passed=strength_passes,
                detail=f"Signal Strength {eff_strength:.1f} vs approved threshold {threshold:.1f}",
            ),
            RuleCheckResult(
                rule="RULE_C_DATA_VALID_AND_FRESH",
                passed=data_valid_and_fresh,
                detail=(
                    f"status={ds_enum.value}, freshness={freshness}s"
                    if freshness is not None
                    else f"status={ds_enum.value}"
                ),
            ),
            RuleCheckResult(
                rule="RULE_D_NO_DUPLICATE_ACTIVE_EVENT",
                passed=no_duplicate_rule_passed,
                detail=(
                    f"Active event {active.event_id} already open (updating existing)"
                    if active is not None
                    else (
                        f"Re-arm cooldown active ({cooldown_rem:.0f}s remaining)"
                        if in_cooldown
                        else "No duplicate active event"
                    )
                ),
            ),
            RuleCheckResult(
                rule="RULE_E_CALCULATIONS_VALID",
                passed=calc_valid,
                detail=f"strength={eff_strength:.2f}, net_score={pressure.net_score:+.2f}",
            ),
        ]

        # Determine final decision, primary reason code & lifecycle state
        if source_invalid and not is_stale and not any_unknown:
            reason_code = ValidationReasonCode.INVALID_DATA_SOURCE.value
        elif not calc_valid:
            reason_code = ValidationReasonCode.CALCULATION_INVALID.value
        elif is_stale:
            reason_code = ValidationReasonCode.STALE_MARKET_DATA.value
        elif any_unknown or ds_enum == DataStatus.UNAVAILABLE:
            reason_code = ValidationReasonCode.UNKNOWN_MARKET_DATA.value
        elif not all_six_true:
            reason_code = ValidationReasonCode.CONDITIONS_NOT_SATISFIED.value
        elif not strength_passes:
            reason_code = ValidationReasonCode.SIGNAL_STRENGTH_BELOW_THRESHOLD.value
        elif duplicate_suppressed or in_cooldown:
            reason_code = ValidationReasonCode.DUPLICATE_ACTIVE_EVENT.value
        else:
            reason_code = ValidationReasonCode.EVENT_CONFIRMED.value

        squeeze_confirmed_now = bool(core_setup_valid and no_duplicate_rule_passed)
        squeeze_confirmed_or_active = bool(squeeze_confirmed_now or duplicate_suppressed)

        if squeeze_confirmed_now:
            decision = "CONFIRMED"
            lifecycle_state = EventLifecycleState.CONFIRMED
            explanation = (
                f"CONFIRMED SHORT SQUEEZE SETUP: All 6/6 conditions TRUE, Signal Strength "
                f"{eff_strength:.1f}/100 >= {threshold:.0f}, valid fresh data."
            )
        elif duplicate_suppressed and active is not None:
            decision = "ACTIVE_DUPLICATE_SUPPRESSED"
            lifecycle_state = EventLifecycleState.ACTIVE
            explanation = (
                f"Existing confirmed event {active.event_id} remains ACTIVE (strength {eff_strength:.1f}/100). "
                "Duplicate alert suppressed."
            )
        else:
            decision = "REJECTED"
            if active is not None:
                lifecycle_state = EventLifecycleState.INVALIDATED
                explanation = (
                    f"Active event {active.event_id} INVALIDATED: {reason_code}."
                )
            elif squeeze.conditions_met >= 3 and data_valid_and_fresh:
                lifecycle_state = EventLifecycleState.QUALIFYING
                explanation = (
                    f"REJECTED ({reason_code}): {squeeze.conditions_met}/6 conditions TRUE, "
                    f"Signal Strength {eff_strength:.1f}/100 (approved threshold {threshold:.0f})."
                )
            else:
                lifecycle_state = EventLifecycleState.MONITORING
                explanation = (
                    f"REJECTED ({reason_code}): {squeeze.conditions_met}/6 conditions TRUE, "
                    f"Signal Strength {eff_strength:.1f}/100."
                )

        long_entry = self._evaluate_long_entry(market_data, pressure, squeeze_confirmed_or_active)

        # Keep squeeze response aligned cleanly with validation gate
        squeeze.squeeze_confirmed = squeeze_confirmed_or_active
        squeeze.lifecycle_status = lifecycle_state
        squeeze.active_event_id = active.event_id if duplicate_suppressed and active else None
        squeeze.reason_code = reason_code
        squeeze.long_entry_confirmed = long_entry.confirmed
        squeeze.long_entry_status = long_entry.status
        squeeze.long_entry_reason = long_entry.reason

        validation_resp = SignalValidationResponse(
            symbol=symbol,
            exchange=exchange,
            squeeze_confirmed=squeeze_confirmed_or_active,
            decision=decision,
            reason_code=reason_code,
            explanation=explanation,
            signal_strength=round(eff_strength, 2),
            approved_threshold=threshold,
            net_score=pressure.net_score,
            conflicting_net_score_risk=squeeze.conflicting_net_score_risk,
            conditions_passed=squeeze.conditions_met,
            conditions_total=squeeze.conditions_total,
            conditions=squeeze.conditions,
            strength_breakdown=squeeze.strength_breakdown,
            rule_checks=rule_checks,
            active_event_id=active.event_id if active else None,
            lifecycle_status=lifecycle_state,
            duplicate_suppressed=duplicate_suppressed or in_cooldown,
            cooldown_remaining_seconds=cooldown_rem,
            long_entry=long_entry,
            data_freshness_seconds=freshness,
            data_quality_valid=data_valid_and_fresh,
            data_sources=sources_list,
            timestamp=ts,
            data_status=ds_enum,
        )
        return squeeze, pressure, validation_resp, active

    def preview_validation(
        self,
        market_data: Dict[str, Any],
        *,
        approved_threshold: Optional[float] = None,
        strength_override: Optional[float] = None,
        params: Optional[LiveSqueezeParameters] = None,
        now: Optional[datetime] = None,
    ) -> SignalValidationResponse:
        """Read-only validation evaluation for API/WebSocket queries without mutating DB."""
        _, _, validation_resp, _ = self._compute_validation_core(
            market_data,
            approved_threshold=approved_threshold,
            strength_override=strength_override,
            params=params,
            now=now,
        )
        return validation_resp

    async def evaluate_and_persist(
        self,
        market_data: Dict[str, Any],
        *,
        approved_threshold: Optional[float] = None,
        strength_override: Optional[float] = None,
        params: Optional[LiveSqueezeParameters] = None,
        now: Optional[datetime] = None,
        record_historical_6of6: bool = True,
    ) -> SignalValidationResponse:
        """
        Stateful Centralized Validation Engine evaluation (called by collector loop & tests):
        - Enforces Rules A-E
        - Manages 6-state Lifecycle (MONITORING -> QUALIFYING -> CONFIRMED -> ACTIVE -> INVALIDATED / EXPIRED)
        - Prevents duplicate events on repeated ticks
        - Logs 6/6 historical qualifying snapshots (even when below threshold 65) for unbiased backtesting
        - Records separated Audit Logs (CONFIRMED / LIFECYCLE_TRANSITION / sampled REJECTED_DIAGNOSTIC)
        """
        await self.load_approved_threshold()
        ts = now or datetime.now(timezone.utc)
        symbol = str(market_data.get("symbol", "UNKNOWN")).upper()
        exchange = str(market_data.get("exchange", "aggregated")).lower()
        key = f"{symbol}:{exchange}"

        # Check TTL expiration on any currently active event first
        existing_active = self._active_events.get(key)
        if existing_active is not None:
            age_sec = (ts - existing_active.confirmed_at).total_seconds()
            if age_sec >= settings.SQUEEZE_EVENT_TTL_SECONDS:
                await self._end_active_event(
                    key,
                    existing_active,
                    EventLifecycleState.EXPIRED,
                    ValidationReasonCode.TTL_EXPIRED.value,
                    f"Event TTL ({settings.SQUEEZE_EVENT_TTL_SECONDS}s) reached.",
                    ts,
                )

        squeeze, pressure, validation, prev_active = self._compute_validation_core(
            market_data,
            approved_threshold=approved_threshold,
            strength_override=strength_override,
            params=params,
            now=ts,
        )

        # 1. If previous active event FAILED any mandatory rule -> transition to INVALIDATED
        if prev_active is not None and validation.decision == "REJECTED":
            await self._end_active_event(
                key,
                prev_active,
                EventLifecycleState.INVALIDATED,
                validation.reason_code,
                validation.explanation,
                ts,
            )
            validation.active_event_id = prev_active.event_id
            validation.lifecycle_status = EventLifecycleState.INVALIDATED
            return validation

        # 2. If ALL 6/6 conditions are TRUE and data valid -> record historical 6/6 snapshot (for backtesting!)
        all_six_true = (
            squeeze.conditions_met == 6
            and all(c.state == ConditionState.TRUE for c in squeeze.conditions)
            and validation.data_quality_valid
        )
        if record_historical_6of6 and all_six_true:
            await self._record_qualifying_6of6_snapshot(
                market_data, squeeze, pressure, validation, ts
            )

        # 3. Newly CONFIRMED event (Rules A-E all passed and no active duplicate)
        if validation.decision == "CONFIRMED":
            new_event_id = f"SQZ-{symbol}-{ts.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
            transition_entry = {
                "from": EventLifecycleState.QUALIFYING.value,
                "to": EventLifecycleState.CONFIRMED.value,
                "timestamp": ts.isoformat(),
                "reason_code": ValidationReasonCode.EVENT_CONFIRMED.value,
                "note": validation.explanation,
            }
            active_state = _ActiveEventState(
                event_id=new_event_id,
                symbol=symbol,
                exchange=exchange,
                status=EventLifecycleState.CONFIRMED,
                confirmed_at=ts,
                updated_at=ts,
                signal_strength=validation.signal_strength,
                approved_threshold=validation.approved_threshold,
                lifecycle_history=[transition_entry],
            )
            self._active_events[key] = active_state
            self._last_ended_at.pop(key, None)

            validation.active_event_id = new_event_id
            validation.lifecycle_status = EventLifecycleState.CONFIRMED
            squeeze.active_event_id = new_event_id
            squeeze.lifecycle_status = EventLifecycleState.CONFIRMED

            await self._persist_confirmed_event(
                active_state, market_data, squeeze, pressure, validation, ts
            )
            await self._write_audit(
                symbol=symbol,
                exchange=exchange,
                event_id=new_event_id,
                category="CONFIRMED",
                decision="CONFIRMED",
                reason_code=ValidationReasonCode.EVENT_CONFIRMED.value,
                signal_strength=validation.signal_strength,
                approved_threshold=validation.approved_threshold,
                conditions_met=validation.conditions_passed,
                net_score=validation.net_score,
                long_entry_confirmed=validation.long_entry.confirmed,
                details={
                    "explanation": validation.explanation,
                    "long_entry_status": validation.long_entry.status,
                    "long_entry_reason": validation.long_entry.reason,
                },
                ts=ts,
            )
            return validation

        # 4. Existing active event still valid -> transition CONFIRMED -> ACTIVE and update IN PLACE (no duplicate!)
        if validation.decision == "ACTIVE_DUPLICATE_SUPPRESSED" and prev_active is not None:
            changed_to_active = prev_active.status == EventLifecycleState.CONFIRMED
            prev_status = prev_active.status.value
            prev_active.status = EventLifecycleState.ACTIVE
            prev_active.updated_at = ts
            prev_active.signal_strength = validation.signal_strength
            if changed_to_active:
                prev_active.lifecycle_history.append(
                    {
                        "from": prev_status,
                        "to": EventLifecycleState.ACTIVE.value,
                        "timestamp": ts.isoformat(),
                        "reason_code": ValidationReasonCode.DUPLICATE_ACTIVE_EVENT.value,
                        "note": "Repeated evaluation updated active event in place.",
                    }
                )
            await self._update_active_event_in_db(prev_active, validation, ts)
            if changed_to_active:
                await self._write_audit(
                    symbol=symbol,
                    exchange=exchange,
                    event_id=prev_active.event_id,
                    category="LIFECYCLE_TRANSITION",
                    decision="UPDATED",
                    reason_code=ValidationReasonCode.DUPLICATE_ACTIVE_EVENT.value,
                    signal_strength=validation.signal_strength,
                    approved_threshold=validation.approved_threshold,
                    conditions_met=validation.conditions_passed,
                    net_score=validation.net_score,
                    long_entry_confirmed=validation.long_entry.confirmed,
                    details={"transition": f"{prev_status} -> ACTIVE"},
                    ts=ts,
                )
            return validation

        # 5. Rejected candidate -> controlled sampling in separated REJECTED_DIAGNOSTIC audit log
        await self._record_rejected_diagnostic_sampled(validation, ts)
        return validation

    async def _end_active_event(
        self,
        key: str,
        active: _ActiveEventState,
        target_state: EventLifecycleState,
        reason_code: str,
        reason_text: str,
        ts: datetime,
    ) -> None:
        prev_status = active.status.value
        active.status = target_state
        active.updated_at = ts
        active.lifecycle_history.append(
            {
                "from": prev_status,
                "to": target_state.value,
                "timestamp": ts.isoformat(),
                "reason_code": reason_code,
                "note": reason_text,
            }
        )
        self._active_events.pop(key, None)
        self._last_ended_at[key] = ts

        try:
            async with async_session_factory() as session:
                async with session.begin():
                    row = (
                        await session.execute(
                            select(SqueezeEventRecord).where(
                                SqueezeEventRecord.event_id == active.event_id
                            )
                        )
                    ).scalar_one_or_none()
                    if row is not None:
                        row.status = target_state.value
                        row.updated_at = ts
                        row.ended_at = ts
                        row.invalidation_reason = reason_text
                        row.lifecycle_history_json = json.dumps(active.lifecycle_history)

                    # Also resolve corresponding Signal row in Recent Signals History
                    sig_row = (
                        await session.execute(
                            select(Signal).where(Signal.event_id == active.event_id)
                        )
                    ).scalar_one_or_none()
                    if sig_row is not None and sig_row.resolved_at is None:
                        c_at = sig_row.timestamp
                        if c_at.tzinfo is None:
                            c_at = c_at.replace(tzinfo=timezone.utc)
                        sig_row.resolved_at = ts
                        sig_row.duration_seconds = round(max(0.0, (ts - c_at).total_seconds()), 2)
                        sig_row.lifecycle_status = target_state.value
                        sig_row.invalidation_reason = reason_text
                        sig_row.resolution_note = f"{target_state.value}: {reason_code}"
        except Exception as exc:
            logger.error("Failed closing squeeze event %s: %s", active.event_id, exc)

        await self._write_audit(
            symbol=active.symbol,
            exchange=active.exchange,
            event_id=active.event_id,
            category="LIFECYCLE_TRANSITION",
            decision=target_state.value,
            reason_code=reason_code,
            signal_strength=active.signal_strength,
            approved_threshold=active.approved_threshold,
            conditions_met=0,
            net_score=0.0,
            long_entry_confirmed=False,
            details={"from": prev_status, "to": target_state.value, "reason": reason_text},
            ts=ts,
        )

    async def _persist_confirmed_event(
        self,
        active: _ActiveEventState,
        market_data: Dict[str, Any],
        squeeze: SqueezeAnalysisResponse,
        pressure: PressureAnalysisResponse,
        validation: SignalValidationResponse,
        ts: datetime,
    ) -> None:
        cond_map = {c.name: c.model_dump(mode="json") for c in squeeze.conditions}
        cond_by_name = {c.name: c for c in squeeze.conditions}
        reconstructed = {
            "timestamp": ts.isoformat(),
            "symbol": active.symbol,
            "exchange": active.exchange,
            "market_inputs": {
                k: v
                for k, v in market_data.items()
                if k not in ("klines_15m", "klines_1h", "oi_history")
            },
            "strength_breakdown": [b.model_dump() for b in squeeze.strength_breakdown],
            "conditions": cond_map,
        }
        try:
            async with async_session_factory() as session:
                async with session.begin():
                    session.add(
                        SqueezeEventRecord(
                            event_id=active.event_id,
                            symbol=active.symbol,
                            exchange=active.exchange,
                            timeframe=settings.SQUEEZE_PRICE_TIMEFRAME,
                            status=EventLifecycleState.CONFIRMED.value,
                            signal_strength=validation.signal_strength,
                            approved_threshold=validation.approved_threshold,
                            net_score=pressure.net_score,
                            conditions_met=squeeze.conditions_met,
                            conditions_json=json.dumps(cond_map),
                            funding_rate=cond_by_name["high_negative_funding"].measured_value,
                            price=market_data.get("price"),
                            price_change_pct=cond_by_name["price_moving_up"].measured_value,
                            volume_24h=market_data.get("volume_24h"),
                            avg_volume_baseline=market_data.get("avg_volume"),
                            volume_ratio=cond_by_name["volume_spike"].measured_value,
                            oi_change_pct=cond_by_name["rising_open_interest"].measured_value,
                            orderbook_imbalance=cond_by_name["orderbook_buy_pressure"].measured_value,
                            short_liq_dominance=cond_by_name["short_liquidation_dominance"].measured_value,
                            short_liq_count=int(market_data.get("short_liquidation_count", 0) or 0),
                            long_liq_count=int(market_data.get("long_liquidation_count", 0) or 0),
                            long_entry_confirmed=validation.long_entry.confirmed,
                            long_entry_status=validation.long_entry.status,
                            long_entry_reason=validation.long_entry.reason,
                            data_source=",".join(validation.data_sources),
                            data_freshness_seconds=validation.data_freshness_seconds,
                            data_quality=validation.data_status.value,
                            confirmed_at=ts,
                            updated_at=ts,
                            lifecycle_history_json=json.dumps(active.lifecycle_history),
                            reconstructed_snapshot_json=json.dumps(reconstructed, default=str),
                        )
                    )
                    # Record in Recent Signals History ONLY for fully CONFIRMED qualifying squeeze events
                    session.add(
                        Signal(
                            symbol=active.symbol,
                            exchange=active.exchange,
                            timestamp=ts,
                            signal_type="SQUEEZE",
                            direction="SHORT SQUEEZE CONFIRMED",
                            previous_direction=None,
                            strength=validation.signal_strength,
                            score=pressure.net_score,
                            indicators=json.dumps(cond_map),
                            explanation=validation.explanation,
                            data_quality=validation.data_status.value,
                            event_id=active.event_id,
                            approved_threshold=validation.approved_threshold,
                            lifecycle_status=EventLifecycleState.CONFIRMED.value,
                            long_entry_status=validation.long_entry.status,
                        )
                    )
        except Exception as exc:
            logger.error("Failed persisting confirmed squeeze event %s: %s", active.event_id, exc)

    async def _update_active_event_in_db(
        self,
        active: _ActiveEventState,
        validation: SignalValidationResponse,
        ts: datetime,
    ) -> None:
        try:
            async with async_session_factory() as session:
                async with session.begin():
                    row = (
                        await session.execute(
                            select(SqueezeEventRecord).where(
                                SqueezeEventRecord.event_id == active.event_id
                            )
                        )
                    ).scalar_one_or_none()
                    if row is not None:
                        row.status = active.status.value
                        row.updated_at = ts
                        row.signal_strength = validation.signal_strength
                        row.net_score = validation.net_score
                        row.long_entry_confirmed = validation.long_entry.confirmed
                        row.long_entry_status = validation.long_entry.status
                        row.long_entry_reason = validation.long_entry.reason
                        row.lifecycle_history_json = json.dumps(active.lifecycle_history)

                    sig = (
                        await session.execute(
                            select(Signal).where(Signal.event_id == active.event_id)
                        )
                    ).scalar_one_or_none()
                    if sig is not None:
                        sig.lifecycle_status = active.status.value
                        sig.long_entry_status = validation.long_entry.status
        except Exception as exc:
            logger.debug("Failed updating active event %s: %s", active.event_id, exc)

    async def _record_qualifying_6of6_snapshot(
        self,
        market_data: Dict[str, Any],
        squeeze: SqueezeAnalysisResponse,
        pressure: PressureAnalysisResponse,
        validation: SignalValidationResponse,
        ts: datetime,
    ) -> None:
        """
        Store unbiased historical occurrence where ALL 6 conditions == TRUE
        (deduplicated per independent 15m setup window so backtesting never double-counts).
        """
        sym = validation.symbol
        ex = validation.exchange
        snap_key = f"{sym}:{ex}"
        last_ts = self._last_qualifying_snapshot_ts.get(snap_key)
        if last_ts is not None and (ts - last_ts).total_seconds() < 900:
            return
        px = market_data.get("price")
        if not px or float(px) <= 0:
            return
        self._last_qualifying_snapshot_ts[snap_key] = ts

        cond_by_name = {c.name: c for c in squeeze.conditions}
        cond_map = {c.name: c.model_dump(mode="json") for c in squeeze.conditions}
        event_id = (
            validation.active_event_id
            or f"Q6-{sym}-{ts.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
        )

        # Classify volatility & market regime
        high_24 = market_data.get("high_24h")
        low_24 = market_data.get("low_24h")
        vol_pct = (
            ((float(high_24) - float(low_24)) / float(px)) * 100.0
            if high_24 and low_24 and float(px) > 0
            else None
        )
        vol_regime = (
            "LOW"
            if (vol_pct is not None and vol_pct < 2.5)
            else ("HIGH" if (vol_pct is not None and vol_pct > 6.0) else "MEDIUM")
        )
        mkt_dir = (
            "BULLISH"
            if pressure.net_score >= 12.0
            else ("BEARISH" if pressure.net_score <= -12.0 else "NEUTRAL")
        )

        try:
            async with async_session_factory() as session:
                async with session.begin():
                    # Guard uniqueness if event_id already recorded (active event case)
                    existing = (
                        await session.execute(
                            select(QualifyingSqueezeSnapshot).where(
                                QualifyingSqueezeSnapshot.event_id == event_id
                            )
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        return
                    session.add(
                        QualifyingSqueezeSnapshot(
                            event_id=event_id,
                            symbol=sym,
                            exchange=ex,
                            timeframe=settings.SQUEEZE_PRICE_TIMEFRAME,
                            timestamp=ts,
                            signal_strength=validation.signal_strength,
                            net_score=pressure.net_score,
                            price=float(px),
                            funding_rate=cond_by_name["high_negative_funding"].measured_value,
                            price_change_pct=cond_by_name["price_moving_up"].measured_value,
                            volume_24h=market_data.get("volume_24h"),
                            volume_ratio=cond_by_name["volume_spike"].measured_value,
                            oi_change_pct=cond_by_name["rising_open_interest"].measured_value,
                            orderbook_imbalance=cond_by_name["orderbook_buy_pressure"].measured_value,
                            short_liq_dominance=cond_by_name["short_liquidation_dominance"].measured_value,
                            volatility_pct=round(vol_pct, 3) if vol_pct is not None else None,
                            volatility_regime=vol_regime,
                            market_direction=mkt_dir,
                            liquidity_bid_total=market_data.get("bid_total"),
                            liquidity_ask_total=market_data.get("ask_total"),
                            spread=market_data.get("spread"),
                            data_source=",".join(validation.data_sources),
                            data_freshness_seconds=validation.data_freshness_seconds,
                            data_quality=validation.data_status.value,
                            conditions_json=json.dumps(cond_map),
                            raw_inputs_json=json.dumps(
                                {
                                    "price": float(px),
                                    "avg_funding_rate": market_data.get("avg_funding_rate"),
                                    "oi_change_pct": cond_by_name["rising_open_interest"].measured_value,
                                    "price_change_pct_24h": market_data.get("price_change_pct_24h"),
                                    "volume_24h": market_data.get("volume_24h"),
                                    "avg_volume": market_data.get("avg_volume"),
                                    "orderbook_imbalance": market_data.get("orderbook_imbalance"),
                                    "short_liq_count": market_data.get("short_liquidation_count"),
                                    "long_liq_count": market_data.get("long_liquidation_count"),
                                },
                                default=str,
                            ),
                        )
                    )
        except Exception as exc:
            logger.debug("Qualifying 6/6 snapshot persistence error: %s", exc)

    async def _write_audit(
        self,
        *,
        symbol: str,
        exchange: str,
        event_id: Optional[str],
        category: str,
        decision: str,
        reason_code: str,
        signal_strength: float,
        approved_threshold: float,
        conditions_met: int,
        net_score: float,
        long_entry_confirmed: bool,
        details: Optional[Dict[str, Any]],
        ts: datetime,
    ) -> Optional[int]:
        try:
            async with async_session_factory() as session:
                async with session.begin():
                    row = SignalValidationAudit(
                        timestamp=ts,
                        symbol=symbol,
                        exchange=exchange,
                        event_id=event_id,
                        category=category,
                        decision=decision,
                        reason_code=reason_code,
                        signal_strength=signal_strength,
                        approved_threshold=approved_threshold,
                        conditions_met=conditions_met,
                        net_score=net_score,
                        long_entry_confirmed=long_entry_confirmed,
                        occurrence_count=1,
                        details_json=json.dumps(details, default=str) if details else None,
                    )
                    session.add(row)
                    await session.flush()
                    return row.id
        except Exception as exc:
            logger.debug("Validation audit insert error: %s", exc)
            return None

    async def _record_rejected_diagnostic_sampled(
        self, validation: SignalValidationResponse, ts: datetime
    ) -> None:
        """Aggregate/sample repeated rejected candidates to avoid spamming DB."""
        sample_key = f"{validation.symbol}:{validation.exchange}:{validation.reason_code}"
        prev = self._last_rejected_audit.get(sample_key)
        if prev is not None:
            last_ts, last_row_id = prev
            if (ts - last_ts).total_seconds() < settings.REJECTED_AUDIT_SAMPLE_INTERVAL_SECONDS:
                try:
                    async with async_session_factory() as session:
                        async with session.begin():
                            row = (
                                await session.execute(
                                    select(SignalValidationAudit).where(
                                        SignalValidationAudit.id == last_row_id
                                    )
                                )
                            ).scalar_one_or_none()
                            if row is not None:
                                row.occurrence_count += 1
                                row.timestamp = ts
                                row.signal_strength = validation.signal_strength
                                row.conditions_met = validation.conditions_passed
                                return
                except Exception:
                    pass

        row_id = await self._write_audit(
            symbol=validation.symbol,
            exchange=validation.exchange,
            event_id=None,
            category="REJECTED_DIAGNOSTIC",
            decision="REJECTED",
            reason_code=validation.reason_code,
            signal_strength=validation.signal_strength,
            approved_threshold=validation.approved_threshold,
            conditions_met=validation.conditions_passed,
            net_score=validation.net_score,
            long_entry_confirmed=False,
            details={
                "explanation": validation.explanation,
                "failed_rules": [r.rule for r in validation.rule_checks if not r.passed],
            },
            ts=ts,
        )
        if row_id is not None:
            self._last_rejected_audit[sample_key] = (ts, row_id)


validation_engine = CentralizedValidationEngine()


async def get_squeeze_events(
    symbol: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    size: int = 25,
) -> SqueezeEventListResponse:
    page = max(1, page)
    size = max(1, min(100, size))
    offset = (page - 1) * size
    async with async_session_factory() as session:
        stmt = select(SqueezeEventRecord)
        if symbol:
            stmt = stmt.where(SqueezeEventRecord.symbol == symbol.upper())
        if status:
            stmt = stmt.where(SqueezeEventRecord.status == status.upper())

        total = int(
            (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        )
        pages = max(1, math.ceil(total / size)) if total > 0 else 1
        rows = (
            await session.execute(
                stmt.order_by(desc(SqueezeEventRecord.confirmed_at)).offset(offset).limit(size)
            )
        ).scalars().all()

        items: List[SqueezeEventResponse] = []
        for r in rows:
            conds = {}
            hist = []
            try:
                if r.conditions_json:
                    conds = json.loads(r.conditions_json)
            except json.JSONDecodeError:
                pass
            try:
                if r.lifecycle_history_json:
                    hist = json.loads(r.lifecycle_history_json)
            except json.JSONDecodeError:
                pass
            dq = DataStatus.LIVE
            try:
                dq = DataStatus(r.data_quality)
            except ValueError:
                pass
            items.append(
                SqueezeEventResponse(
                    event_id=r.event_id,
                    symbol=r.symbol,
                    exchange=r.exchange,
                    timeframe=r.timeframe,
                    status=r.status,
                    signal_strength=r.signal_strength,
                    approved_threshold=r.approved_threshold,
                    net_score=r.net_score,
                    conditions_met=r.conditions_met,
                    conditions=conds,
                    long_entry_confirmed=r.long_entry_confirmed,
                    long_entry_status=r.long_entry_status,
                    long_entry_reason=r.long_entry_reason,
                    confirmed_at=r.confirmed_at,
                    updated_at=r.updated_at,
                    ended_at=r.ended_at,
                    invalidation_reason=r.invalidation_reason,
                    data_freshness_seconds=r.data_freshness_seconds,
                    data_quality=r.data_quality,
                    lifecycle_history=hist,
                    data_status=dq,
                )
            )

    return SqueezeEventListResponse(
        symbol=symbol.upper() if symbol else None,
        events=items,
        total=total,
        page=page,
        page_size=size,
        pages=pages,
        data_status=DataStatus.LIVE if items else DataStatus.UNAVAILABLE,
    )


async def get_validation_audit_logs(
    symbol: Optional[str] = None,
    category: Optional[str] = None,
    reason_code: Optional[str] = None,
    page: int = 1,
    size: int = 30,
) -> ValidationAuditListResponse:
    page = max(1, page)
    size = max(1, min(100, size))
    offset = (page - 1) * size
    async with async_session_factory() as session:
        stmt = select(SignalValidationAudit)
        if symbol:
            stmt = stmt.where(SignalValidationAudit.symbol == symbol.upper())
        if category:
            stmt = stmt.where(SignalValidationAudit.category == category.upper())
        if reason_code:
            stmt = stmt.where(SignalValidationAudit.reason_code == reason_code.upper())

        total = int(
            (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        )
        pages = max(1, math.ceil(total / size)) if total > 0 else 1
        rows = (
            await session.execute(
                stmt.order_by(desc(SignalValidationAudit.timestamp)).offset(offset).limit(size)
            )
        ).scalars().all()

        items: List[ValidationAuditItem] = []
        for r in rows:
            det = None
            try:
                if r.details_json:
                    det = json.loads(r.details_json)
            except json.JSONDecodeError:
                pass
            items.append(
                ValidationAuditItem(
                    id=r.id,
                    timestamp=r.timestamp,
                    symbol=r.symbol,
                    exchange=r.exchange,
                    event_id=r.event_id,
                    category=r.category,
                    decision=r.decision,
                    reason_code=r.reason_code,
                    signal_strength=r.signal_strength,
                    approved_threshold=r.approved_threshold,
                    conditions_met=r.conditions_met,
                    net_score=r.net_score,
                    long_entry_confirmed=r.long_entry_confirmed,
                    occurrence_count=r.occurrence_count,
                    details=det,
                )
            )

    return ValidationAuditListResponse(
        items=items,
        total=total,
        page=page,
        page_size=size,
        pages=pages,
        data_status=DataStatus.LIVE if items else DataStatus.UNAVAILABLE,
    )
