"""SQLAlchemy ORM models for the crypto analytics platform."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all models."""
    pass


class MarketSnapshot(Base):
    """Point-in-time market snapshot for a symbol on an exchange."""

    __tablename__ = "market_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    low_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    bid_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_status: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    __table_args__ = (
        Index("ix_snapshot_symbol_exchange", "symbol", "exchange"),
        Index("ix_snapshot_timestamp", "timestamp"),
        Index("ix_snapshot_symbol_ts", "symbol", "timestamp"),
    )


class OpenInterestHistory(Base):
    """Historical open interest data."""

    __tablename__ = "open_interest_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    open_interest: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_status: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    __table_args__ = (
        Index("ix_oi_symbol_exchange", "symbol", "exchange"),
        Index("ix_oi_timestamp", "timestamp"),
        Index("ix_oi_symbol_ts", "symbol", "timestamp"),
    )


class FundingHistory(Base):
    """Historical funding rate data."""

    __tablename__ = "funding_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    funding_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_status: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    __table_args__ = (
        Index("ix_funding_symbol_exchange", "symbol", "exchange"),
        Index("ix_funding_timestamp", "timestamp"),
        Index("ix_funding_symbol_ts", "symbol", "timestamp"),
    )


class LiquidationEvent(Base):
    """Individual liquidation events."""

    __tablename__ = "liquidation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)  # LONG or SHORT
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_status: Mapped[str] = mapped_column(String(30), nullable=False, default="EXCHANGE_REPORTED")

    __table_args__ = (
        Index("ix_liq_symbol_exchange", "symbol", "exchange"),
        Index("ix_liq_timestamp", "timestamp"),
        Index("ix_liq_symbol_side", "symbol", "side"),
    )


class Signal(Base):
    """Generated analytics signals with lifecycle resolution tracking."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(30), nullable=False, default="aggregated")
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    signal_type: Mapped[str] = mapped_column(String(30), nullable=False)
    direction: Mapped[str] = mapped_column(String(40), nullable=False)
    previous_direction: Mapped[str | None] = mapped_column(String(40), nullable=True)
    strength: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    indicators: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON blob
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    lifecycle_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    long_entry_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    invalidation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_signal_symbol", "symbol"),
        Index("ix_signal_timestamp", "timestamp"),
        Index("ix_signal_type", "signal_type"),
        Index("ix_signal_symbol_ts", "symbol", "timestamp"),
        Index("ix_signal_event_id", "event_id"),
    )


class CandleHistory(Base):
    """OHLCV candle data."""

    __tablename__ = "candle_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False, default="1h")
    open: Mapped[float | None] = mapped_column(Float, nullable=True)
    high: Mapped[float | None] = mapped_column(Float, nullable=True)
    low: Mapped[float | None] = mapped_column(Float, nullable=True)
    close: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_status: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    __table_args__ = (
        Index("ix_candle_symbol_exchange", "symbol", "exchange"),
        Index("ix_candle_symbol_interval_ts", "symbol", "interval", "timestamp"),
    )


class ExchangeStatus(Base):
    """Exchange health / connectivity status."""

    __tablename__ = "exchange_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    is_healthy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_success: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_response_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class SqueezeEventRecord(Base):
    """Deduplicated Short-Squeeze event lifecycle tracker (CONFIRMED/ACTIVE/INVALIDATED/EXPIRED)."""

    __tablename__ = "squeeze_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(30), nullable=False, default="aggregated")
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False, default="24h")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="CONFIRMED")

    signal_strength: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    approved_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=65.0)
    net_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    conditions_met: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conditions_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Measured setup metrics at confirmation/last update
    funding_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_volume_baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    oi_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    orderbook_imbalance: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_liq_dominance: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_liq_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    long_liq_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    volatility_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Separate LONG entry confirmation
    long_entry_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    long_entry_status: Mapped[str] = mapped_column(String(40), nullable=False, default="NOT_CONFIRMED")
    long_entry_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    data_source: Mapped[str] = mapped_column(String(120), nullable=False, default="aggregated")
    data_freshness_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    lifecycle_history_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconstructed_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_sq_event_symbol_status", "symbol", "status"),
        Index("ix_sq_event_confirmed_at", "confirmed_at"),
    )


class QualifyingSqueezeSnapshot(Base):
    """Genuine historical occurrences where ALL 6/6 squeeze conditions passed (for unbiased backtesting)."""

    __tablename__ = "qualifying_squeeze_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(30), nullable=False, default="aggregated")
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False, default="24h")
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    signal_strength: Mapped[float] = mapped_column(Float, nullable=False)
    net_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    price: Mapped[float] = mapped_column(Float, nullable=False)

    # Full feature vector & market regime at event timestamp
    funding_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    oi_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    orderbook_imbalance: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_liq_dominance: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_regime: Mapped[str] = mapped_column(String(20), nullable=False, default="MEDIUM")
    market_direction: Mapped[str] = mapped_column(String(30), nullable=False, default="NEUTRAL")
    liquidity_bid_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    liquidity_ask_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)

    data_source: Mapped[str] = mapped_column(String(120), nullable=False, default="aggregated")
    data_freshness_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")
    conditions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_inputs_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Forward chronological outcomes strictly evaluated AFTER horizons elapse
    outcome_5m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_15m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_30m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_60m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    mfe_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    mae_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_evaluated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    eval_status: Mapped[str | None] = mapped_column(String(48), nullable=True, default="PENDING")
    outcome_diagnostic: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_qual_sq_symbol_ts", "symbol", "timestamp"),
        Index("ix_qual_sq_eval", "outcome_evaluated", "timestamp"),
    )


class SignalValidationAudit(Base):
    """Separated diagnostics log for CONFIRMED, LIFECYCLE_TRANSITION, and sampled REJECTED evaluations."""

    __tablename__ = "signal_validation_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(30), nullable=False, default="aggregated")
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # CONFIRMED, LIFECYCLE_TRANSITION, REJECTED_DIAGNOSTIC
    decision: Mapped[str] = mapped_column(String(24), nullable=False)  # CONFIRMED, REJECTED, UPDATED, INVALIDATED, EXPIRED
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    signal_strength: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    approved_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=65.0)
    conditions_met: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    long_entry_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_audit_symbol_ts", "symbol", "timestamp"),
        Index("ix_audit_category", "category", "timestamp"),
        Index("ix_audit_reason", "reason_code"),
    )


class ThresholdConfigState(Base):
    """Singleton persisted active threshold configuration and cached optimization state."""

    __tablename__ = "threshold_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    approved_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=65.0)
    recommended_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    optimization_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="INSUFFICIENT_HISTORICAL_DATA"
    )
    backtest_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_optimized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latest_report_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class ThresholdChangeHistory(Base):
    """Audit trail of all threshold changes and explicit user approvals."""

    __tablename__ = "threshold_change_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    previous_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    new_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="APPROVED")
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False, default="user")
    backtest_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class MarketFeatureObservation(Base):
    """Timestamp-aligned multi-condition observation dataset for unbiased parameter optimization.

    Stores BOTH complete live observations and genuinely reconstructed public historical bars.
    Unavailable feeds (e.g., historical L2 orderbook / historical forced liquidations) MUST stay NULL.
    """

    __tablename__ = "market_feature_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    obs_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    exchange: Mapped[str] = mapped_column(String(30), nullable=False, default="aggregated")
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False, default="15m")
    origin: Mapped[str] = mapped_column(String(24), nullable=False, default="LIVE_COLLECTOR")  # LIVE_COLLECTOR or HIST_RECONSTRUCTED
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    price: Mapped[float] = mapped_column(Float, nullable=False)

    # All 6 raw measurements (never fabricated; NULL when genuinely unavailable)
    funding_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_change_pct_1h: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_volume_baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    orderbook_imbalance: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_liq_dominance: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_liq_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    long_liq_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    oi_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest_value: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Microstructure & regime context
    volatility_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_regime: Mapped[str] = mapped_column(String(20), nullable=False, default="MEDIUM")
    market_direction: Mapped[str] = mapped_column(String(30), nullable=False, default="NEUTRAL")
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)
    liquidity_bid_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    liquidity_ask_total: Mapped[float | None] = mapped_column(Float, nullable=True)
    signal_strength: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    original_parameters_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_source: Mapped[str] = mapped_column(String(120), nullable=False, default="aggregated")
    data_freshness_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(30), nullable=False, default="LIVE")

    # Chronological forward outcomes strictly evaluated AFTER >= 60m pass
    candle_open_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    signal_direction: Mapped[str | None] = mapped_column(String(16), nullable=True, default="LONG")
    outcome_5m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_15m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_30m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_60m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    mfe_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    mae_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_to_favorable_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    time_to_adverse_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_evaluated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    eval_status: Mapped[str | None] = mapped_column(String(48), nullable=True, default="PENDING")
    outcome_diagnostic: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome_source: Mapped[str | None] = mapped_column(String(48), nullable=True)
    outcome_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_obs_sym_ts", "symbol", "timestamp"),
        Index("ix_obs_eval", "outcome_evaluated", "timestamp"),
    )


class OptimizationConfigVersion(Base):
    """Full versioned live configuration audit trail supporting approval and rollback."""

    __tablename__ = "optimization_config_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_tag: Mapped[str] = mapped_column(String(48), nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="APPROVED")  # BASELINE, APPROVED, ROLLED_BACK
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    parameters_json: Mapped[str] = mapped_column(Text, nullable=False)
    previous_parameters_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    backtest_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        Index("ix_cfg_active", "is_active", "created_at"),
    )


class OptimizationReportCache(Base):
    """Persists latest 8-phase FullOptimizationReport JSON across backend restarts."""

    __tablename__ = "optimization_report_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    report_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
