"""Historical Data Intelligence, Distribution, Event Backtesting, Walk-Forward & Adaptive Threshold Discovery.

Strictly chronological, zero look-ahead bias, pure-Python statistical core (no native DLL dependency
so it runs reliably in restricted Application Control environments), and non-blocking async execution.
"""

from __future__ import annotations

import asyncio
import json
import math
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, select

from app.analytics.outcome_evaluator import evaluate_observation_forward_outcome, normalize_utc
from app.analytics.validation import validation_engine
from app.core.config import settings
from app.core.logging_config import get_logger
from app.database.session import async_session_factory
from app.models.models import (
    CandleHistory,
    MarketSnapshot,
    QualifyingSqueezeSnapshot,
    ThresholdChangeHistory,
    ThresholdConfigState,
)
from app.schemas.schemas import (
    DataStatus,
    RegimeStats,
    ScoreDistributionSummary,
    ScoreHistogramBin,
    ThresholdBacktestMetric,
    ThresholdChangeHistoryItem,
    ThresholdConfigResponse,
    ThresholdOptimizationReport,
    WalkForwardFoldResult,
    WalkForwardSummary,
)

logger = get_logger(__name__)

BACKTEST_VERSION = "v1.0-chronological"


# ---------------------------------------------------------------------------
# Pure Python quantitative helpers (zero native DLL risk)
# ---------------------------------------------------------------------------

def _percentile(sorted_vals: List[float], pct: float) -> Optional[float]:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 3)
    d0 = sorted_vals[int(f)] * (c - k)
    d1 = sorted_vals[int(c)] * (k - f)
    return round(d0 + d1, 3)


def is_successful_squeeze_outcome(ev: Dict[str, Any]) -> Optional[bool]:
    """
    Predefined objective success criteria WITH realistic execution costs (taker fee + slippage).
    Returns True (successful), False (unsuccessful), or None if forward outcomes not yet available.
    Note: Association within historical horizon != causal proof of Short Squeeze causation.
    """
    cost_pct = (2.0 * (settings.BACKTEST_TAKER_FEE_BPS + settings.BACKTEST_SLIPPAGE_BPS)) / 100.0
    mfe = ev.get("mfe_pct")
    mae = ev.get("mae_pct")
    ret30 = ev.get("outcome_30m_pct")
    ret60 = ev.get("outcome_60m_pct")
    ret15 = ev.get("outcome_15m_pct")

    horizon_ret = ret30 if ret30 is not None else (ret60 if ret60 is not None else ret15)
    if mfe is None and horizon_ret is None:
        return None

    eff_mfe = (float(mfe) - cost_pct) if mfe is not None else (float(horizon_ret) - cost_pct)
    eff_mae = (float(mae) - cost_pct) if mae is not None else 0.0
    eff_ret = (float(horizon_ret) - cost_pct) if horizon_ret is not None else eff_mfe

    if eff_mae <= settings.BACKTEST_ADVERSE_STOP_PCT:
        return False
    return bool(
        eff_mfe >= settings.BACKTEST_SUCCESS_MIN_NET_RETURN_PCT
        or eff_ret >= settings.BACKTEST_SUCCESS_MIN_NET_RETURN_PCT
    )


def deduplicate_chronological_events(
    events: List[Dict[str, Any]], min_gap_seconds: int = 300
) -> List[Dict[str, Any]]:
    """Sort events strictly chronologically and eliminate duplicate event_id or <5m overlapping symbol records."""
    ordered = sorted(events, key=lambda e: e["timestamp"])
    seen_ids = set()
    last_ts_by_sym: Dict[str, datetime] = {}
    clean: List[Dict[str, Any]] = []

    for ev in ordered:
        eid = ev.get("event_id")
        if eid and eid in seen_ids:
            continue
        ts = ev["timestamp"]
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        sym = str(ev.get("symbol", "UNKNOWN")).upper()
        prev_ts = last_ts_by_sym.get(sym)
        if prev_ts is not None and (ts - prev_ts).total_seconds() < min_gap_seconds:
            continue
        if eid:
            seen_ids.add(eid)
        last_ts_by_sym[sym] = ts
        ev_copy = dict(ev)
        ev_copy["timestamp"] = ts
        clean.append(ev_copy)
    return clean


# ---------------------------------------------------------------------------
# Section 7: Historical Signal Strength Distribution
# ---------------------------------------------------------------------------

def compute_score_distribution(events: List[Dict[str, Any]]) -> ScoreDistributionSummary:
    """Analyze Signal Strength distribution across all genuine 6/6 historical occurrences."""
    clean = deduplicate_chronological_events(events)
    if not clean:
        return ScoreDistributionSummary(
            total_qualifying_events=0,
            evaluated_outcomes_count=0,
            coverage_note=(
                "No historical 6/6 Short-Squeeze qualifying events recorded yet. "
                "The Historical Data Intelligence Engine records events automatically when all 6 conditions hold."
            ),
        )

    strengths = sorted(float(e["signal_strength"]) for e in clean if e.get("signal_strength") is not None)
    eval_flags = [is_successful_squeeze_outcome(e) for e in clean]
    eval_cnt = sum(1 for x in eval_flags if x is not None)

    bins_spec = [
        ("0-50", 0.0, 50.0),
        ("50-55", 50.0, 55.0),
        ("55-60", 55.0, 60.0),
        ("60-65", 60.0, 65.0),
        ("65-70", 65.0, 70.0),
        ("70-75", 70.0, 75.0),
        ("75-80", 75.0, 80.0),
        ("80-85", 80.0, 85.0),
        ("85-90", 85.0, 90.0),
        ("90-95", 90.0, 95.0),
        ("95-100", 95.0, 100.01),
    ]
    histogram: List[ScoreHistogramBin] = []
    for label, lo, hi in bins_spec:
        cnt = sum(1 for s in strengths if lo <= s < hi)
        histogram.append(ScoreHistogramBin(bucket=label, min_score=lo, max_score=min(100.0, hi), count=cnt))

    def _group_stats(field: str, default_val: str) -> List[RegimeStats]:
        buckets: Dict[str, List[Dict[str, Any]]] = {}
        for e in clean:
            k = str(e.get(field) or default_val)
            buckets.setdefault(k, []).append(e)
        res: List[RegimeStats] = []
        for k, group in sorted(buckets.items(), key=lambda x: -len(x[1])):
            g_scores = [float(x["signal_strength"]) for x in group if x.get("signal_strength") is not None]
            g_outcomes = [is_successful_squeeze_outcome(x) for x in group]
            valid_out = [o for o in g_outcomes if o is not None]
            prec = round(sum(1 for o in valid_out if o) / len(valid_out), 4) if valid_out else None
            res.append(
                RegimeStats(
                    label=k,
                    count=len(group),
                    avg_strength=round(sum(g_scores) / len(g_scores), 2) if g_scores else None,
                    precision=prec,
                )
            )
        return res

    return ScoreDistributionSummary(
        total_qualifying_events=len(clean),
        evaluated_outcomes_count=eval_cnt,
        min_strength=round(strengths[0], 2) if strengths else None,
        max_strength=round(strengths[-1], 2) if strengths else None,
        avg_strength=round(sum(strengths) / len(strengths), 2) if strengths else None,
        median_strength=round(statistics.median(strengths), 2) if strengths else None,
        p10=_percentile(strengths, 10),
        p25=_percentile(strengths, 25),
        p50=_percentile(strengths, 50),
        p75=_percentile(strengths, 75),
        p90=_percentile(strengths, 90),
        histogram=histogram,
        by_coin=_group_stats("symbol", "UNKNOWN"),
        by_exchange=_group_stats("exchange", "aggregated"),
        by_timeframe=_group_stats("timeframe", "24h"),
        by_volatility_regime=_group_stats("volatility_regime", "MEDIUM"),
        by_market_direction=_group_stats("market_direction", "NEUTRAL"),
        coverage_note=(
            f"Analyzed {len(clean)} deduplicated 6/6 historical squeeze events "
            f"({eval_cnt} with complete 60m chronological forward price windows)."
        ),
    )


# ---------------------------------------------------------------------------
# Section 8: Event-Based Backtesting Engine across Candidate Thresholds
# ---------------------------------------------------------------------------

def _evaluate_single_threshold(
    events: List[Dict[str, Any]],
    threshold: int,
    total_successful_pool: int,
    total_evaluated_pool: int,
) -> ThresholdBacktestMetric:
    qual = [e for e in events if float(e.get("signal_strength", 0.0)) >= threshold]
    if not qual:
        return ThresholdBacktestMetric(
            threshold=threshold,
            total_qualifying_signals=0,
            missed_qualifying_opportunities=total_successful_pool,
        )

    evaluated: List[Tuple[Dict[str, Any], bool]] = []
    for e in qual:
        out = is_successful_squeeze_outcome(e)
        if out is not None:
            evaluated.append((e, out))

    tp = sum(1 for _, ok in evaluated if ok)
    fp = sum(1 for _, ok in evaluated if not ok)
    n_eval = len(evaluated)
    missed = max(0, total_successful_pool - tp)

    precision = round(tp / n_eval, 4) if n_eval > 0 else None
    fpr = round(fp / n_eval, 4) if n_eval > 0 else None

    def _avg_col(col: str) -> Optional[float]:
        vals = [float(e[col]) for e in qual if e.get(col) is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    # Chronological tercile outcome consistency (0..1)
    consistency: Optional[float] = None
    if n_eval >= 6:
        chunk = max(2, n_eval // 3)
        terciles = [evaluated[i : i + chunk] for i in range(0, n_eval, chunk)][:3]
        terc_prec = [
            sum(1 for _, ok in t if ok) / len(t) for t in terciles if t
        ]
        if len(terc_prec) >= 2:
            stdev = statistics.pstdev(terc_prec)
            consistency = round(max(0.0, min(1.0, 1.0 - stdev * 2.0)), 4)
        else:
            consistency = 1.0
    elif n_eval > 0:
        consistency = 0.5

    # Breakdowns by coin and timeframe
    by_coin: Dict[str, Dict[str, Any]] = {}
    for sym in sorted({str(e.get("symbol", "UNKNOWN")) for e in qual}):
        sub = [(e, is_successful_squeeze_outcome(e)) for e in qual if str(e.get("symbol")) == sym]
        sub_ev = [(e, o) for e, o in sub if o is not None]
        by_coin[sym] = {
            "count": len(sub),
            "evaluated": len(sub_ev),
            "precision": round(sum(1 for _, o in sub_ev if o) / len(sub_ev), 4) if sub_ev else None,
        }

    by_tf: Dict[str, Dict[str, Any]] = {}
    for tf in sorted({str(e.get("timeframe", "24h")) for e in qual}):
        sub = [(e, is_successful_squeeze_outcome(e)) for e in qual if str(e.get("timeframe", "24h")) == tf]
        sub_ev = [(e, o) for e, o in sub if o is not None]
        by_tf[tf] = {
            "count": len(sub),
            "evaluated": len(sub_ev),
            "precision": round(sum(1 for _, o in sub_ev if o) / len(sub_ev), 4) if sub_ev else None,
        }

    # Composite multi-objective score (NEVER optimizes return alone!)
    composite: Optional[float] = None
    if precision is not None and n_eval > 0:
        sample_cov = min(1.0, n_eval / max(5.0, 0.25 * max(1, total_evaluated_pool)))
        recall_cov = (tp / total_successful_pool) if total_successful_pool > 0 else 0.0
        cons = consistency if consistency is not None else 0.5
        raw_comp = (
            0.40 * precision
            + 0.20 * (1.0 - (fpr or 0.0))
            + 0.20 * sample_cov
            + 0.10 * cons
            + 0.10 * recall_cov
        )
        # Hard penalty if tiny sample (< 3 evaluated events)
        if n_eval < 3:
            raw_comp *= 0.45
        composite = round(raw_comp * 100.0, 2)

    return ThresholdBacktestMetric(
        threshold=threshold,
        total_qualifying_signals=len(qual),
        evaluated_signals=n_eval,
        successful_outcomes=tp,
        unsuccessful_outcomes=fp,
        precision=precision,
        false_positive_rate=fpr,
        missed_qualifying_opportunities=missed,
        avg_mfe_pct=_avg_col("mfe_pct"),
        avg_mae_pct=_avg_col("mae_pct"),
        avg_move_5m_pct=_avg_col("outcome_5m_pct"),
        avg_move_15m_pct=_avg_col("outcome_15m_pct"),
        avg_move_30m_pct=_avg_col("outcome_30m_pct"),
        avg_move_60m_pct=_avg_col("outcome_60m_pct"),
        outcome_consistency=consistency,
        composite_robustness_score=composite,
        by_coin=by_coin,
        by_timeframe=by_tf,
    )


def backtest_thresholds(
    events: List[Dict[str, Any]],
    candidate_thresholds: Optional[List[int]] = None,
) -> List[ThresholdBacktestMetric]:
    clean = deduplicate_chronological_events(events)
    candidates = candidate_thresholds or settings.BACKTEST_CANDIDATE_THRESHOLDS
    evaluated_all = [is_successful_squeeze_outcome(e) for e in clean]
    total_eval = sum(1 for o in evaluated_all if o is not None)
    total_succ = sum(1 for o in evaluated_all if o is True)
    return [
        _evaluate_single_threshold(clean, t, total_succ, total_eval)
        for t in candidates
    ]


# ---------------------------------------------------------------------------
# Section 9 & 10: Chronological Walk-Forward & Adaptive Threshold Discovery
# ---------------------------------------------------------------------------

def run_walk_forward_and_optimize(
    events: List[Dict[str, Any]],
    current_approved_threshold: float = 65.0,
    min_events_required: Optional[int] = None,
) -> ThresholdOptimizationReport:
    """
    Deterministic pure-Python backtesting + chronological Train/Val/Test + Walk-Forward +
    Adaptive Threshold Discovery Engine.
    - Strictly prevents look-ahead bias (max(train_ts) < min(val_ts) < min(test_ts)).
    - Never manufactures an optimal threshold when data is insufficient or unreliable.
    - Never mutates the live threshold automatically; marks pending_user_approval=True.
    """
    now = datetime.now(timezone.utc)
    min_req = (
        min_events_required
        if min_events_required is not None
        else settings.OPTIMIZER_MIN_EVENTS_REQUIRED
    )
    clean = deduplicate_chronological_events(events)
    dist = compute_score_distribution(clean)

    # Filter evaluated events chronologically for outcome-based backtesting & walk-forward
    eval_events = [e for e in clean if is_successful_squeeze_outcome(e) is not None]
    all_threshold_metrics = backtest_thresholds(clean)

    exec_assumptions = {
        "evaluation_windows_min": settings.BACKTEST_EVAL_WINDOWS_MINUTES,
        "taker_fee_bps_per_side": settings.BACKTEST_TAKER_FEE_BPS,
        "slippage_bps_per_side": settings.BACKTEST_SLIPPAGE_BPS,
        "round_trip_cost_pct": round(
            2.0 * (settings.BACKTEST_TAKER_FEE_BPS + settings.BACKTEST_SLIPPAGE_BPS) / 100.0, 3
        ),
        "success_net_target_pct": settings.BACKTEST_SUCCESS_MIN_NET_RETURN_PCT,
        "adverse_stop_limit_pct": settings.BACKTEST_ADVERSE_STOP_PCT,
        "min_events_required": min_req,
    }

    if len(eval_events) < min_req:
        wf = WalkForwardSummary(
            status="INSUFFICIENT_DATA",
            train_count=len(eval_events),
            validation_count=0,
            test_count=0,
            no_lookahead_verified=True,
            note=(
                f"INSUFFICIENT HISTORICAL DATA: Found {len(eval_events)} evaluated 6/6 events "
                f"(need at least {min_req} to run reliable Train/Val/Test walk-forward validation)."
            ),
        )
        return ThresholdOptimizationReport(
            status="INSUFFICIENT_HISTORICAL_DATA",
            backtest_version=BACKTEST_VERSION,
            current_approved_threshold=current_approved_threshold,
            recommended_threshold=None,
            pending_user_approval=False,
            is_optimization_running=False,
            optimization_timestamp=now,
            sample_size_warning=(
                f"INSUFFICIENT HISTORICAL DATA ({len(eval_events)}/{min_req} evaluated 6/6 events). "
                f"Retaining current approved threshold {current_approved_threshold:.0f}/100."
            ),
            historical_coverage_note=dist.coverage_note,
            recommendation_explanation=(
                f"Only {len(eval_events)} fully evaluated 6/6 historical events exist vs {min_req} minimum required. "
                "The optimizer will NOT fabricate a recommendation; existing approved threshold remains active."
            ),
            distribution=dist,
            threshold_results=all_threshold_metrics,
            walk_forward=wf,
            execution_assumptions=exec_assumptions,
            data_status=DataStatus.UNAVAILABLE if not eval_events else DataStatus.DELAYED,
        )

    # Strict chronological split: 50% Train / 25% Validation / 25% Out-of-Sample Test
    n = len(eval_events)
    tr_end = int(n * 0.50)
    va_end = int(n * 0.75)
    train_ev = eval_events[:tr_end]
    val_ev = eval_events[tr_end:va_end]
    test_ev = eval_events[va_end:]

    no_lookahead_ok = (
        max(e["timestamp"] for e in train_ev) <= min(e["timestamp"] for e in val_ev)
        and max(e["timestamp"] for e in val_ev) <= min(e["timestamp"] for e in test_ev)
    )

    # Score candidates on Train + Validation combined stability (without peeking at Test!)
    tr_metrics = {m.threshold: m for m in backtest_thresholds(train_ev)}
    va_metrics = {m.threshold: m for m in backtest_thresholds(val_ev)}

    best_thresh: Optional[int] = None
    best_combined_score = -1.0
    for t in settings.BACKTEST_CANDIDATE_THRESHOLDS:
        mt = tr_metrics[t]
        mv = va_metrics[t]
        if (
            mt.composite_robustness_score is None
            or mv.composite_robustness_score is None
            or mt.evaluated_signals < 3
            or mv.evaluated_signals < 2
        ):
            continue
        # Penalize precision collapse between Train and Validation
        p_gap = abs((mt.precision or 0.0) - (mv.precision or 0.0))
        combined = 0.55 * mt.composite_robustness_score + 0.45 * mv.composite_robustness_score - (p_gap * 25.0)
        if combined > best_combined_score:
            best_combined_score = combined
            best_thresh = t

    # Out-of-sample Test evaluation for the chosen candidate
    oos_metric = (
        _evaluate_single_threshold(
            test_ev,
            best_thresh,
            sum(1 for e in test_ev if is_successful_squeeze_outcome(e) is True),
            len(test_ev),
        )
        if best_thresh is not None
        else None
    )

    # Expanding-window walk-forward folds across chronological dataset
    wf_folds: List[WalkForwardFoldResult] = []
    min_fold_train = max(6, n // 3)
    fold_step = max(4, (n - min_fold_train) // 3)
    fold_num = 0
    for idx in range(min_fold_train, n - 2, fold_step):
        f_tr = eval_events[:idx]
        f_te = eval_events[idx : min(n, idx + fold_step)]
        if not f_tr or not f_te:
            continue
        fold_num += 1
        chrono_ok = max(e["timestamp"] for e in f_tr) <= min(e["timestamp"] for e in f_te)
        f_tr_m = [
            m for m in backtest_thresholds(f_tr)
            if m.composite_robustness_score is not None and m.evaluated_signals >= 3
        ]
        if not f_tr_m:
            continue
        f_best = max(f_tr_m, key=lambda m: m.composite_robustness_score or -1.0)
        f_te_eval = _evaluate_single_threshold(
            f_te,
            f_best.threshold,
            sum(1 for e in f_te if is_successful_squeeze_outcome(e) is True),
            len(f_te),
        )
        wf_folds.append(
            WalkForwardFoldResult(
                fold=fold_num,
                train_size=len(f_tr),
                test_size=len(f_te),
                selected_threshold=f_best.threshold,
                train_precision=f_best.precision,
                test_precision=f_te_eval.precision,
                test_fpr=f_te_eval.false_positive_rate,
                chronological_integrity_ok=chrono_ok,
            )
        )
        if not chrono_ok:
            no_lookahead_ok = False

    fold_precs = [f.test_precision for f in wf_folds if f.test_precision is not None]
    regime_cons = (
        round(max(0.0, 1.0 - statistics.pstdev(fold_precs)), 4)
        if len(fold_precs) >= 2
        else (1.0 if fold_precs else None)
    )

    oos_prec = oos_metric.precision if oos_metric else None
    oos_fpr = oos_metric.false_positive_rate if oos_metric else None

    is_reliable = bool(
        best_thresh is not None
        and oos_metric is not None
        and oos_metric.evaluated_signals >= 3
        and oos_prec is not None
        and oos_fpr is not None
        and oos_prec >= settings.OPTIMIZER_MIN_TEST_PRECISION
        and oos_fpr <= settings.OPTIMIZER_MAX_TEST_FPR
        and no_lookahead_ok
    )

    if is_reliable and best_thresh is not None:
        overfit_risk = (
            "LOW"
            if (regime_cons or 0.0) >= 0.75 and abs((tr_metrics[best_thresh].precision or 0.0) - (oos_prec or 0.0)) <= 0.15
            else "MODERATE"
        )
        wf_status = "VALIDATED"
        opt_status = "READY"
        pending_approval = float(best_thresh) != float(current_approved_threshold)
        overall_m = next((m for m in all_threshold_metrics if m.threshold == best_thresh), None)
        rec_expl = (
            f"Adaptive Optimizer recommends threshold {best_thresh}/100 based on {len(eval_events)} evaluated 6/6 setups: "
            f"OOS Test Precision {oos_prec:.1%} (FPR {oos_fpr:.1%}), "
            f"Full-Sample signals={overall_m.evaluated_signals if overall_m else 'N/A'}, "
            f"Missed Winning Setups={overall_m.missed_qualifying_opportunities if overall_m else 'N/A'}, "
            f"Walk-Forward Consistency={regime_cons if regime_cons is not None else 'N/A'}. "
            + (
                f"Requires explicit user approval to change live threshold from {current_approved_threshold:.0f} to {best_thresh}."
                if pending_approval
                else f"Matches current approved threshold ({current_approved_threshold:.0f}/100)."
            )
        )
        rec_val: Optional[int] = best_thresh
    else:
        overfit_risk = "HIGH"
        wf_status = "UNRELIABLE"
        opt_status = "NO_RELIABLE_THRESHOLD"
        pending_approval = False
        rec_val = None
        rec_expl = (
            f"No candidate threshold met reliability gates across out-of-sample test validation "
            f"(min OOS precision {settings.OPTIMIZER_MIN_TEST_PRECISION:.0%}, max FPR {settings.OPTIMIZER_MAX_TEST_FPR:.0%}, "
            f"best candidate OOS precision={f'{oos_prec:.1%}' if oos_prec is not None else 'N/A'}). "
            f"Retaining current approved threshold {current_approved_threshold:.0f}/100."
        )

    wf_summary = WalkForwardSummary(
        status=wf_status,
        train_count=len(train_ev),
        validation_count=len(val_ev),
        test_count=len(test_ev),
        recommended_threshold=rec_val,
        out_of_sample_precision=oos_prec,
        out_of_sample_fpr=oos_fpr,
        regime_consistency=regime_cons,
        overfitting_risk=overfit_risk,
        no_lookahead_verified=no_lookahead_ok,
        folds=wf_folds,
        note=(
            f"Chronological 50/25/25 split + {len(wf_folds)} expanding walk-forward folds verified "
            f"(no future data leakage={no_lookahead_ok})."
        ),
    )

    sample_warn = None
    if len(eval_events) < 50:
        sample_warn = (
            f"Moderate sample size ({len(eval_events)} evaluated events). Treat threshold stability cautiously as more live 6/6 setups accumulate."
        )

    return ThresholdOptimizationReport(
        status=opt_status,
        backtest_version=BACKTEST_VERSION,
        current_approved_threshold=current_approved_threshold,
        recommended_threshold=float(rec_val) if rec_val is not None else None,
        pending_user_approval=pending_approval,
        is_optimization_running=False,
        optimization_timestamp=now,
        sample_size_warning=sample_warn,
        historical_coverage_note=dist.coverage_note,
        recommendation_explanation=rec_expl,
        distribution=dist,
        threshold_results=all_threshold_metrics,
        walk_forward=wf_summary,
        execution_assumptions=exec_assumptions,
        data_status=DataStatus.LIVE,
    )


# ---------------------------------------------------------------------------
# Async Database Services (Outcome Updater, Non-Blocking Runner, Approvals)
# ---------------------------------------------------------------------------

class BacktestCoordinator:
    """Manages non-blocking historical outcome labeling, optimization, and threshold approvals."""

    def __init__(self) -> None:
        self._is_running: bool = False
        self._lock = asyncio.Lock()
        self._cached_report: Optional[ThresholdOptimizationReport] = None

    @property
    def is_running(self) -> bool:
        return self._is_running

    async def update_pending_outcomes(self) -> int:
        """
        Chronologically evaluate forward price outcomes (+5m, +15m, +30m, +60m, MFE, MAE)
        for recorded 6/6 events ONLY once >= 60m have genuinely elapsed and sufficient
        continuous forward snapshots or closed 15m candles cover the horizon.
        Never sets outcome_evaluated=True while outcome_60m_pct is NULL.
        """
        now = datetime.now(timezone.utc)
        cutoff_ready = now - timedelta(minutes=60)
        updated = 0

        try:
            async with async_session_factory() as session:
                res = await session.execute(
                    select(QualifyingSqueezeSnapshot)
                    .where(
                        QualifyingSqueezeSnapshot.outcome_evaluated.is_(False),
                        QualifyingSqueezeSnapshot.timestamp <= cutoff_ready,
                    )
                    .order_by(QualifyingSqueezeSnapshot.timestamp)
                    .limit(50)
                )
                pending = res.scalars().all()
                if not pending:
                    return 0

                async with session.begin():
                    for ev in pending:
                        t0 = normalize_utc(ev.timestamp)
                        if t0 is None or float(ev.price or 0.0) <= 0:
                            ev.eval_status = "INVALID_TIMESTAMP" if t0 is None else "INVALID_ENTRY_PRICE"
                            ev.outcome_diagnostic = "Invalid timestamp or entry price."
                            continue
                        t_end = t0 + timedelta(minutes=75)

                        snaps = (
                            await session.execute(
                                select(MarketSnapshot)
                                .where(
                                    MarketSnapshot.symbol == ev.symbol,
                                    MarketSnapshot.timestamp > t0,
                                    MarketSnapshot.timestamp <= t_end,
                                    MarketSnapshot.price.is_not(None),
                                )
                                .order_by(MarketSnapshot.timestamp)
                            )
                        ).scalars().all()

                        candles_15m = (
                            await session.execute(
                                select(CandleHistory)
                                .where(
                                    CandleHistory.symbol == ev.symbol,
                                    CandleHistory.interval == "15m",
                                    CandleHistory.timestamp >= t0 - timedelta(minutes=15),
                                    CandleHistory.timestamp <= t_end,
                                    CandleHistory.close.is_not(None),
                                )
                                .order_by(CandleHistory.timestamp)
                            )
                        ).scalars().all()

                        snap_pts = [
                            (normalize_utc(s.timestamp) or now, float(s.price))
                            for s in snaps
                            if s.price is not None and float(s.price) > 0
                        ]
                        candle_dicts = [
                            {
                                "timestamp": c.timestamp,
                                "open": c.open,
                                "high": c.high,
                                "low": c.low,
                                "close": c.close,
                                "volume": c.volume,
                                "exchange": c.exchange,
                            }
                            for c in candles_15m
                        ]
                        eval_res = evaluate_observation_forward_outcome(
                            stored_ts=t0,
                            entry_price=float(ev.price),
                            origin="LIVE_COLLECTOR",
                            direction="LONG",
                            candles_15m=candle_dicts,
                            snapshots=snap_pts,
                            now_utc=now,
                        )
                        if eval_res.outcome_evaluated:
                            ev.outcome_5m_pct = eval_res.outcome_5m_pct
                            ev.outcome_15m_pct = eval_res.outcome_15m_pct
                            ev.outcome_30m_pct = eval_res.outcome_30m_pct
                            ev.outcome_60m_pct = eval_res.outcome_60m_pct
                            ev.mfe_pct = eval_res.mfe_pct
                            ev.mae_pct = eval_res.mae_pct
                            ev.outcome_evaluated = True
                            ev.eval_status = eval_res.eval_status
                            ev.outcome_diagnostic = eval_res.diagnostic
                            ev.outcome_evaluated_at = now
                            updated += 1
                        else:
                            ev.eval_status = eval_res.eval_status
                            ev.outcome_diagnostic = eval_res.diagnostic
        except Exception as exc:
            logger.debug("Pending forward outcome update skipped: %s", exc)
        return updated

    async def _load_events_from_db(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        async with async_session_factory() as session:
            stmt = select(QualifyingSqueezeSnapshot).order_by(QualifyingSqueezeSnapshot.timestamp)
            if symbol:
                stmt = stmt.where(QualifyingSqueezeSnapshot.symbol == symbol.upper())
            rows = (await session.execute(stmt)).scalars().all()
            return [
                {
                    "event_id": r.event_id,
                    "symbol": r.symbol,
                    "exchange": r.exchange,
                    "timeframe": r.timeframe,
                    "timestamp": r.timestamp if r.timestamp.tzinfo else r.timestamp.replace(tzinfo=timezone.utc),
                    "signal_strength": r.signal_strength,
                    "net_score": r.net_score,
                    "price": r.price,
                    "volatility_regime": r.volatility_regime,
                    "market_direction": r.market_direction,
                    "outcome_5m_pct": r.outcome_5m_pct,
                    "outcome_15m_pct": r.outcome_15m_pct,
                    "outcome_30m_pct": r.outcome_30m_pct,
                    "outcome_60m_pct": r.outcome_60m_pct,
                    "mfe_pct": r.mfe_pct,
                    "mae_pct": r.mae_pct,
                }
                for r in rows
            ]

    async def run_optimization(self, symbol: Optional[str] = None) -> ThresholdOptimizationReport:
        """Run historical distribution + backtest + walk-forward + adaptive threshold optimization off event loop."""
        approved = await validation_engine.load_approved_threshold()
        async with self._lock:
            self._is_running = True
            try:
                await self.update_pending_outcomes()
                events = await self._load_events_from_db(symbol=symbol)
                report = await asyncio.to_thread(
                    run_walk_forward_and_optimize, events, approved
                )
                self._cached_report = report

                # Persist optimization metadata (NEVER auto-updates approved_threshold!)
                async with async_session_factory() as session:
                    async with session.begin():
                        cfg = (
                            await session.execute(
                                select(ThresholdConfigState).where(ThresholdConfigState.id == 1)
                            )
                        ).scalar_one_or_none()
                        if cfg is None:
                            cfg = ThresholdConfigState(
                                id=1,
                                approved_threshold=approved,
                            )
                            session.add(cfg)
                        cfg.recommended_threshold = report.recommended_threshold
                        cfg.optimization_status = report.status
                        cfg.backtest_version = report.backtest_version
                        cfg.last_optimized_at = report.optimization_timestamp
                        cfg.latest_report_json = report.model_dump_json()
                        cfg.updated_at = datetime.now(timezone.utc)
                return report
            finally:
                self._is_running = False

    async def get_latest_report(self, symbol: Optional[str] = None) -> ThresholdOptimizationReport:
        if symbol is not None or self._cached_report is None:
            # Check DB persisted report first if global
            if symbol is None:
                try:
                    async with async_session_factory() as session:
                        cfg = (
                            await session.execute(
                                select(ThresholdConfigState).where(ThresholdConfigState.id == 1)
                            )
                        ).scalar_one_or_none()
                        if cfg and cfg.latest_report_json:
                            loaded = ThresholdOptimizationReport.model_validate_json(cfg.latest_report_json)
                            loaded.current_approved_threshold = float(cfg.approved_threshold)
                            loaded.is_optimization_running = self._is_running
                            self._cached_report = loaded
                            return loaded
                except Exception:
                    pass
            return await self.run_optimization(symbol=symbol)

        approved = await validation_engine.load_approved_threshold()
        self._cached_report.current_approved_threshold = approved
        self._cached_report.is_optimization_running = self._is_running
        if self._cached_report.recommended_threshold is not None:
            self._cached_report.pending_user_approval = (
                float(self._cached_report.recommended_threshold) != float(approved)
            )
        return self._cached_report

    async def get_threshold_config(self) -> ThresholdConfigResponse:
        approved = await validation_engine.load_approved_threshold()
        async with async_session_factory() as session:
            cfg = (
                await session.execute(
                    select(ThresholdConfigState).where(ThresholdConfigState.id == 1)
                )
            ).scalar_one_or_none()
            hist_rows = (
                await session.execute(
                    select(ThresholdChangeHistory).order_by(desc(ThresholdChangeHistory.timestamp)).limit(30)
                )
            ).scalars().all()

        return ThresholdConfigResponse(
            approved_threshold=float(cfg.approved_threshold) if cfg else approved,
            recommended_threshold=cfg.recommended_threshold if cfg else None,
            optimization_status=cfg.optimization_status if cfg else "INSUFFICIENT_HISTORICAL_DATA",
            backtest_version=cfg.backtest_version if cfg else BACKTEST_VERSION,
            last_optimized_at=cfg.last_optimized_at if cfg else None,
            history=[
                ThresholdChangeHistoryItem(
                    id=h.id,
                    previous_threshold=h.previous_threshold,
                    new_threshold=h.new_threshold,
                    approval_status=h.approval_status,
                    approved_by=h.approved_by,
                    backtest_version=h.backtest_version,
                    rationale=h.rationale,
                    timestamp=h.timestamp,
                )
                for h in hist_rows
            ],
            data_status=DataStatus.LIVE,
        )

    async def approve_threshold(
        self,
        new_threshold: float,
        approved_by: str = "user",
        rationale: Optional[str] = None,
    ) -> ThresholdConfigResponse:
        """Apply a threshold ONLY after explicit user approval, recording audit history."""
        now = datetime.now(timezone.utc)
        async with async_session_factory() as session:
            async with session.begin():
                cfg = (
                    await session.execute(
                        select(ThresholdConfigState).where(ThresholdConfigState.id == 1)
                    )
                ).scalar_one_or_none()
                prev = float(cfg.approved_threshold) if cfg else validation_engine.get_approved_threshold_sync()
                if cfg is None:
                    cfg = ThresholdConfigState(
                        id=1,
                        approved_threshold=float(new_threshold),
                        optimization_status="USER_APPROVED",
                        backtest_version=BACKTEST_VERSION,
                        updated_at=now,
                    )
                    session.add(cfg)
                else:
                    cfg.approved_threshold = float(new_threshold)
                    cfg.updated_at = now

                session.add(
                    ThresholdChangeHistory(
                        previous_threshold=prev,
                        new_threshold=float(new_threshold),
                        approval_status="APPROVED",
                        approved_by=approved_by,
                        backtest_version=cfg.backtest_version or BACKTEST_VERSION,
                        rationale=rationale or f"Explicitly approved by {approved_by}",
                        timestamp=now,
                    )
                )

        validation_engine.set_approved_threshold_sync(float(new_threshold))
        if self._cached_report is not None:
            self._cached_report.current_approved_threshold = float(new_threshold)
            self._cached_report.pending_user_approval = bool(
                self._cached_report.recommended_threshold is not None
                and float(self._cached_report.recommended_threshold) != float(new_threshold)
            )
        return await self.get_threshold_config()


backtest_coordinator = BacktestCoordinator()
