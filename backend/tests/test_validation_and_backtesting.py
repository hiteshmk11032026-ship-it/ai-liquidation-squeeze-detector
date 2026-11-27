"""Comprehensive automated tests (TESTS 1-16) for Validation Engine, Lifecycle,
Duplicate Prevention, Backtesting, Walk-Forward, Adaptive Threshold Discovery, and Approval."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.analytics.backtesting import (
    backtest_coordinator,
    compute_score_distribution,
    run_walk_forward_and_optimize,
)
from app.analytics.squeeze import analyze_squeeze
from app.analytics.validation import CentralizedValidationEngine, validation_engine
from app.collectors.market_collector import market_collector
from app.core.config import settings
from app.database.session import async_session_factory, init_db
from app.main import app
from app.models.models import QualifyingSqueezeSnapshot, Signal, SqueezeEventRecord
from app.schemas.schemas import ConditionState, DataStatus, EventLifecycleState, ValidationReasonCode
from sqlalchemy import delete


def _make_six_of_six_market_data(
    symbol: str = "BTCUSDT",
    *,
    funding: float = -0.0008,
    oi_start: float = 10000.0,
    oi_end: float = 10800.0,
    price_change_pct: float = 3.5,
    volume_24h: float = 2_400_000_000.0,
    avg_volume: float = 1_000_000_000.0,
    orderbook_imbalance: float = 0.72,
    short_liq: int = 8,
    long_liq: int = 2,
    has_reported_liqs: bool = True,
    taker_ratio: float = 1.45,
    mom_15m_pct: float = 0.8,
    spread: float = 2.0,
    price: float = 62000.0,
    freshness: float = 5.0,
    data_status: DataStatus = DataStatus.LIVE,
) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "symbol": symbol,
        "exchange": "aggregated",
        "price": price,
        "high_24h": price * 1.03,
        "low_24h": price * 0.96,
        "price_change_pct_24h": price_change_pct,
        "avg_funding_rate": funding,
        "orderbook_imbalance": orderbook_imbalance,
        "spread": spread,
        "bid_total": 100.0,
        "ask_total": 40.0,
        "volume_24h": volume_24h,
        "avg_volume": avg_volume,
        "taker_buy_sell_ratio": taker_ratio,
        "oi_history": [
            {"timestamp": now - timedelta(minutes=60), "open_interest": oi_start, "open_interest_value": oi_start * price},
            {"timestamp": now, "open_interest": oi_end, "open_interest_value": oi_end * price},
        ],
        "klines_15m": [
            {"close": price / (1.0 + mom_15m_pct / 100.0)},
            {"close": price},
        ],
        "klines_1h": [{"close": price * 0.98}, {"close": price}],
        "short_liquidation_count": short_liq,
        "long_liquidation_count": long_liq,
        "has_reported_liquidations": has_reported_liqs,
        "data_freshness_seconds": freshness,
        "data_status": data_status,
        "data_sources": ["binance", "bybit"],
    }


def _make_historical_6of6_events(count: int = 40, base_time: datetime | None = None) -> list[dict]:
    """Generate deterministic chronological historical 6/6 events with ground-truth win/loss."""
    t0 = base_time or datetime(2026, 1, 1, tzinfo=timezone.utc)
    events = []
    # Mix strengths across 50..94: >= 75 win strongly (~82%), 50..74 fail more often (~35%)
    for i in range(count):
        ts = t0 + timedelta(hours=i * 2)
        sym = ("BTCUSDT", "ETHUSDT", "SOLUSDT")[i % 3]
        if i % 5 in (3, 4):
            # High-strength cohort (76..92) -> mostly profitable moves
            strength = 76.0 + (i % 17)
            succeeded = (i % 7) != 0
        else:
            # Lower-strength cohort (51..72) -> noisy / low precision
            strength = 51.0 + (i % 22)
            succeeded = (i % 3) == 0

        if succeeded:
            r5, r15, r30, r60, mfe, mae = 0.35, 0.85, 1.45, 1.90, 2.15, -0.35
        else:
            r5, r15, r30, r60, mfe, mae = -0.20, -0.55, -0.95, -1.25, 0.25, -1.55

        events.append(
            {
                "event_id": f"HIST-{i:03d}",
                "symbol": sym,
                "exchange": "aggregated",
                "timeframe": "24h",
                "timestamp": ts,
                "signal_strength": strength,
                "net_score": 15.0 if succeeded else -5.0,
                "price": 60000.0 + i * 50.0,
                "volatility_regime": "MEDIUM" if i % 2 == 0 else "HIGH",
                "market_direction": "BULLISH" if succeeded else "NEUTRAL",
                "outcome_5m_pct": r5,
                "outcome_15m_pct": r15,
                "outcome_30m_pct": r30,
                "outcome_60m_pct": r60,
                "mfe_pct": mfe,
                "mae_pct": mae,
            }
        )
    return events


# ---------------------------------------------------------------------------
# TESTS 1 - 10: Centralized Validation Engine, Rules A-E, Lifecycle, Dedup, LONG Entry
# ---------------------------------------------------------------------------

def test_01_signal_strength_17_rejected():
    eng = CentralizedValidationEngine()
    md = _make_six_of_six_market_data(
        funding=0.0001, oi_end=10010, price_change_pct=0.2, volume_24h=1.1e9, orderbook_imbalance=0.52, short_liq=1, long_liq=5
    )
    res = eng.preview_validation(md, strength_override=17.0)
    assert res.squeeze_confirmed is False
    assert res.decision == "REJECTED"


def test_02_signal_strength_64_threshold_65_rejected():
    eng = CentralizedValidationEngine()
    md = _make_six_of_six_market_data()
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=64.0)
    assert res.conditions_passed == 6
    assert res.squeeze_confirmed is False
    assert res.decision == "REJECTED"
    assert res.reason_code == ValidationReasonCode.SIGNAL_STRENGTH_BELOW_THRESHOLD.value


def test_03_signal_strength_65_five_of_six_rejected():
    eng = CentralizedValidationEngine()
    # One condition FALSE: funding slightly positive
    md = _make_six_of_six_market_data(funding=0.0001)
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=65.0)
    assert res.conditions_passed == 5
    assert res.squeeze_confirmed is False
    assert res.decision == "REJECTED"
    assert res.reason_code == ValidationReasonCode.CONDITIONS_NOT_SATISFIED.value


def test_04_signal_strength_95_one_condition_false_rejected():
    eng = CentralizedValidationEngine()
    # 5/6 TRUE, 1/6 FALSE (orderbook buy pressure fails), strength 95 cannot bypass!
    md = _make_six_of_six_market_data(orderbook_imbalance=0.45)
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=95.0)
    assert res.conditions_passed == 5
    assert res.squeeze_confirmed is False
    assert res.decision == "REJECTED"
    assert res.reason_code == ValidationReasonCode.CONDITIONS_NOT_SATISFIED.value


def test_05_signal_strength_75_all_six_fresh_confirmed():
    eng = CentralizedValidationEngine()
    md = _make_six_of_six_market_data()
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=75.0)
    assert res.conditions_passed == 6
    assert all(c.state == ConditionState.TRUE for c in res.conditions)
    assert res.data_quality_valid is True
    assert res.squeeze_confirmed is True
    assert res.decision == "CONFIRMED"
    assert res.reason_code == ValidationReasonCode.EVENT_CONFIRMED.value
    assert res.lifecycle_status == EventLifecycleState.CONFIRMED


@pytest.mark.asyncio
async def test_06_repeated_evaluation_no_duplicate_signal():
    await init_db()
    eng = CentralizedValidationEngine()
    t0 = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc)
    md = _make_six_of_six_market_data(symbol="BTCUSDT")

    first = await eng.evaluate_and_persist(
        md, approved_threshold=65.0, strength_override=76.0, now=t0, record_historical_6of6=False
    )
    assert first.decision == "CONFIRMED"
    assert first.active_event_id is not None

    # Repeat evaluation 30 seconds later -> NO duplicate confirmed signal!
    second = await eng.evaluate_and_persist(
        md,
        approved_threshold=65.0,
        strength_override=78.0,
        now=t0 + timedelta(seconds=30),
        record_historical_6of6=False,
    )
    assert second.decision == "ACTIVE_DUPLICATE_SUPPRESSED"
    assert second.duplicate_suppressed is True
    assert second.active_event_id == first.active_event_id
    assert second.lifecycle_status == EventLifecycleState.ACTIVE


@pytest.mark.asyncio
async def test_07_condition_becomes_invalid_transitions_to_invalidated():
    await init_db()
    eng = CentralizedValidationEngine()
    t0 = datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc)
    valid_md = _make_six_of_six_market_data(symbol="ETHUSDT")

    conf = await eng.evaluate_and_persist(
        valid_md, approved_threshold=65.0, strength_override=75.0, now=t0, record_historical_6of6=False
    )
    assert conf.decision == "CONFIRMED"
    eid = conf.active_event_id

    # Condition 1 becomes invalid (funding turns positive)
    invalid_md = _make_six_of_six_market_data(symbol="ETHUSDT", funding=0.0005)
    inv = await eng.evaluate_and_persist(
        invalid_md,
        approved_threshold=65.0,
        strength_override=75.0,
        now=t0 + timedelta(minutes=2),
        record_historical_6of6=False,
    )
    assert inv.decision == "REJECTED"
    assert inv.lifecycle_status == EventLifecycleState.INVALIDATED
    assert inv.active_event_id == eid

    async with async_session_factory() as s:
        from sqlalchemy import select
        row = (
            await s.execute(select(SqueezeEventRecord).where(SqueezeEventRecord.event_id == eid))
        ).scalar_one()
        assert row.status == EventLifecycleState.INVALIDATED.value
        assert row.ended_at is not None


def test_08_unavailable_source_returns_unknown_and_no_confirmation():
    eng = CentralizedValidationEngine()
    # Public liquidations unavailable -> must return UNKNOWN (never TRUE!) and reject
    md = _make_six_of_six_market_data(has_reported_liqs=False, short_liq=0, long_liq=0)
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=90.0)
    liq_cond = next(c for c in res.conditions if c.name == "short_liquidation_dominance")
    assert liq_cond.state == ConditionState.UNKNOWN
    assert liq_cond.met is False
    assert res.squeeze_confirmed is False
    assert res.decision == "REJECTED"
    assert res.reason_code == ValidationReasonCode.UNKNOWN_MARKET_DATA.value

    # Stale market data must also reject
    stale_md = _make_six_of_six_market_data(freshness=600.0, data_status=DataStatus.STALE)
    res_stale = eng.preview_validation(stale_md, approved_threshold=65.0, strength_override=85.0)
    assert res_stale.squeeze_confirmed is False
    assert res_stale.reason_code == ValidationReasonCode.STALE_MARKET_DATA.value


@pytest.mark.asyncio
async def test_09_previous_event_ends_new_setup_gets_new_event_id():
    await init_db()
    eng = CentralizedValidationEngine()
    t0 = datetime(2026, 2, 3, 12, 0, tzinfo=timezone.utc)
    md1 = _make_six_of_six_market_data(symbol="SOLUSDT")
    e1 = await eng.evaluate_and_persist(
        md1, approved_threshold=65.0, strength_override=75.0, now=t0, record_historical_6of6=False
    )
    assert e1.decision == "CONFIRMED"

    # End event 1 cleanly via condition invalidation
    bad_md = _make_six_of_six_market_data(symbol="SOLUSDT", price_change_pct=-1.0)
    ended = await eng.evaluate_and_persist(
        bad_md,
        approved_threshold=65.0,
        now=t0 + timedelta(minutes=2),
        record_historical_6of6=False,
    )
    assert ended.lifecycle_status == EventLifecycleState.INVALIDATED

    # Immediately within cooldown -> suppressed
    blocked = await eng.evaluate_and_persist(
        md1,
        approved_threshold=65.0,
        strength_override=78.0,
        now=t0 + timedelta(minutes=5),
        record_historical_6of6=False,
    )
    assert blocked.decision == "REJECTED"
    assert blocked.reason_code == ValidationReasonCode.DUPLICATE_ACTIVE_EVENT.value

    # After cooldown expires cleanly -> genuinely new setup receives a brand-new Event ID
    t_new = t0 + timedelta(minutes=20)
    e2 = await eng.evaluate_and_persist(
        md1,
        approved_threshold=65.0,
        strength_override=80.0,
        now=t_new,
        record_historical_6of6=False,
    )
    assert e2.decision == "CONFIRMED"
    assert e2.active_event_id is not None
    assert e2.active_event_id != e1.active_event_id


def test_10_squeeze_confirmed_but_long_entry_fails():
    eng = CentralizedValidationEngine()
    # Squeeze 6/6 TRUE & strength=76, BUT Net Score is weak/negative (e.g. taker sell + negative 15m follow-through)
    md = _make_six_of_six_market_data(taker_ratio=0.65, mom_15m_pct=-0.45, spread=2.0)
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=76.0)
    assert res.squeeze_confirmed is True
    assert res.decision == "CONFIRMED"
    # Separate LONG entry gate rejects!
    assert res.long_entry.confirmed is False
    assert res.long_entry.status == "NOT_CONFIRMED"


# ---------------------------------------------------------------------------
# TESTS 11 - 16: Optimizer, Approval Gate, Walk-Forward, Stats, Concurrency, WS Dedup
# ---------------------------------------------------------------------------

def test_11_insufficient_historical_data_retains_approved_threshold():
    few_events = _make_historical_6of6_events(count=8)
    report = run_walk_forward_and_optimize(
        few_events, current_approved_threshold=65.0, min_events_required=20
    )
    assert report.status == "INSUFFICIENT_HISTORICAL_DATA"
    assert report.recommended_threshold is None
    assert report.current_approved_threshold == 65.0
    assert report.pending_user_approval is False
    assert "INSUFFICIENT HISTORICAL DATA" in (report.sample_size_warning or "")


@pytest.mark.asyncio
async def test_12_optimizer_recommends_threshold_but_live_unchanged_until_user_approval():
    await init_db()
    validation_engine.reset_runtime_state()
    events = _make_historical_6of6_events(count=55)

    # Clear & seed genuine qualifying events in DB
    async with async_session_factory() as s:
        async with s.begin():
            await s.execute(delete(QualifyingSqueezeSnapshot))
            for e in events:
                s.add(
                    QualifyingSqueezeSnapshot(
                        event_id=e["event_id"],
                        symbol=e["symbol"],
                        exchange=e["exchange"],
                        timeframe=e["timeframe"],
                        timestamp=e["timestamp"],
                        signal_strength=e["signal_strength"],
                        net_score=e["net_score"],
                        price=e["price"],
                        volatility_regime=e["volatility_regime"],
                        market_direction=e["market_direction"],
                        outcome_5m_pct=e["outcome_5m_pct"],
                        outcome_15m_pct=e["outcome_15m_pct"],
                        outcome_30m_pct=e["outcome_30m_pct"],
                        outcome_60m_pct=e["outcome_60m_pct"],
                        mfe_pct=e["mfe_pct"],
                        mae_pct=e["mae_pct"],
                        outcome_evaluated=True,
                    )
                )

    report = await backtest_coordinator.run_optimization()
    assert report.status == "READY"
    assert report.recommended_threshold is not None
    assert report.recommended_threshold != 65.0
    assert report.pending_user_approval is True
    # Live threshold MUST still be 65.0 before explicit user approval!
    assert validation_engine.get_approved_threshold_sync() == 65.0
    cfg_before = await backtest_coordinator.get_threshold_config()
    assert cfg_before.approved_threshold == 65.0

    # Explicit user approval updates live threshold & logs audit history
    approved_cfg = await backtest_coordinator.approve_threshold(
        new_threshold=float(report.recommended_threshold),
        approved_by="quant_reviewer",
        rationale="Approved walk-forward recommendation",
    )
    assert approved_cfg.approved_threshold == float(report.recommended_threshold)
    assert validation_engine.get_approved_threshold_sync() == float(report.recommended_threshold)
    assert len(approved_cfg.history) >= 1
    assert approved_cfg.history[0].previous_threshold == 65.0
    assert approved_cfg.history[0].new_threshold == float(report.recommended_threshold)
    # Restore clean default for subsequent isolated tests
    validation_engine.reset_runtime_state()


def test_13_walk_forward_chronological_integrity_no_lookahead():
    # Pass out-of-order timestamps -> optimizer sorts chronologically & verifies zero leakage
    events = _make_historical_6of6_events(count=50)
    reversed_events = list(reversed(events))
    report = run_walk_forward_and_optimize(reversed_events, current_approved_threshold=65.0)
    assert report.walk_forward.no_lookahead_verified is True
    assert report.walk_forward.train_count + report.walk_forward.validation_count + report.walk_forward.test_count == 50
    assert all(f.chronological_integrity_ok for f in report.walk_forward.folds)


def test_14_historical_distribution_statistics_exact():
    t0 = datetime(2026, 3, 1, tzinfo=timezone.utc)
    # 9 events spaced >5m apart with known strengths [50, 55, 60, 65, 70, 75, 80, 85, 90]
    scores = [50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0, 85.0, 90.0]
    events = [
        {
            "event_id": f"STAT-{i}",
            "symbol": "BTCUSDT",
            "exchange": "aggregated",
            "timeframe": "24h",
            "timestamp": t0 + timedelta(minutes=i * 15),
            "signal_strength": s,
            "net_score": 10.0,
            "price": 60000.0,
        }
        for i, s in enumerate(scores)
    ]
    dist = compute_score_distribution(events)
    assert dist.total_qualifying_events == 9
    assert dist.min_strength == 50.0
    assert dist.max_strength == 90.0
    assert dist.avg_strength == 70.0
    assert dist.median_strength == 70.0
    assert dist.p10 == 54.0
    assert dist.p25 == 60.0
    assert dist.p50 == 70.0
    assert dist.p75 == 80.0
    assert dist.p90 == 86.0


@pytest.mark.asyncio
async def test_15_optimization_runs_nonblocking_alongside_realtime_monitoring():
    await init_db()
    eng = CentralizedValidationEngine()
    md = _make_six_of_six_market_data(symbol="BTCUSDT")

    async def slow_opt():
        await asyncio.sleep(0.02)
        return run_walk_forward_and_optimize(_make_historical_6of6_events(30), 65.0)

    opt_task = asyncio.create_task(slow_opt())
    # Real-time monitoring check runs immediately without blocking
    rt_val = eng.preview_validation(md, strength_override=75.0)
    assert rt_val.squeeze_confirmed is True
    report = await opt_task
    assert report.status in ("READY", "NO_RELIABLE_THRESHOLD")


@pytest.mark.asyncio
async def test_16_repeated_market_data_updates_no_duplicate_events_or_alerts():
    await init_db()
    async with async_session_factory() as s:
        async with s.begin():
            await s.execute(delete(Signal).where(Signal.symbol == "BNBUSDT", Signal.signal_type == "SQUEEZE"))
            await s.execute(delete(SqueezeEventRecord).where(SqueezeEventRecord.symbol == "BNBUSDT"))

    eng = CentralizedValidationEngine()
    t0 = datetime(2026, 4, 1, 10, 0, tzinfo=timezone.utc)
    md = _make_six_of_six_market_data(symbol="BNBUSDT", price=550.0)

    # Simulate 6 rapid consecutive WS/collector ticks for the exact same qualifying setup
    decisions = []
    for k in range(6):
        res = await eng.evaluate_and_persist(
            md,
            approved_threshold=65.0,
            strength_override=78.0 + (k * 0.2),
            now=t0 + timedelta(seconds=k * 10),
            record_historical_6of6=False,
        )
        decisions.append(res)

    assert decisions[0].decision == "CONFIRMED"
    assert all(d.decision == "ACTIVE_DUPLICATE_SUPPRESSED" for d in decisions[1:])
    assert len({d.active_event_id for d in decisions}) == 1

    async with async_session_factory() as s:
        from sqlalchemy import func, select
        cnt = (
            await s.execute(
                select(func.count())
                .select_from(SqueezeEventRecord)
                .where(SqueezeEventRecord.symbol == "BNBUSDT")
            )
        ).scalar()
        assert cnt == 1


# ---------------------------------------------------------------------------
# Audit Regression Tests: Cross-Exchange OI Bug & Negative Net Score Non-Rejection
# ---------------------------------------------------------------------------

def test_regression_cross_exchange_oi_same_timestamp_not_misread_as_time_change():
    # Bug fix check: passing 2 exchanges at same timestamp must yield UNKNOWN rather than -30.7%
    t0 = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
    res = analyze_squeeze(
        {
            "symbol": "BTCUSDT",
            "oi_history": [
                {"exchange": "binance", "timestamp": t0, "open_interest": 98785.0},
                {"exchange": "bybit", "timestamp": t0, "open_interest": 68497.0},
            ],
        }
    )
    oi_cond = next(c for c in res.conditions if c.name == "rising_open_interest")
    assert oi_cond.state == ConditionState.UNKNOWN


def test_regression_negative_net_score_does_not_reject_valid_squeeze_and_shows_risk():
    eng = CentralizedValidationEngine()
    # Heavy taker sell pressure + negative short-term candle impulse yields negative Net Score
    # even while 24h squeeze structural conditions hold!
    md = _make_six_of_six_market_data(taker_ratio=0.35, mom_15m_pct=-1.5, funding=-0.0012)
    res = eng.preview_validation(md, approved_threshold=65.0, strength_override=80.0)
    assert res.squeeze_confirmed is True
    assert res.net_score < 0
    assert res.conflicting_net_score_risk is not None
    # LONG entry remains withheld because Net Score is negative
    assert res.long_entry.confirmed is False


@pytest.mark.asyncio
async def test_weak_squeeze_candidates_excluded_from_signal_history_and_routed_to_audit():
    from app.analytics.signals import get_signal_history
    from app.analytics.validation import get_validation_audit_logs

    await init_db()
    eng = CentralizedValidationEngine()
    t0 = datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc)
    weak_md = _make_six_of_six_market_data(symbol="XRPUSDT", funding=0.0001)
    res = await eng.evaluate_and_persist(
        weak_md, approved_threshold=65.0, strength_override=16.0, now=t0, record_historical_6of6=False
    )
    assert res.decision == "REJECTED"

    # Must NOT clutter Recent Signal History as a SQUEEZE signal
    sigs, _, _ = await get_signal_history(symbol="XRPUSDT", signal_type="SQUEEZE")
    assert all(s.event_id is not None for s in sigs)

    # Must appear cleanly in separated rejected diagnostics audit log
    audit = await get_validation_audit_logs(symbol="XRPUSDT", category="REJECTED_DIAGNOSTIC")
    assert audit.total >= 1
    assert any(it.signal_strength == 16.0 for it in audit.items)


def test_validation_api_endpoints_integration():
    validation_engine.reset_runtime_state()
    with patch.object(market_collector, "start", new_callable=AsyncMock), patch.object(
        market_collector, "stop", new_callable=AsyncMock
    ):
        with TestClient(app) as client:
            assert client.get("/api/v1/validation/status?symbol=BTCUSDT").status_code == 200
            assert client.get("/api/v1/validation/events").status_code == 200
            assert client.get("/api/v1/validation/audit").status_code == 200
            assert client.get("/api/v1/validation/threshold").status_code == 200
            assert client.get("/api/v1/validation/backtest").status_code == 200
            opt_r = client.post("/api/v1/validation/threshold/optimize")
            assert opt_r.status_code == 200
            app_r = client.post(
                "/api/v1/validation/threshold/approve",
                json={"threshold": 70.0, "approved_by": "test_runner"},
            )
            assert app_r.status_code == 200
            assert app_r.json()["approved_threshold"] == 70.0
    validation_engine.reset_runtime_state()
