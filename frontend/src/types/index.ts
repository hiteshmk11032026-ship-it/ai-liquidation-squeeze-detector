// TypeScript interfaces matching backend API schemas

export type DataStatus =
  | 'LIVE'
  | 'DELAYED'
  | 'STALE'
  | 'UNAVAILABLE'
  | 'ESTIMATED'
  | 'EXCHANGE_REPORTED'
  | 'SIMULATED';

export type PressureDirection =
  | 'BUYING PRESSURE HIGHER'
  | 'SELLING PRESSURE HIGHER'
  | 'NEUTRAL / MIXED CONDITIONS';

export type ConditionStatusType = 'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA';
export type ConditionStateType = 'TRUE' | 'FALSE' | 'UNKNOWN';
export type EventLifecycleStateType =
  | 'MONITORING'
  | 'QUALIFYING'
  | 'CONFIRMED'
  | 'ACTIVE'
  | 'INVALIDATED'
  | 'EXPIRED';

// --- Base ---
export interface BaseResponse {
  data_status: DataStatus;
}

// --- Health ---
export interface HealthResponse extends BaseResponse {
  status: string;
  timestamp: string;
  version: string;
  exchanges_healthy: number;
  exchanges_total: number;
  collector_running: boolean;
  ws_connections: number;
}

// --- Exchange ---
export interface ExchangeStatusResponse extends BaseResponse {
  exchange: string;
  is_healthy: boolean;
  circuit_breaker_open: boolean;
  last_success: string | null;
  last_failure: string | null;
  last_error: string | null;
  consecutive_failures: number;
  total_requests: number;
  total_errors: number;
  avg_response_ms: number | null;
  transport_mode?: string;
  ws_fallback_active?: boolean;
  rest_blocked?: boolean;
}

export interface ExchangeListResponse extends BaseResponse {
  exchanges: ExchangeStatusResponse[];
}

// --- Market Data ---
export interface MarketSnapshotResponse extends BaseResponse {
  symbol: string;
  exchange: string;
  timestamp: string | null;
  price: number | null;
  volume_24h: number | null;
  high_24h: number | null;
  low_24h: number | null;
  price_change_pct_24h: number | null;
  bid_price: number | null;
  ask_price: number | null;
  spread: number | null;
}

export interface MarketListResponse extends BaseResponse {
  symbol: string;
  markets: MarketSnapshotResponse[];
  timestamp: string | null;
}

export interface MarketOverviewItem extends BaseResponse {
  symbol: string;
  avg_price: number | null;
  total_volume_24h: number | null;
  price_change_pct_24h: number | null;
  total_open_interest_usd: number | null;
  avg_funding_rate: number | null;
  volatility_pct: number | null;
  exchanges_reporting: number;
}

export interface MarketOverviewResponse extends BaseResponse {
  markets: MarketOverviewItem[];
  timestamp: string | null;
}

// --- Klines / Candlesticks ---
export interface CandleData extends BaseResponse {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  taker_buy_volume: number | null;
  taker_sell_volume: number | null;
}

export interface KlinesResponse extends BaseResponse {
  symbol: string;
  exchange: string;
  interval: string;
  candles: CandleData[];
  timestamp: string | null;
}

// --- Order Book ---
export interface OrderBookData extends BaseResponse {
  symbol: string;
  exchange: string;
  timestamp: string | null;
  bids: [number, number][];
  asks: [number, number][];
  bid_total: number | null;
  ask_total: number | null;
  spread: number | null;
  imbalance_ratio: number | null;
}

// --- Open Interest ---
export interface OpenInterestData extends BaseResponse {
  symbol: string;
  exchange: string;
  timestamp: string | null;
  open_interest: number | null;
  open_interest_value: number | null;
}

export interface OpenInterestAggregateResponse extends BaseResponse {
  symbol: string;
  total_open_interest_value: number | null;
  exchanges: OpenInterestData[];
  timestamp: string | null;
}

// --- Funding Rate ---
export interface FundingRateData extends BaseResponse {
  symbol: string;
  exchange: string;
  timestamp: string | null;
  funding_rate: number | null;
  predicted_rate: number | null;
  annualized_rate: number | null;
  next_funding_time: string | null;
}

export interface FundingAggregateResponse extends BaseResponse {
  symbol: string;
  avg_funding_rate: number | null;
  exchanges: FundingRateData[];
  timestamp: string | null;
}

// --- Liquidations ---
export interface LiquidationEvent extends BaseResponse {
  symbol: string;
  exchange: string;
  timestamp: string | null;
  side: string;
  quantity: number | null;
  price: number | null;
  value_usd: number | null;
  is_estimated: boolean;
}

export interface LiquidationZone {
  leverage_tier: string;
  side: string;
  estimated_price: number;
  distance_pct: number;
  oi_context_usd: number | null;
  is_estimated: boolean;
  data_status: DataStatus;
  note: string;
}

export interface UnavailableFeedInfo {
  exchange: string;
  reason: string;
  data_status: DataStatus;
}

export interface LiquidationSummaryResponse extends BaseResponse {
  symbol: string;
  total_long_liquidations_usd: number;
  total_short_liquidations_usd: number;
  long_count: number;
  short_count: number;
  reported_events: LiquidationEvent[];
  estimated_zones: LiquidationZone[];
  unavailable_exchanges: UnavailableFeedInfo[];
  recent_events: LiquidationEvent[];
  page: number;
  page_size: number;
  total_reported: number;
  disclaimer: string;
  timestamp: string | null;
}

// --- Pressure Analysis ---
export interface PressureIndicator {
  name: string;
  raw_metric: string | null;
  value: number;
  score: number;
  weight: number;
  contribution: number;
  signal: string;
  status: DataStatus;
}

export interface PressureAnalysis extends BaseResponse {
  symbol: string;
  exchange: string;
  buying_score: number;
  selling_score: number;
  score: number;
  net_score?: number;
  direction: PressureDirection;
  strength: number;
  indicators: PressureIndicator[];
  indicators_detail: Record<string, PressureIndicator>;
  confidence: number;
  explanation: string;
  disclaimer: string;
  timestamp: string | null;
}

// --- Squeeze Analysis ---
export interface SqueezeCondition {
  name: string;
  status: ConditionStatusType;
  state?: ConditionStateType;
  met: boolean;
  measured_value?: number | null;
  metric_value: string | null;
  threshold?: number | null;
  threshold_display?: string | null;
  source?: string;
  freshness_seconds?: number | null;
  timestamp?: string | null;
  description: string;
}

export interface SignalStrengthComponent {
  name: string;
  weight: number;
  normalized_score: number;
  weighted_contribution: number;
  is_available: boolean;
  note: string;
}

export interface SqueezeAnalysis extends BaseResponse {
  symbol: string;
  squeeze_potential: boolean;
  squeeze_confirmed?: boolean;
  conditions_met: number;
  conditions_total: number;
  strength: number;
  approved_threshold?: number;
  net_score?: number | null;
  conflicting_net_score_risk?: string | null;
  strength_breakdown?: SignalStrengthComponent[];
  conditions: SqueezeCondition[];
  supporting_evidence: string[];
  contradicting_evidence: string[];
  assessment: string;
  explanation: string;
  lifecycle_status?: EventLifecycleStateType;
  active_event_id?: string | null;
  reason_code?: string | null;
  long_entry_confirmed?: boolean;
  long_entry_status?: string;
  long_entry_reason?: string | null;
  data_freshness_seconds?: number | null;
  disclaimer: string;
  timestamp: string | null;
}

// --- Signals ---
export interface SignalData extends BaseResponse {
  id: number | null;
  symbol: string;
  exchange: string;
  timestamp: string | null;
  signal_type: string;
  direction: string;
  previous_direction: string | null;
  strength: number;
  score: number;
  indicators: Record<string, unknown> | null;
  explanation: string | null;
  data_quality: DataStatus;
  resolved_at: string | null;
  resolution_note: string | null;
  duration_seconds: number | null;
  event_id?: string | null;
  approved_threshold?: number | null;
  lifecycle_status?: string | null;
  long_entry_status?: string | null;
  invalidation_reason?: string | null;
}

export interface SignalHistoryResponse extends BaseResponse {
  symbol: string;
  signals: SignalData[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

// --- AI Explain ---
export interface AIExplainRequest {
  question: string;
  symbol?: string;
  exchange?: string;
}

export interface AIExplanation extends BaseResponse {
  question: string;
  symbol: string;
  answer: string;
  sources: string[];
  missing_data: string[];
  confidence: number;
  timestamp: string | null;
}

// --- History ---
export interface HistoryPoint extends BaseResponse {
  timestamp: string | null;
  exchange: string | null;
  price: number | null;
  volume: number | null;
  open_interest: number | null;
  open_interest_value: number | null;
  funding_rate: number | null;
}

export interface HistoryResponse extends BaseResponse {
  symbol: string;
  exchange: string | null;
  interval: string;
  data: HistoryPoint[];
  total: number;
  page: number;
  page_size: number;
}

// --- Data Health ---
export interface DataHealthItem extends BaseResponse {
  exchange: string;
  symbol: string;
  has_price: boolean;
  has_volume: boolean;
  has_oi: boolean;
  has_funding: boolean;
  has_liquidations: boolean;
  has_orderbook: boolean;
  has_klines: boolean;
  last_update: string | null;
  age_seconds: number | null;
  error_count: number;
}

export interface DataHealthStatus extends BaseResponse {
  items: DataHealthItem[];
  exchanges: ExchangeStatusResponse[];
  overall_health: number;
  timestamp: string | null;
}

// --- Exchange Comparison ---
export interface ExchangeComparison {
  exchanges: MarketSnapshotResponse[];
  openInterest: OpenInterestData[];
  funding: FundingRateData[];
}

// --- Experimental ML Status ---
export interface MLStatusResponse {
  status: string;
  message: string;
  rows_available: number;
  rows_required: number;
  split_sizes?: { train: number; val: number; test: number } | null;
  validation_accuracy?: number | null;
  test_accuracy?: number | null;
  precision?: number | null;
  recall?: number | null;
  f1_score?: number | null;
  confusion_matrix?: number[][] | null;
  false_positive_rate?: number | null;
  false_negative_rate?: number | null;
  walk_forward_mean_accuracy?: number | null;
  is_experimental: boolean;
  disclaimer: string;
  symbol?: string;
  timestamp?: string;
  data_status: DataStatus;
}

export interface AppSettings {
  defaultSymbol: string;
  defaultExchange: string;
  refreshIntervalMs: number;
  candleInterval: '15m' | '1h' | '4h';
  showAIAssistant: boolean;
}

// --- WebSocket ---
export interface WSSymbolData {
  price: number;
  price_change_pct_24h: number | null;
  volume_24h: number | null;
  avg_funding_rate: number | null;
  buying_score: number;
  selling_score: number;
  net_score?: number;
  direction: PressureDirection;
  squeeze_potential: boolean;
  squeeze_confirmed?: boolean;
  squeeze_strength?: number;
  approved_threshold?: number;
  conditions_met: number;
  active_event_id?: string | null;
  lifecycle_status?: EventLifecycleStateType;
  long_entry_confirmed?: boolean;
  data_status: DataStatus;
}

export interface WebSocketMessage {
  type: string;
  data: {
    symbols: Record<string, WSSymbolData>;
  };
  timestamp: string;
}

// --- Centralized Signal Validation & Lifecycle ---
export interface RuleCheckResult {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface LongEntryEvaluation {
  confirmed: boolean;
  status: string;
  net_score: number | null;
  momentum_15m_pct: number | null;
  spread_pct: number | null;
  reason: string;
}

export interface SignalValidationResponse extends BaseResponse {
  symbol: string;
  exchange: string;
  squeeze_confirmed: boolean;
  decision: string;
  reason_code: string;
  explanation: string;
  signal_strength: number;
  approved_threshold: number;
  net_score: number;
  conflicting_net_score_risk: string | null;
  conditions_passed: number;
  conditions_total: number;
  conditions: SqueezeCondition[];
  strength_breakdown: SignalStrengthComponent[];
  rule_checks: RuleCheckResult[];
  active_event_id: string | null;
  lifecycle_status: EventLifecycleStateType;
  duplicate_suppressed: boolean;
  cooldown_remaining_seconds: number;
  long_entry: LongEntryEvaluation;
  data_freshness_seconds: number | null;
  data_quality_valid: boolean;
  data_sources: string[];
  timestamp: string | null;
}

export interface SqueezeEventItem extends BaseResponse {
  event_id: string;
  symbol: string;
  exchange: string;
  timeframe: string;
  status: string;
  signal_strength: number;
  approved_threshold: number;
  net_score: number;
  conditions_met: number;
  conditions: Record<string, unknown>;
  long_entry_confirmed: boolean;
  long_entry_status: string;
  long_entry_reason: string | null;
  confirmed_at: string;
  updated_at: string;
  ended_at: string | null;
  invalidation_reason: string | null;
  data_freshness_seconds: number | null;
  data_quality: string;
  lifecycle_history: Array<{
    from: string;
    to: string;
    timestamp: string;
    reason_code: string;
    note: string;
  }>;
}

export interface SqueezeEventListResponse extends BaseResponse {
  symbol: string | null;
  events: SqueezeEventItem[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ValidationAuditItem {
  id: number;
  timestamp: string;
  symbol: string;
  exchange: string;
  event_id: string | null;
  category: string;
  decision: string;
  reason_code: string;
  signal_strength: number;
  approved_threshold: number;
  conditions_met: number;
  net_score: number;
  long_entry_confirmed: boolean;
  occurrence_count: number;
  details: Record<string, unknown> | null;
}

export interface ValidationAuditListResponse extends BaseResponse {
  items: ValidationAuditItem[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

// --- Historical Distribution, Backtesting & Adaptive Threshold Discovery ---
export interface ScoreHistogramBin {
  bucket: string;
  min_score: number;
  max_score: number;
  count: number;
}

export interface RegimeStats {
  label: string;
  count: number;
  avg_strength: number | null;
  precision: number | null;
}

export interface ScoreDistributionSummary {
  total_qualifying_events: number;
  evaluated_outcomes_count: number;
  min_strength: number | null;
  max_strength: number | null;
  avg_strength: number | null;
  median_strength: number | null;
  p10: number | null;
  p25: number | null;
  p50: number | null;
  p75: number | null;
  p90: number | null;
  histogram: ScoreHistogramBin[];
  by_coin: RegimeStats[];
  by_exchange: RegimeStats[];
  by_timeframe: RegimeStats[];
  by_volatility_regime: RegimeStats[];
  by_market_direction: RegimeStats[];
  coverage_note: string;
}

export interface ThresholdBacktestMetric {
  threshold: number;
  total_qualifying_signals: number;
  evaluated_signals: number;
  successful_outcomes: number;
  unsuccessful_outcomes: number;
  precision: number | null;
  false_positive_rate: number | null;
  missed_qualifying_opportunities: number;
  avg_mfe_pct: number | null;
  avg_mae_pct: number | null;
  avg_move_5m_pct: number | null;
  avg_move_15m_pct: number | null;
  avg_move_30m_pct: number | null;
  avg_move_60m_pct: number | null;
  outcome_consistency: number | null;
  composite_robustness_score: number | null;
}

export interface WalkForwardFoldResult {
  fold: number;
  train_size: number;
  test_size: number;
  selected_threshold: number;
  train_precision: number | null;
  test_precision: number | null;
  test_fpr: number | null;
  chronological_integrity_ok: boolean;
}

export interface WalkForwardSummary {
  status: string;
  train_count: number;
  validation_count: number;
  test_count: number;
  recommended_threshold: number | null;
  out_of_sample_precision: number | null;
  out_of_sample_fpr: number | null;
  regime_consistency: number | null;
  overfitting_risk: string;
  no_lookahead_verified: boolean;
  folds: WalkForwardFoldResult[];
  note: string;
}

export interface ThresholdOptimizationReport extends BaseResponse {
  status: string;
  backtest_version: string;
  current_approved_threshold: number;
  recommended_threshold: number | null;
  pending_user_approval: boolean;
  is_optimization_running: boolean;
  optimization_timestamp: string | null;
  sample_size_warning: string | null;
  historical_coverage_note: string;
  recommendation_explanation: string;
  causation_disclaimer: string;
  distribution: ScoreDistributionSummary;
  threshold_results: ThresholdBacktestMetric[];
  walk_forward: WalkForwardSummary;
  execution_assumptions: Record<string, unknown>;
}

export interface ThresholdChangeHistoryItem {
  id: number;
  previous_threshold: number;
  new_threshold: number;
  approval_status: string;
  approved_by: string;
  backtest_version: string | null;
  rationale: string | null;
  timestamp: string;
}

export interface ThresholdConfigResponse extends BaseResponse {
  approved_threshold: number;
  recommended_threshold: number | null;
  optimization_status: string;
  backtest_version: string | null;
  last_optimized_at: string | null;
  history: ThresholdChangeHistoryItem[];
}

// --- Full 6-Condition Parameter Optimization & Versioning ---
export interface LiveSqueezeParameters {
  funding_threshold: number;
  price_change_threshold_pct: number;
  price_timeframe: string;
  volume_spike_threshold: number;
  orderbook_bid_threshold: number;
  short_liq_dominance_threshold: number;
  oi_change_threshold_pct: number;
  oi_direction: string;
  oi_lookback_minutes: number;
  weight_funding: number;
  weight_oi: number;
  weight_price: number;
  weight_volume: number;
  weight_orderbook: number;
  weight_short_liq: number;
  min_signal_strength: number;
}

export interface HistoricalDataAuditSummary {
  total_observations: number;
  evaluated_outcomes_count: number;
  observations_with_60m_coverage_count?: number;
  live_collector_observations: number;
  reconstructed_bar_observations: number;
  complete_all_6_conditions_count: number;
  complete_6_evaluated_count?: number;
  complete_6_pending_forward_count?: number;
  excluded_invalid_timestamp_count?: number;
  excluded_insufficient_coverage_count?: number;
  backfill_progress_pct?: number;
  last_successful_evaluation_at?: string | null;
  date_start: string | null;
  date_end: string | null;
  funding_coverage_pct: number;
  price_coverage_pct: number;
  volume_coverage_pct: number;
  oi_coverage_pct: number;
  orderbook_coverage_pct: number;
  liquidation_coverage_pct: number;
  missing_data_limitations: string[];
}

export interface CompleteObservationDiagnostic {
  id: number;
  obs_key: string;
  symbol: string;
  exchange: string;
  origin: string;
  timestamp: string;
  effective_eval_timestamp: string;
  candle_open_timestamp: string | null;
  price: number;
  signal_strength: number | null;
  conditions_met_baseline: number;
  eval_status: string;
  outcome_evaluated: boolean;
  outcome_5m_pct: number | null;
  outcome_15m_pct: number | null;
  outcome_30m_pct: number | null;
  outcome_60m_pct: number | null;
  mfe_pct: number | null;
  mae_pct: number | null;
  outcome_source: string | null;
  outcome_evaluated_at: string | null;
  diagnostic_reason: string;
}

export interface HistoricalBackfillItem {
  id: number;
  symbol: string;
  origin: string;
  timestamp: string;
  action: string;
  eval_status: string;
  outcome_60m_pct: number | null;
  diagnostic: string;
}

export interface HistoricalBackfillResponse extends BaseResponse {
  dry_run: boolean;
  total_inspected: number;
  evaluated_count: number;
  repaired_count: number;
  skipped_valid_count: number;
  skipped_pending_count: number;
  skipped_insufficient_coverage_count: number;
  failed_count: number;
  evaluated_at: string | null;
  logs: HistoricalBackfillItem[];
}

export interface ConditionCandidateMetric {
  candidate_label: string;
  candidate_value: number;
  direction: string | null;
  triggered_count: number;
  evaluated_count: number;
  successful_outcomes: number;
  precision: number | null;
  false_positive_rate: number | null;
  missed_opportunities: number;
  signal_frequency_pct: number;
  avg_mfe_pct: number | null;
  avg_mae_pct: number | null;
  robustness_score: number | null;
}

export interface ConditionParameterAnalysis {
  condition_name: string;
  display_name: string;
  current_value: string;
  recommended_value: string | null;
  status: string;
  observations_available: number;
  is_too_strict_or_loose: string;
  candidates_tested: ConditionCandidateMetric[];
  rationale: string;
}

export interface JointComboResult {
  rank: number;
  params: Record<string, unknown>;
  coverage_mode: string;
  triggered_events: number;
  evaluated_events: number;
  successful_outcomes: number;
  unsuccessful_outcomes: number;
  precision: number | null;
  false_positive_rate: number | null;
  missed_opportunities: number;
  signal_frequency_pct: number;
  avg_mfe_pct: number | null;
  avg_mae_pct: number | null;
  avg_move_5m_pct: number | null;
  avg_move_15m_pct: number | null;
  avg_move_30m_pct: number | null;
  avg_move_60m_pct: number | null;
  avg_time_to_favorable_min: number | null;
  avg_time_to_adverse_min: number | null;
  oos_precision: number | null;
  oos_fpr: number | null;
  composite_score: number | null;
  regime_breakdown: RegimeStats[];
}

export interface WeightSchemeResult {
  scheme_name: string;
  weights: Record<string, number>;
  evaluated_events: number;
  win_mean_strength: number | null;
  loss_mean_strength: number | null;
  strength_separation: number | null;
  top_quartile_precision: number | null;
  oos_separation: number | null;
  selected: boolean;
}

export interface ParameterComparisonRow {
  parameter: string;
  current_value: string;
  research_candidate_value?: string | null;
  approved_recommended_value?: string | null;
  recommended_value: string;
  approval_status?: string;
  difference: string;
  events_evaluated: number;
  oos_precision: number | null;
  false_positive_rate: number | null;
  signal_frequency: string;
  rationale: string;
  limitations: string;
}

export interface OptimizationStageStatus {
  phase: number;
  name: string;
  status: string;
  detail: string;
}

export interface FullOptimizationReport extends BaseResponse {
  status: string;
  optimization_version: string;
  optimization_timestamp: string | null;
  is_running: boolean;
  pending_user_approval: boolean;
  stages: OptimizationStageStatus[];
  data_audit: HistoricalDataAuditSummary;
  current_parameters: LiveSqueezeParameters;
  recommended_parameters: LiveSqueezeParameters | null;
  parameter_comparison: ParameterComparisonRow[];
  condition_analyses: ConditionParameterAnalysis[];
  joint_results: JointComboResult[];
  observable_substudy_note: string | null;
  weight_scheme_results: WeightSchemeResult[];
  threshold_report: ThresholdOptimizationReport;
  complete_observations_diagnostics?: CompleteObservationDiagnostic[];
  last_backfill_summary?: Record<string, unknown> | null;
  reliability_note: string;
}

export interface ConfigVersionItem {
  id: number;
  version_tag: string;
  is_active: boolean;
  approval_status: string;
  approved_by: string;
  parameters: LiveSqueezeParameters;
  backtest_summary: Record<string, unknown> | null;
  validation_summary: Record<string, unknown> | null;
  rationale: string | null;
  created_at: string;
}

export interface FullConfigStateResponse extends BaseResponse {
  active_version_tag: string;
  active_parameters: LiveSqueezeParameters;
  versions: ConfigVersionItem[];
}

export interface ReconstructHistoricalResponse {
  symbols_processed: number;
  reconstructed_bars: number;
  newly_inserted: number;
  errors: string[];
}
