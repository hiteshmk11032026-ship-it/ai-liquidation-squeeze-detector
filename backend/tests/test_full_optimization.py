"""Comprehensive automated tests covering Section 20 TEST 1 through TEST 15:
Full 6-Condition Parameter Optimization, Joint Search, Downstream Weight & Threshold
Optimization, Honest Missing-Data Reconstruction, Non-Blocking Async Run, No Auto-Apply
Governance, Strict Chronological Walk-Forward Validation, OOS Rejection, and Rollback.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.analytics.parameter_optimizer import (
    parameter_optimizer,
    reconstruct_symbol_bars_pure,
)
from app.analytics.validation import validation_engine
from app.database.session import async_session_factory, init_db
from app.main import app
from app.models.models import (
    MarketFeatureObservation,
    OptimizationConfigVersion,
    OptimizationReportCache,
    SignalValidationAudit,
    SqueezeEventRecord,
    ThresholdChangeHistory,
    ThresholdConfigState,
)
from app.schemas.schemas import (
    ConfigRollbackRequest,
    DataStatus,
    FullConfigApproveRequest,
    LiveSqueezeParameters,
    ValidationReasonCode,
)


async def _reset_optimization_db() -> None:
    await init_db()
    async with async_session_factory() as session:
        await session.execute(delete(MarketFeatureObservation))
        await session.execute(delete(OptimizationConfigVersion))
        await session.execute(delete(OptimizationReportCache))
        await session.execute(delete(ThresholdChangeHistory))
        await session.execute(delete(ThresholdConfigState))
        await session.execute(delete(SqueezeEventRecord))
        await session.execute(delete(SignalValidationAudit))
        await session.commit()
    validation_engine.reset_runtime_state()
    parameter_optimizer._latest_report = None
    parameter_optimizer._is_running = False
    await validation_engine.load_approved_threshold()


def _make_full_market_data(
    *,
    symbol: str = "BTCUSDT",
    funding: float = -0.0012,
    oi_chg: float = 9.0,
    price_chg: float = 6.0,
    vol_ratio: float = 3.5,
    ob: float = 0.75,
    short_cnt: int = 18,
    long_cnt: int = 2,
    data_status: DataStatus = DataStatus.LIVE,
    freshness: float = 5.0,
) -> Dict[str, Any]:
    return {
        "symbol": symbol,
        "exchange": "aggregated",
        "price": 95000.0,
        "price_change_pct_24h": price_chg,
        "price_change_pct_1h": price_chg * 0.45,
        "avg_funding_rate": funding,
        "oi_change_pct": oi_chg,
        "volume_24h": vol_ratio * 1000.0,
        "avg_volume": 1000.0,
        "orderbook_imbalance": ob,
        "short_liquidation_count": short_cnt,
        "long_liquidation_count": long_cnt,
        "has_reported_liquidations": True,
        "data_freshness_seconds": freshness,
        "data_status": data_status,
        "liquidity_bid_total": 1200.0,
        "liquidity_ask_total": 600.0,
        "spread": 1.0,
        "data_sources": ["binance", "bybit"],
    }


def _seed_synthetic_6of6_observations(
    *,
    count: int = 72,
    invert_test_regime: bool = False,
) -> List[MarketFeatureObservation]:
    """Build strictly chronological observations where strong 6/6 setups win reliably unless invert_test_regime=True."""
    base_ts = datetime.now(timezone.utc) - timedelta(hours=count)
    rows: List[MarketFeatureObservation] = []

    for i in range(count):
        ts = base_ts + timedelta(hours=i)
        in_test_quarter = i >= int(count * 0.75)

        if i % 5 == 0:
            # Weak non-squeeze noise bar (only partial conditions match)
            funding = 0.0001
            p24 = -0.5
            vol_r = 1.05
            ob = 0.48
            s_dom = 0.40
            oi = -0.5
            mfe = -0.4
            mae = -1.6
            out30 = -1.2
            out60 = -1.5
        elif invert_test_regime and in_test_quarter:
            # Regime flip in unseen final 25%: setup triggers ALL 6 strongly yet fails badly
            funding = -0.0006
            p24 = 2.8
            vol_r = 2.1
            ob = 0.68
            s_dom = 0.78
            oi = 4.5
            mfe = 0.15
            mae = -2.2
            out30 = -1.8
            out60 = -2.0
        elif i % 3 == 0:
            # Moderate borderline 6/6 setup (passes looser thresholds, sometimes fails)
            funding = -0.00035
            p24 = 1.65
            vol_r = 1.55
            ob = 0.59
            s_dom = 0.62
            oi = 2.2
            is_win = (i % 6 == 0)
            mfe = 1.4 if is_win else 0.2
            mae = -0.2 if is_win else -1.5
            out30 = 1.1 if is_win else -1.1
            out60 = 1.3 if is_win else -1.4
        else:
            # Clean high-conviction 6/6 setup -> consistent net profit after fees
            funding = -0.00065
            p24 = 3.2
            vol_r = 2.25
            ob = 0.68
            s_dom = 0.78
            oi = 4.8
            mfe = 2.6
            mae = -0.25
            out30 = 2.1
            out60 = 2.4

        rows.append(
            MarketFeatureObservation(
                obs_key=f"BTCUSDT:aggregated:{i}:{ts.isoformat()}:LIVE_COLLECTOR",
                symbol="BTCUSDT",
                exchange="aggregated",
                timeframe="15m",
                origin="LIVE_COLLECTOR",
                timestamp=ts,
                price=90000.0 + i * 10.0,
                funding_rate=funding,
                price_change_pct_24h=p24,
                price_change_pct_1h=round(p24 * 0.45, 4),
                volume_24h=vol_r * 1_000_000.0,
                avg_volume_baseline=1_000_000.0,
                volume_ratio=vol_r,
                orderbook_imbalance=ob,
                short_liq_dominance=s_dom,
                short_liq_count=12 if s_dom > 0.6 else 4,
                long_liq_count=3 if s_dom > 0.6 else 6,
                oi_change_pct=oi,
                open_interest_value=500_000_000.0,
                volatility_pct=1.4,
                volatility_regime="MEDIUM",
                market_direction="BULLISH" if p24 > 1.0 else "NEUTRAL",
                outcome_5m_pct=round(out30 * 0.3, 4),
                outcome_15m_pct=round(out30 * 0.6, 4),
                outcome_30m_pct=out30,
                outcome_60m_pct=out60,
                mfe_pct=mfe,
                mae_pct=mae,
                time_to_favorable_min=20.0 if mfe > 0.5 else 50.0,
                time_to_adverse_min=45.0 if mae > -1.0 else 10.0,
                outcome_evaluated=True,
            )
        )
    return rows


async def _insert_observations(rows: List[MarketFeatureObservation]) -> None:
    async with async_session_factory() as session:
        session.add_all(rows)
        await session.commit()


# ---------------------------------------------------------------------------
# TEST 1: All 6 mandatory conditions preserved & evaluated
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_01_all_six_mandatory_conditions_preserved() -> None:
    await _reset_optimization_db()
    md = _make_full_market_data()
    val = validation_engine.preview_validation(md)
    names = {c.name for c in val.conditions}
    assert len(val.conditions) == 6
    assert names == {
        "high_negative_funding",
        "rising_open_interest",
        "price_moving_up",
        "short_liquidation_dominance",
        "volume_spike",
        "orderbook_buy_pressure",
    }
    assert val.conditions_passed == 6
    assert val.squeeze_confirmed is True


# ---------------------------------------------------------------------------
# TEST 2 & TEST 3: Individual 6-condition sweeps & reproducible joint search
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_02_03_individual_and_joint_optimization_reproducible() -> None:
    await _reset_optimization_db()
    rows = _seed_synthetic_6of6_observations(count=72, invert_test_regime=False)
    await _insert_observations(rows)

    rep1 = await parameter_optimizer.run_full_optimization(min_events_required=16)
    rep2 = await parameter_optimizer.run_full_optimization(min_events_required=16)

    assert len(rep1.condition_analyses) == 6
    # Verify price sweep tested both 24h and 1h timeframes and OI tested POSITIVE and NEGATIVE
    price_ana = next(c for c in rep1.condition_analyses if c.condition_name == "price_moving_up")
    oi_ana = next(c for c in rep1.condition_analyses if c.condition_name == "rising_open_interest")
    assert {"24h", "1h"}.issubset({c.direction for c in price_ana.candidates_tested})
    assert {"POSITIVE", "NEGATIVE"}.issubset({c.direction for c in oi_ana.candidates_tested})
    assert all(len(c.candidates_tested) >= 5 for c in rep1.condition_analyses)

    # Reproducible joint ranking & parameters across repeated deterministic runs
    assert len(rep1.joint_results) >= 1
    assert rep1.joint_results[0].params == rep2.joint_results[0].params
    assert rep1.recommended_parameters is not None
    assert rep2.recommended_parameters is not None
    assert rep1.recommended_parameters.model_dump() == rep2.recommended_parameters.model_dump()


# ---------------------------------------------------------------------------
# TEST 4: Downstream Signal Strength weights (sum == 1.0) & threshold discovery
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_04_signal_strength_weights_and_threshold_optimized_downstream() -> None:
    await _reset_optimization_db()
    rows = _seed_synthetic_6of6_observations(count=80, invert_test_regime=False)
    await _insert_observations(rows)

    rep = await parameter_optimizer.run_full_optimization(min_events_required=16)
    assert rep.status in ("READY_FOR_APPROVAL", "NO_CHANGE_NEEDED")
    assert len(rep.weight_scheme_results) >= 2
    selected = [w for w in rep.weight_scheme_results if w.selected]
    assert len(selected) == 1
    assert abs(sum(selected[0].weights.values()) - 1.0) < 1e-6

    rec = rep.recommended_parameters
    assert rec is not None
    w_sum = (
        rec.weight_funding
        + rec.weight_oi
        + rec.weight_price
        + rec.weight_volume
        + rec.weight_orderbook
        + rec.weight_short_liq
    )
    assert abs(w_sum - 1.0) < 1e-6
    assert rep.threshold_report.recommended_threshold is not None
    assert rec.min_signal_strength == float(rep.threshold_report.recommended_threshold)


# ---------------------------------------------------------------------------
# TEST 5, TEST 6, TEST 7: Strict validation gates even with Strength=95
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_05_06_07_validation_gates_under_optimized_params() -> None:
    await _reset_optimization_db()
    opt_params = LiveSqueezeParameters(
        funding_threshold=-0.0005,
        price_change_threshold_pct=2.0,
        volume_spike_threshold=1.8,
        orderbook_bid_threshold=0.60,
        short_liq_dominance_threshold=0.65,
        oi_change_threshold_pct=3.0,
        min_signal_strength=70.0,
    )
    await parameter_optimizer.approve_configuration(
        FullConfigApproveRequest(parameters=opt_params, approved_by="tester", rationale="Apply optimized test config")
    )

    # TEST 5: Strength 95 with only 5/6 conditions (orderbook fails 0.50 < 0.60) MUST REJECT
    md_5of6 = _make_full_market_data(ob=0.50)
    res_95_fail = validation_engine.preview_validation(md_5of6, strength_override=95.0)
    assert res_95_fail.conditions_passed == 5
    assert res_95_fail.squeeze_confirmed is False
    assert res_95_fail.decision == "REJECTED"

    # TEST 6: 6/6 TRUE with Strength 62 < approved 70 MUST REJECT
    md_6of6 = _make_full_market_data(funding=-0.0006, oi_chg=4.0, price_chg=3.0, vol_ratio=2.1, ob=0.68, short_cnt=10, long_cnt=2)
    res_low_str = validation_engine.preview_validation(md_6of6, strength_override=62.0)
    assert res_low_str.conditions_passed == 6
    assert res_low_str.squeeze_confirmed is False
    assert res_low_str.reason_code == ValidationReasonCode.SIGNAL_STRENGTH_BELOW_THRESHOLD.value

    # TEST 7: 6/6 TRUE with Strength 82 >= 70 MUST CONFIRM
    res_ok = validation_engine.preview_validation(md_6of6, strength_override=82.0)
    assert res_ok.conditions_passed == 6
    assert res_ok.squeeze_confirmed is True
    assert res_ok.decision == "CONFIRMED"


# ---------------------------------------------------------------------------
# TEST 8: Missing historical orderbook/liq reported honestly & NEVER fabricated
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_08_missing_historical_feeds_reported_honestly_never_fabricated() -> None:
    await _reset_optimization_db()
    now = datetime.now(timezone.utc)
    klines = [
        {
            "timestamp": now - timedelta(minutes=15 * (140 - i)),
            "open": 90000.0 + i * 20,
            "high": 90150.0 + i * 20,
            "low": 89950.0 + i * 20,
            "close": 90050.0 + i * 20,
            "volume": 120.0 if i < 110 else 360.0,
        }
        for i in range(140)
    ]
    oi_pts = [
        {
            "timestamp": now - timedelta(minutes=15 * (140 - i)),
            "open_interest": 10000.0 + i * 80.0,
            "open_interest_value": (10000.0 + i * 80.0) * 90000.0,
        }
        for i in range(140)
    ]
    fund_pts = [
        {"timestamp": now - timedelta(hours=8 * (12 - k)), "funding_rate": -0.00055}
        for k in range(12)
    ]

    # Reconstruct with ZERO orderbook or liquidation snapshots -> MUST keep them NULL!
    reconstructed = reconstruct_symbol_bars_pure(
        symbol="BTCUSDT",
        exchange="binance",
        klines_15m=klines,
        oi_points=oi_pts,
        funding_points=fund_pts,
        liq_events=[],
        ob_snapshots=[],
    )
    assert len(reconstructed) >= 60
    assert all(r.orderbook_imbalance is None for r in reconstructed)
    assert all(r.short_liq_dominance is None for r in reconstructed)

    await _insert_observations(reconstructed)
    rep = await parameter_optimizer.run_full_optimization(min_events_required=16)

    assert rep.status == "INSUFFICIENT_HISTORICAL_DATA"
    assert rep.pending_user_approval is False
    assert rep.data_audit.orderbook_coverage_pct == 0.0
    assert rep.data_audit.liquidation_coverage_pct == 0.0
    assert rep.data_audit.funding_coverage_pct > 90.0
    assert any("order book" in msg.lower() for msg in rep.data_audit.missing_data_limitations)
    assert rep.observable_substudy_note is not None


# ---------------------------------------------------------------------------
# TEST 9: Non-blocking asynchronous optimization alongside API queries
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_09_optimization_runs_nonblocking() -> None:
    await _reset_optimization_db()
    await _insert_observations(_seed_synthetic_6of6_observations(count=60))

    rep = parameter_optimizer.start_background_optimization(min_events_required=16)
    # Must return immediately cleanly without stalling loop
    assert rep.current_parameters.min_signal_strength == 65.0
    status = validation_engine.preview_validation(_make_full_market_data())
    assert status.conditions_passed == 6
    if parameter_optimizer._bg_task is not None:
        await parameter_optimizer._bg_task
    done_rep = parameter_optimizer.get_latest_report()
    assert done_rep.is_running is False
    assert done_rep.optimization_timestamp is not None


# ---------------------------------------------------------------------------
# TEST 10 & TEST 11: No auto-apply until approval + insufficient data safeguard
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_10_11_no_auto_apply_and_insufficient_data_handling() -> None:
    await _reset_optimization_db()

    # TEST 11: Only 6 rows (< min 20) -> INSUFFICIENT_HISTORICAL_DATA & baseline retained
    await _insert_observations(_seed_synthetic_6of6_observations(count=6))
    insuff_rep = await parameter_optimizer.run_full_optimization(min_events_required=20)
    assert insuff_rep.status == "INSUFFICIENT_HISTORICAL_DATA"
    assert insuff_rep.pending_user_approval is False
    assert validation_engine.get_active_parameters_sync().min_signal_strength == 65.0

    # TEST 10: Seed full dataset -> produces recommendation WITHOUT auto-applying
    await _reset_optimization_db()
    await _insert_observations(_seed_synthetic_6of6_observations(count=80))
    ready_rep = await parameter_optimizer.run_full_optimization(min_events_required=16)
    assert ready_rep.recommended_parameters is not None
    # Active config MUST remain unchanged baseline until user approves!
    assert validation_engine.get_active_parameters_sync().min_signal_strength == 65.0
    assert validation_engine.get_active_parameters_sync().funding_threshold == LiveSqueezeParameters().funding_threshold


# ---------------------------------------------------------------------------
# TEST 12 & TEST 14: Chronological walk-forward zero leakage & poor OOS rejection
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_12_14_chronological_integrity_and_unseen_oos_rejection() -> None:
    await _reset_optimization_db()
    rows = _seed_synthetic_6of6_observations(count=80, invert_test_regime=False)
    await _insert_observations(rows)
    rep_good = await parameter_optimizer.run_full_optimization(min_events_required=16)
    assert rep_good.threshold_report.walk_forward is not None
    assert rep_good.threshold_report.walk_forward.no_lookahead_verified is True

    # TEST 14: Unseen test quarter flips completely negative -> optimizer MUST mark REJECTED_UNRELIABLE!
    await _reset_optimization_db()
    bad_rows = _seed_synthetic_6of6_observations(count=80, invert_test_regime=True)
    await _insert_observations(bad_rows)
    rep_bad = await parameter_optimizer.run_full_optimization(min_events_required=16)
    assert rep_bad.status == "REJECTED_UNRELIABLE"
    assert rep_bad.pending_user_approval is False
    assert validation_engine.get_active_parameters_sync().min_signal_strength == 65.0


# ---------------------------------------------------------------------------
# TEST 13: Duplicate suppression remains intact under active optimized params
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_13_duplicate_suppression_under_optimized_config() -> None:
    await _reset_optimization_db()
    md = _make_full_market_data()
    t0 = datetime.now(timezone.utc)
    v1 = await validation_engine.evaluate_and_persist(md, strength_override=85.0, now=t0)
    v2 = await validation_engine.evaluate_and_persist(md, strength_override=88.0, now=t0 + timedelta(seconds=30))
    assert v1.squeeze_confirmed is True
    assert v2.reason_code == ValidationReasonCode.DUPLICATE_ACTIVE_EVENT.value
    assert v1.active_event_id == v2.active_event_id


# ---------------------------------------------------------------------------
# TEST 15: Config approval versioning, rollback, and live REST integration
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_15_config_versioning_approval_rollback_and_api_integration() -> None:
    await _reset_optimization_db()

    # Check API endpoints via FastAPI TestClient
    custom_params = LiveSqueezeParameters(
        funding_threshold=-0.0006,
        price_change_threshold_pct=2.5,
        volume_spike_threshold=1.9,
        orderbook_bid_threshold=0.62,
        short_liq_dominance_threshold=0.70,
        oi_change_threshold_pct=3.5,
        min_signal_strength=78.0,
    )

    state_before = await parameter_optimizer.get_config_state()
    assert state_before.active_version_tag == "baseline-v1.0"
    assert state_before.active_parameters.min_signal_strength == 65.0

    approved_state = await parameter_optimizer.approve_configuration(
        FullConfigApproveRequest(
            parameters=custom_params,
            approved_by="quant_lead",
            rationale="Approve v2 optimized setup",
        )
    )
    assert approved_state.active_parameters.min_signal_strength == 78.0
    assert approved_state.active_parameters.funding_threshold == -0.0006
    assert len(approved_state.versions) >= 2
    assert validation_engine.get_active_parameters_sync().funding_threshold == -0.0006

    # Borderline setup (-0.0004 funding) passes baseline (-0.0003) but fails approved (-0.0006)
    borderline = _make_full_market_data(funding=-0.0004)
    assert validation_engine.preview_validation(borderline, strength_override=80.0).squeeze_confirmed is False

    # Now ROLLBACK cleanly to baseline
    rolled_state = await parameter_optimizer.rollback_configuration(
        ConfigRollbackRequest(target_version_tag="baseline-v1.0", approved_by="quant_lead")
    )
    assert rolled_state.active_parameters.min_signal_strength == 65.0
    assert rolled_state.active_parameters.funding_threshold == -0.0003
    assert validation_engine.get_active_parameters_sync().funding_threshold == -0.0003
    # Same borderline setup now CONFIRMS again under restored baseline!
    assert validation_engine.preview_validation(borderline, strength_override=80.0).squeeze_confirmed is True


def test_optimization_rest_endpoints_roundtrip() -> None:
    with TestClient(app) as client:
        r_cfg = client.get("/api/v1/optimization/config")
        assert r_cfg.status_code == 200
        assert "active_parameters" in r_cfg.json()

        r_rep = client.get("/api/v1/optimization/report")
        assert r_rep.status_code == 200
        assert len(r_rep.json()["stages"]) == 8

        # Invalid weight sum must return HTTP 400
        bad_payload = {
            "parameters": {
                "funding_threshold": -0.0003,
                "price_change_threshold_pct": 1.5,
                "price_timeframe": "24h",
                "volume_spike_threshold": 1.5,
                "orderbook_bid_threshold": 0.58,
                "short_liq_dominance_threshold": 0.60,
                "oi_change_threshold_pct": 2.0,
                "oi_direction": "POSITIVE",
                "oi_lookback_minutes": 60,
                "weight_funding": 0.50,
                "weight_oi": 0.50,
                "weight_price": 0.50,
                "weight_volume": 0.14,
                "weight_orderbook": 0.13,
                "weight_short_liq": 0.13,
                "min_signal_strength": 65.0,
            },
            "approved_by": "test_runner",
        }
        r_bad = client.post("/api/v1/optimization/approve", json=bad_payload)
        assert r_bad.status_code == 400


@pytest.mark.asyncio
async def test_16_report_cache_persistence_and_per_feed_live_slicing() -> None:
    await _reset_optimization_db()
    rows = _seed_synthetic_6of6_observations(count=64, invert_test_regime=False)
    # Strip L2 orderbook & liquidation from the older 44 rows so only the newest 20 have all 6 feeds
    for i, r in enumerate(rows):
        if i < 44:
            r.origin = "HIST_RECONSTRUCTED"
            r.orderbook_imbalance = None
            r.short_liq_dominance = None
    await _insert_observations(rows)

    rep = await parameter_optimizer.run_full_optimization(min_events_required=16)
    # Parameter comparison must expose all 6 conditions + Formula Weights + Min Signal Strength = 8 rows
    assert len(rep.parameter_comparison) == 8
    assert any("Formula Weights" in row.parameter for row in rep.parameter_comparison)

    # Orderbook & Short-Liq sweeps must NOT be starved to 0 by the 44 older reconstructed rows!
    ob_ana = next(c for c in rep.condition_analyses if c.condition_name == "orderbook_buy_pressure")
    liq_ana = next(c for c in rep.condition_analyses if c.condition_name == "short_liquidation_dominance")
    assert ob_ana.observations_available >= 10
    assert liq_ana.observations_available >= 10

    # Simulate backend process restart by clearing in-memory cache
    parameter_optimizer._latest_report = None
    restored = await parameter_optimizer.get_latest_report_async()
    assert restored.data_audit.total_observations == 64
    assert len(restored.condition_analyses) == 6
    assert restored.optimization_timestamp is not None
    if restored.joint_results:
        assert restored.joint_results[0].avg_move_60m_pct is not None
        assert len(restored.joint_results[0].regime_breakdown) >= 1
