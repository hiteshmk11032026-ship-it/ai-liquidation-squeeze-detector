"""Pydantic response schemas with explicit data_status on every response."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class DataStatus(str, Enum):
    """Quality / provenance / freshness status of data."""
    LIVE = "LIVE"
    DELAYED = "DELAYED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    ESTIMATED = "ESTIMATED"
    EXCHANGE_REPORTED = "EXCHANGE_REPORTED"
    SIMULATED = "SIMULATED"


class PressureDirection(str, Enum):
    BUYING_HIGHER = "BUYING PRESSURE HIGHER"
    SELLING_HIGHER = "SELLING PRESSURE HIGHER"
    NEUTRAL_MIXED = "NEUTRAL / MIXED CONDITIONS"


class ConditionStatus(str, Enum):
    MET = "MET"
    NOT_MET = "NOT_MET"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ConditionState(str, Enum):
    """Strict ternary condition output required by Centralized Validation Engine."""
    TRUE = "TRUE"
    FALSE = "FALSE"
    UNKNOWN = "UNKNOWN"


class EventLifecycleState(str, Enum):
    MONITORING = "MONITORING"
    QUALIFYING = "QUALIFYING"
    CONFIRMED = "CONFIRMED"
    ACTIVE = "ACTIVE"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


class ValidationReasonCode(str, Enum):
    EVENT_CONFIRMED = "EVENT_CONFIRMED"
    SIGNAL_STRENGTH_BELOW_THRESHOLD = "SIGNAL_STRENGTH_BELOW_THRESHOLD"
    CONDITIONS_NOT_SATISFIED = "CONDITIONS_NOT_SATISFIED"
    UNKNOWN_MARKET_DATA = "UNKNOWN_MARKET_DATA"
    STALE_MARKET_DATA = "STALE_MARKET_DATA"
    INVALID_DATA_SOURCE = "INVALID_DATA_SOURCE"
    DUPLICATE_ACTIVE_EVENT = "DUPLICATE_ACTIVE_EVENT"
    CALCULATION_INVALID = "CALCULATION_INVALID"
    CONDITION_INVALIDATED = "CONDITION_INVALIDATED"
    TTL_EXPIRED = "TTL_EXPIRED"


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class BaseResponse(BaseModel):
    """Every response carries a data_status field."""
    data_status: DataStatus = DataStatus.LIVE


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

class HealthResponse(BaseResponse):
    status: str = "ok"
    timestamp: datetime
    version: str = "1.0.0"
    exchanges_healthy: int = 0
    exchanges_total: int = 0
    collector_running: bool = False
    ws_connections: int = 0


# ---------------------------------------------------------------------------
# Exchange Status
# ---------------------------------------------------------------------------

class ExchangeStatusResponse(BaseResponse):
    exchange: str
    is_healthy: bool
    circuit_breaker_open: bool = False
    last_success: Optional[datetime] = None
    last_failure: Optional[datetime] = None
    last_error: Optional[str] = None
    consecutive_failures: int = 0
    total_requests: int = 0
    total_errors: int = 0
    avg_response_ms: Optional[float] = None
    transport_mode: str = "REST"
    ws_fallback_active: bool = False
    rest_blocked: bool = False


class ExchangeListResponse(BaseResponse):
    exchanges: List[ExchangeStatusResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Market Data
# ---------------------------------------------------------------------------

class MarketSnapshotResponse(BaseResponse):
    symbol: str
    exchange: str
    timestamp: Optional[datetime] = None
    price: Optional[float] = None
    volume_24h: Optional[float] = None
    high_24h: Optional[float] = None
    low_24h: Optional[float] = None
    price_change_pct_24h: Optional[float] = None
    bid_price: Optional[float] = None
    ask_price: Optional[float] = None
    spread: Optional[float] = None


class MarketListResponse(BaseResponse):
    symbol: str
    markets: List[MarketSnapshotResponse] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


class MarketOverviewItem(BaseResponse):
    symbol: str
    avg_price: Optional[float] = None
    total_volume_24h: Optional[float] = None
    price_change_pct_24h: Optional[float] = None
    total_open_interest_usd: Optional[float] = None
    avg_funding_rate: Optional[float] = None
    volatility_pct: Optional[float] = None
    exchanges_reporting: int = 0


class MarketOverviewResponse(BaseResponse):
    markets: List[MarketOverviewItem] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Klines / Candlesticks
# ---------------------------------------------------------------------------

class CandleResponse(BaseResponse):
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    taker_buy_volume: Optional[float] = None
    taker_sell_volume: Optional[float] = None


class KlinesResponse(BaseResponse):
    symbol: str
    exchange: str
    interval: str = "1h"
    candles: List[CandleResponse] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Order Book
# ---------------------------------------------------------------------------

class OrderBookResponse(BaseResponse):
    symbol: str
    exchange: str
    timestamp: Optional[datetime] = None
    bids: List[List[float]] = Field(default_factory=list)
    asks: List[List[float]] = Field(default_factory=list)
    bid_total: Optional[float] = None
    ask_total: Optional[float] = None
    spread: Optional[float] = None
    imbalance_ratio: Optional[float] = None


# ---------------------------------------------------------------------------
# Open Interest
# ---------------------------------------------------------------------------

class OpenInterestResponse(BaseResponse):
    symbol: str
    exchange: str
    timestamp: Optional[datetime] = None
    open_interest: Optional[float] = None
    open_interest_value: Optional[float] = None


class OpenInterestAggregateResponse(BaseResponse):
    symbol: str
    total_open_interest_value: Optional[float] = None
    exchanges: List[OpenInterestResponse] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------

class FundingRateResponse(BaseResponse):
    symbol: str
    exchange: str
    timestamp: Optional[datetime] = None
    funding_rate: Optional[float] = None
    predicted_rate: Optional[float] = None
    annualized_rate: Optional[float] = None
    next_funding_time: Optional[datetime] = None


class FundingAggregateResponse(BaseResponse):
    symbol: str
    avg_funding_rate: Optional[float] = None
    exchanges: List[FundingRateResponse] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Liquidations
# ---------------------------------------------------------------------------

class LiquidationEventResponse(BaseResponse):
    symbol: str
    exchange: str
    timestamp: Optional[datetime] = None
    side: str = ""
    quantity: Optional[float] = None
    price: Optional[float] = None
    value_usd: Optional[float] = None
    is_estimated: bool = False


class LiquidationZone(BaseModel):
    """Transparently estimated liquidation cluster derived from price, leverage tiers, & OI."""
    leverage_tier: str
    side: str  # LONG or SHORT
    estimated_price: float
    distance_pct: float
    oi_context_usd: Optional[float] = None
    is_estimated: bool = True
    data_status: DataStatus = DataStatus.ESTIMATED
    note: str


class UnavailableFeedInfo(BaseModel):
    exchange: str
    reason: str
    data_status: DataStatus = DataStatus.UNAVAILABLE


class LiquidationSummaryResponse(BaseResponse):
    symbol: str
    total_long_liquidations_usd: float = 0.0
    total_short_liquidations_usd: float = 0.0
    long_count: int = 0
    short_count: int = 0
    reported_events: List[LiquidationEventResponse] = Field(default_factory=list)
    estimated_zones: List[LiquidationZone] = Field(default_factory=list)
    unavailable_exchanges: List[UnavailableFeedInfo] = Field(default_factory=list)
    recent_events: List[LiquidationEventResponse] = Field(default_factory=list)
    page: int = 1
    page_size: int = 50
    total_reported: int = 0
    disclaimer: str = (
        "Exchange-reported events and estimated liquidation zones are strictly separated. "
        "Estimated zones are mathematical approximations based on leverage tiers and current price."
    )
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Pressure
# ---------------------------------------------------------------------------

class PressureIndicator(BaseModel):
    name: str
    raw_metric: Optional[str] = None
    value: float
    score: float
    weight: float
    contribution: float
    signal: str
    status: DataStatus = DataStatus.LIVE


class PressureAnalysisResponse(BaseResponse):
    symbol: str
    exchange: str = "aggregated"
    buying_score: float = 50.0
    selling_score: float = 50.0
    score: float = 50.0
    net_score: float = 0.0
    direction: str = PressureDirection.NEUTRAL_MIXED.value
    strength: float = 0.0
    indicators: List[PressureIndicator] = Field(default_factory=list)
    indicators_detail: Dict[str, Any] = Field(default_factory=dict)
    confidence: float = 0.0
    explanation: str = ""
    disclaimer: str = (
        "Indicator scores reflect relative market conditions, not predictions or financial advice."
    )
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Squeeze
# ---------------------------------------------------------------------------

class SqueezeCondition(BaseModel):
    name: str
    status: ConditionStatus = ConditionStatus.NOT_MET
    state: ConditionState = ConditionState.FALSE
    met: bool = False
    measured_value: Optional[float] = None
    metric_value: Optional[str] = None
    threshold: Optional[float] = None
    threshold_display: Optional[str] = None
    source: str = "aggregated"
    freshness_seconds: Optional[float] = None
    timestamp: Optional[datetime] = None
    description: str


class SignalStrengthComponent(BaseModel):
    name: str
    weight: float
    normalized_score: float
    weighted_contribution: float
    is_available: bool = True
    note: str = ""


class SqueezeAnalysisResponse(BaseResponse):
    symbol: str
    squeeze_potential: bool = False
    squeeze_confirmed: bool = False
    conditions_met: int = 0
    conditions_total: int = 6
    strength: float = 0.0
    approved_threshold: float = 65.0
    net_score: Optional[float] = None
    conflicting_net_score_risk: Optional[str] = None
    strength_breakdown: List[SignalStrengthComponent] = Field(default_factory=list)
    conditions: List[SqueezeCondition] = Field(default_factory=list)
    supporting_evidence: List[str] = Field(default_factory=list)
    contradicting_evidence: List[str] = Field(default_factory=list)
    assessment: str = "No short-squeeze conditions detected."
    explanation: str = ""
    lifecycle_status: EventLifecycleState = EventLifecycleState.MONITORING
    active_event_id: Optional[str] = None
    reason_code: Optional[str] = None
    long_entry_confirmed: bool = False
    long_entry_status: str = "NOT_CONFIRMED"
    long_entry_reason: Optional[str] = None
    data_freshness_seconds: Optional[float] = None
    disclaimer: str = (
        "Squeeze detection evaluates structural conditions only and never claims a squeeze is guaranteed or actively occurring."
    )
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

class SignalResponse(BaseResponse):
    id: Optional[int] = None
    symbol: str
    exchange: str = "aggregated"
    timestamp: Optional[datetime] = None
    signal_type: str
    direction: str = PressureDirection.NEUTRAL_MIXED.value
    previous_direction: Optional[str] = None
    strength: float = 0.0
    score: float = 50.0
    indicators: Optional[Dict[str, Any]] = None
    explanation: Optional[str] = None
    data_quality: DataStatus = DataStatus.LIVE
    resolved_at: Optional[datetime] = None
    resolution_note: Optional[str] = None
    duration_seconds: Optional[float] = None
    event_id: Optional[str] = None
    approved_threshold: Optional[float] = None
    lifecycle_status: Optional[str] = None
    long_entry_status: Optional[str] = None
    invalidation_reason: Optional[str] = None


class SignalHistoryResponse(BaseResponse):
    symbol: str
    signals: List[SignalResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 50
    pages: int = 1


# ---------------------------------------------------------------------------
# AI Explain
# ---------------------------------------------------------------------------

class AIExplainRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)
    symbol: str = "BTCUSDT"
    exchange: Optional[str] = None


class AIExplainResponse(BaseResponse):
    question: str
    symbol: str
    answer: str
    sources: List[str] = Field(default_factory=list)
    missing_data: List[str] = Field(default_factory=list)
    confidence: float = 0.0
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

class HistoryPointResponse(BaseResponse):
    timestamp: Optional[datetime] = None
    exchange: Optional[str] = None
    price: Optional[float] = None
    volume: Optional[float] = None
    open_interest: Optional[float] = None
    open_interest_value: Optional[float] = None
    funding_rate: Optional[float] = None


class HistoryResponse(BaseResponse):
    symbol: str
    exchange: Optional[str] = None
    interval: str = "1h"
    data: List[HistoryPointResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 100


# ---------------------------------------------------------------------------
# Data Health
# ---------------------------------------------------------------------------

class DataHealthItem(BaseResponse):
    exchange: str
    symbol: str
    has_price: bool = False
    has_volume: bool = False
    has_oi: bool = False
    has_funding: bool = False
    has_liquidations: bool = False
    has_orderbook: bool = False
    has_klines: bool = False
    last_update: Optional[datetime] = None
    age_seconds: Optional[float] = None
    error_count: int = 0


class DataHealthResponse(BaseResponse):
    items: List[DataHealthItem] = Field(default_factory=list)
    exchanges: List[ExchangeStatusResponse] = Field(default_factory=list)
    overall_health: float = 0.0
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

class WSMarketUpdate(BaseModel):
    type: str = "market_update"
    data: Dict[str, Any] = Field(default_factory=dict)
    timestamp: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Error
# ---------------------------------------------------------------------------

class ErrorResponse(BaseModel):
    detail: str
    status_code: int = 500


# ---------------------------------------------------------------------------
# Signal Validation, Event Lifecycle, Audit & Threshold Optimization
# ---------------------------------------------------------------------------

class RuleCheckResult(BaseModel):
    rule: str
    passed: bool
    detail: str


class LongEntryEvaluation(BaseModel):
    confirmed: bool = False
    status: str = "NOT_CONFIRMED"
    net_score: Optional[float] = None
    momentum_15m_pct: Optional[float] = None
    spread_pct: Optional[float] = None
    reason: str = "Independent LONG entry requirements not evaluated."


class SignalValidationResponse(BaseResponse):
    symbol: str
    exchange: str = "aggregated"
    squeeze_confirmed: bool = False
    decision: str = "REJECTED"  # CONFIRMED, REJECTED, ACTIVE_DUPLICATE_SUPPRESSED
    reason_code: str = ValidationReasonCode.CONDITIONS_NOT_SATISFIED.value
    explanation: str = ""

    signal_strength: float = 0.0
    approved_threshold: float = 65.0
    net_score: float = 0.0
    conflicting_net_score_risk: Optional[str] = None

    conditions_passed: int = 0
    conditions_total: int = 6
    conditions: List[SqueezeCondition] = Field(default_factory=list)
    strength_breakdown: List[SignalStrengthComponent] = Field(default_factory=list)
    rule_checks: List[RuleCheckResult] = Field(default_factory=list)

    active_event_id: Optional[str] = None
    lifecycle_status: EventLifecycleState = EventLifecycleState.MONITORING
    duplicate_suppressed: bool = False
    cooldown_remaining_seconds: float = 0.0

    long_entry: LongEntryEvaluation = Field(default_factory=LongEntryEvaluation)

    data_freshness_seconds: Optional[float] = None
    data_quality_valid: bool = False
    data_sources: List[str] = Field(default_factory=list)
    timestamp: Optional[datetime] = None


class SqueezeEventResponse(BaseResponse):
    event_id: str
    symbol: str
    exchange: str = "aggregated"
    timeframe: str = "24h"
    status: str
    signal_strength: float
    approved_threshold: float
    net_score: float = 0.0
    conditions_met: int = 6
    conditions: Dict[str, Any] = Field(default_factory=dict)
    long_entry_confirmed: bool = False
    long_entry_status: str = "NOT_CONFIRMED"
    long_entry_reason: Optional[str] = None
    confirmed_at: datetime
    updated_at: datetime
    ended_at: Optional[datetime] = None
    invalidation_reason: Optional[str] = None
    data_freshness_seconds: Optional[float] = None
    data_quality: str = "LIVE"
    lifecycle_history: List[Dict[str, Any]] = Field(default_factory=list)


class SqueezeEventListResponse(BaseResponse):
    symbol: Optional[str] = None
    events: List[SqueezeEventResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 25
    pages: int = 1


class ValidationAuditItem(BaseModel):
    id: int
    timestamp: datetime
    symbol: str
    exchange: str
    event_id: Optional[str] = None
    category: str
    decision: str
    reason_code: str
    signal_strength: float
    approved_threshold: float
    conditions_met: int
    net_score: float
    long_entry_confirmed: bool = False
    occurrence_count: int = 1
    details: Optional[Dict[str, Any]] = None


class ValidationAuditListResponse(BaseResponse):
    items: List[ValidationAuditItem] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 30
    pages: int = 1


class ScoreHistogramBin(BaseModel):
    bucket: str
    min_score: float
    max_score: float
    count: int


class RegimeStats(BaseModel):
    label: str
    count: int
    avg_strength: Optional[float] = None
    precision: Optional[float] = None


class ScoreDistributionSummary(BaseModel):
    total_qualifying_events: int = 0
    evaluated_outcomes_count: int = 0
    min_strength: Optional[float] = None
    max_strength: Optional[float] = None
    avg_strength: Optional[float] = None
    median_strength: Optional[float] = None
    p10: Optional[float] = None
    p25: Optional[float] = None
    p50: Optional[float] = None
    p75: Optional[float] = None
    p90: Optional[float] = None
    histogram: List[ScoreHistogramBin] = Field(default_factory=list)
    by_coin: List[RegimeStats] = Field(default_factory=list)
    by_exchange: List[RegimeStats] = Field(default_factory=list)
    by_timeframe: List[RegimeStats] = Field(default_factory=list)
    by_volatility_regime: List[RegimeStats] = Field(default_factory=list)
    by_market_direction: List[RegimeStats] = Field(default_factory=list)
    coverage_note: str = ""


class ThresholdBacktestMetric(BaseModel):
    threshold: int
    total_qualifying_signals: int = 0
    evaluated_signals: int = 0
    successful_outcomes: int = 0
    unsuccessful_outcomes: int = 0
    precision: Optional[float] = None
    false_positive_rate: Optional[float] = None
    missed_qualifying_opportunities: int = 0
    avg_mfe_pct: Optional[float] = None
    avg_mae_pct: Optional[float] = None
    avg_move_5m_pct: Optional[float] = None
    avg_move_15m_pct: Optional[float] = None
    avg_move_30m_pct: Optional[float] = None
    avg_move_60m_pct: Optional[float] = None
    outcome_consistency: Optional[float] = None
    composite_robustness_score: Optional[float] = None
    by_coin: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    by_timeframe: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class WalkForwardFoldResult(BaseModel):
    fold: int
    train_size: int
    test_size: int
    selected_threshold: int
    train_precision: Optional[float] = None
    test_precision: Optional[float] = None
    test_fpr: Optional[float] = None
    chronological_integrity_ok: bool = True


class WalkForwardSummary(BaseModel):
    status: str = "INSUFFICIENT_DATA"
    train_count: int = 0
    validation_count: int = 0
    test_count: int = 0
    recommended_threshold: Optional[int] = None
    out_of_sample_precision: Optional[float] = None
    out_of_sample_fpr: Optional[float] = None
    regime_consistency: Optional[float] = None
    overfitting_risk: str = "UNKNOWN"
    no_lookahead_verified: bool = True
    folds: List[WalkForwardFoldResult] = Field(default_factory=list)
    note: str = ""


class ThresholdOptimizationReport(BaseResponse):
    status: str = "INSUFFICIENT_HISTORICAL_DATA"  # READY, INSUFFICIENT_HISTORICAL_DATA, NO_RELIABLE_THRESHOLD
    backtest_version: str = "v1.0"
    current_approved_threshold: float = 65.0
    recommended_threshold: Optional[float] = None
    pending_user_approval: bool = False
    is_optimization_running: bool = False
    optimization_timestamp: Optional[datetime] = None

    sample_size_warning: Optional[str] = None
    historical_coverage_note: str = ""
    recommendation_explanation: str = ""
    causation_disclaimer: str = (
        "Historical outcomes show statistical association with execution-cost deductions "
        "(taker fee + slippage), NOT causal proof that every upward move was caused by a Short Squeeze."
    )

    distribution: ScoreDistributionSummary = Field(default_factory=ScoreDistributionSummary)
    threshold_results: List[ThresholdBacktestMetric] = Field(default_factory=list)
    walk_forward: WalkForwardSummary = Field(default_factory=WalkForwardSummary)
    execution_assumptions: Dict[str, Any] = Field(default_factory=dict)


class ThresholdChangeHistoryItem(BaseModel):
    id: int
    previous_threshold: float
    new_threshold: float
    approval_status: str
    approved_by: str
    backtest_version: Optional[str] = None
    rationale: Optional[str] = None
    timestamp: datetime


class ThresholdConfigResponse(BaseResponse):
    approved_threshold: float = 65.0
    recommended_threshold: Optional[float] = None
    optimization_status: str = "INSUFFICIENT_HISTORICAL_DATA"
    backtest_version: Optional[str] = None
    last_optimized_at: Optional[datetime] = None
    history: List[ThresholdChangeHistoryItem] = Field(default_factory=list)


class ThresholdApproveRequest(BaseModel):
    threshold: float = Field(..., ge=0.0, le=100.0)
    approved_by: str = Field("user", min_length=1, max_length=64)
    rationale: Optional[str] = Field(None, max_length=500)


# ---------------------------------------------------------------------------
# Full 6-Condition Parameter Optimization, Versioning & Rollback
# ---------------------------------------------------------------------------

class LiveSqueezeParameters(BaseModel):
    """Complete live parameter configuration covering all 6 mandatory conditions,
    Signal Strength component weights, and minimum Signal Strength threshold."""

    funding_threshold: float = -0.0003
    price_change_threshold_pct: float = 1.5
    price_timeframe: str = "24h"
    volume_spike_threshold: float = 1.5
    orderbook_bid_threshold: float = 0.58
    short_liq_dominance_threshold: float = 0.60
    oi_change_threshold_pct: float = 2.0
    oi_direction: str = "POSITIVE"  # POSITIVE (buildup) or NEGATIVE (unwinding)
    oi_lookback_minutes: int = 60

    weight_funding: float = 0.22
    weight_oi: float = 0.20
    weight_price: float = 0.18
    weight_volume: float = 0.14
    weight_orderbook: float = 0.13
    weight_short_liq: float = 0.13

    min_signal_strength: float = 65.0


class HistoricalDataAuditSummary(BaseModel):
    total_observations: int = 0
    evaluated_outcomes_count: int = 0
    observations_with_60m_coverage_count: int = 0
    live_collector_observations: int = 0
    reconstructed_bar_observations: int = 0
    complete_all_6_conditions_count: int = 0
    complete_6_evaluated_count: int = 0
    complete_6_pending_forward_count: int = 0
    excluded_invalid_timestamp_count: int = 0
    excluded_insufficient_coverage_count: int = 0
    backfill_progress_pct: float = 0.0
    last_successful_evaluation_at: Optional[datetime] = None
    date_start: Optional[datetime] = None
    date_end: Optional[datetime] = None
    funding_coverage_pct: float = 0.0
    price_coverage_pct: float = 0.0
    volume_coverage_pct: float = 0.0
    oi_coverage_pct: float = 0.0
    orderbook_coverage_pct: float = 0.0
    liquidation_coverage_pct: float = 0.0
    missing_data_limitations: List[str] = Field(default_factory=list)


class CompleteObservationDiagnostic(BaseModel):
    id: int
    obs_key: str
    symbol: str
    exchange: str
    origin: str
    timestamp: datetime
    effective_eval_timestamp: datetime
    candle_open_timestamp: Optional[datetime] = None
    price: float
    signal_strength: Optional[float] = None
    conditions_met_baseline: int = 0
    eval_status: str = "PENDING"
    outcome_evaluated: bool = False
    outcome_5m_pct: Optional[float] = None
    outcome_15m_pct: Optional[float] = None
    outcome_30m_pct: Optional[float] = None
    outcome_60m_pct: Optional[float] = None
    mfe_pct: Optional[float] = None
    mae_pct: Optional[float] = None
    outcome_source: Optional[str] = None
    outcome_evaluated_at: Optional[datetime] = None
    diagnostic_reason: str = ""


class HistoricalBackfillItem(BaseModel):
    id: int
    symbol: str
    origin: str
    timestamp: datetime
    action: str  # EVALUATED, REPAIRED, SKIPPED_VALID, SKIPPED_PENDING, SKIPPED_INSUFFICIENT_COVERAGE, FAILED
    eval_status: str
    outcome_60m_pct: Optional[float] = None
    diagnostic: str = ""


class HistoricalBackfillResponse(BaseResponse):
    dry_run: bool = False
    total_inspected: int = 0
    evaluated_count: int = 0
    repaired_count: int = 0
    skipped_valid_count: int = 0
    skipped_pending_count: int = 0
    skipped_insufficient_coverage_count: int = 0
    failed_count: int = 0
    evaluated_at: Optional[datetime] = None
    logs: List[HistoricalBackfillItem] = Field(default_factory=list)


class ConditionCandidateMetric(BaseModel):
    candidate_label: str
    candidate_value: float
    direction: Optional[str] = None
    triggered_count: int = 0
    evaluated_count: int = 0
    successful_outcomes: int = 0
    precision: Optional[float] = None
    false_positive_rate: Optional[float] = None
    missed_opportunities: int = 0
    signal_frequency_pct: float = 0.0
    avg_mfe_pct: Optional[float] = None
    avg_mae_pct: Optional[float] = None
    robustness_score: Optional[float] = None


class ConditionParameterAnalysis(BaseModel):
    condition_name: str
    display_name: str
    current_value: str
    recommended_value: Optional[str] = None
    status: str = "INSUFFICIENT_HISTORICAL_DATA"  # OPTIMIZED, RETAIN_CURRENT, INSUFFICIENT_HISTORICAL_DATA
    observations_available: int = 0
    is_too_strict_or_loose: str = "UNKNOWN"
    candidates_tested: List[ConditionCandidateMetric] = Field(default_factory=list)
    rationale: str = ""


class JointComboResult(BaseModel):
    rank: int
    params: Dict[str, Any] = Field(default_factory=dict)
    coverage_mode: str = "ALL_6_CONDITIONS"  # ALL_6_CONDITIONS or 4_OBSERVABLE_FEEDS_RESEARCH
    triggered_events: int = 0
    evaluated_events: int = 0
    successful_outcomes: int = 0
    unsuccessful_outcomes: int = 0
    precision: Optional[float] = None
    false_positive_rate: Optional[float] = None
    missed_opportunities: int = 0
    signal_frequency_pct: float = 0.0
    avg_mfe_pct: Optional[float] = None
    avg_mae_pct: Optional[float] = None
    avg_move_5m_pct: Optional[float] = None
    avg_move_15m_pct: Optional[float] = None
    avg_move_30m_pct: Optional[float] = None
    avg_move_60m_pct: Optional[float] = None
    avg_time_to_favorable_min: Optional[float] = None
    avg_time_to_adverse_min: Optional[float] = None
    oos_precision: Optional[float] = None
    oos_fpr: Optional[float] = None
    composite_score: Optional[float] = None
    regime_breakdown: List[RegimeStats] = Field(default_factory=list)


class WeightSchemeResult(BaseModel):
    scheme_name: str
    weights: Dict[str, float] = Field(default_factory=dict)
    evaluated_events: int = 0
    win_mean_strength: Optional[float] = None
    loss_mean_strength: Optional[float] = None
    strength_separation: Optional[float] = None
    top_quartile_precision: Optional[float] = None
    oos_separation: Optional[float] = None
    selected: bool = False


class ParameterComparisonRow(BaseModel):
    parameter: str
    current_value: str
    research_candidate_value: Optional[str] = None
    approved_recommended_value: Optional[str] = None
    recommended_value: str
    approval_status: str = "RETAINED_BASELINE"
    difference: str
    events_evaluated: int = 0
    oos_precision: Optional[float] = None
    false_positive_rate: Optional[float] = None
    signal_frequency: str = "—"
    rationale: str = ""
    limitations: str = ""


class OptimizationStageStatus(BaseModel):
    phase: int
    name: str
    status: str  # COMPLETED, SKIPPED_INSUFFICIENT_DATA, REJECTED_UNRELIABLE, PENDING
    detail: str = ""


class FullOptimizationReport(BaseResponse):
    status: str = "INSUFFICIENT_HISTORICAL_DATA"  # READY_FOR_APPROVAL, NO_CHANGE_NEEDED, INSUFFICIENT_HISTORICAL_DATA, REJECTED_UNRELIABLE
    optimization_version: str = "opt-v2.0"
    optimization_timestamp: Optional[datetime] = None
    is_running: bool = False
    pending_user_approval: bool = False

    stages: List[OptimizationStageStatus] = Field(default_factory=list)
    data_audit: HistoricalDataAuditSummary = Field(default_factory=HistoricalDataAuditSummary)

    current_parameters: LiveSqueezeParameters = Field(default_factory=LiveSqueezeParameters)
    recommended_parameters: Optional[LiveSqueezeParameters] = None
    parameter_comparison: List[ParameterComparisonRow] = Field(default_factory=list)

    condition_analyses: List[ConditionParameterAnalysis] = Field(default_factory=list)
    joint_results: List[JointComboResult] = Field(default_factory=list)
    observable_substudy_note: Optional[str] = None
    weight_scheme_results: List[WeightSchemeResult] = Field(default_factory=list)

    threshold_report: ThresholdOptimizationReport = Field(
        default_factory=ThresholdOptimizationReport
    )
    complete_observations_diagnostics: List[CompleteObservationDiagnostic] = Field(
        default_factory=list
    )
    last_backfill_summary: Optional[Dict[str, Any]] = None
    reliability_note: str = ""


class ConfigVersionItem(BaseModel):
    id: int
    version_tag: str
    is_active: bool
    approval_status: str
    approved_by: str
    parameters: LiveSqueezeParameters
    backtest_summary: Optional[Dict[str, Any]] = None
    validation_summary: Optional[Dict[str, Any]] = None
    rationale: Optional[str] = None
    created_at: datetime


class FullConfigStateResponse(BaseResponse):
    active_version_tag: str = "baseline-v1.0"
    active_parameters: LiveSqueezeParameters = Field(default_factory=LiveSqueezeParameters)
    versions: List[ConfigVersionItem] = Field(default_factory=list)


class FullConfigApproveRequest(BaseModel):
    parameters: LiveSqueezeParameters
    approved_by: str = Field("user", min_length=1, max_length=64)
    rationale: Optional[str] = Field(None, max_length=500)
    optimization_version: Optional[str] = None
    backtest_summary: Optional[Dict[str, Any]] = None
    validation_summary: Optional[Dict[str, Any]] = None


class ConfigRollbackRequest(BaseModel):
    target_version_tag: Optional[str] = None
    approved_by: str = Field("user", min_length=1, max_length=64)
    rationale: Optional[str] = Field(None, max_length=500)


