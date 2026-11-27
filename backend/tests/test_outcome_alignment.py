"""Automated tests covering ALL 15 Section 11 requirements for Historical 60-Minute
Outcome Evaluation, Timestamp Alignment, 15m Reconstruction, Idempotent Backfill,
NULL Outcome Diagnostics, and Six-Condition Optimizer Integration.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.analytics.outcome_evaluator import (
    backfill_observation_outcomes,
    compute_directional_return_pct,
    deduplicate_candles_by_open_ts,
    evaluate_observation_forward_outcome,
    normalize_utc,
)
from app.analytics.parameter_optimizer import (
    parameter_optimizer,
    reconstruct_symbol_bars_pure,
)
from app.analytics.validation import validation_engine
from app.database.session import async_session_factory, init_db
from app.main import app
from app.models.models import (
    CandleHistory,
    MarketFeatureObservation,
    MarketSnapshot,
    OptimizationConfigVersion,
    OptimizationReportCache,
)


async def _reset_all_tables() -> None:
    await init_db()
    async with async_session_factory() as session:
        await session.execute(delete(MarketFeatureObservation))
        await session.execute(delete(MarketSnapshot))
        await session.execute(delete(CandleHistory))
        await session.execute(delete(OptimizationConfigVersion))
        await session.execute(delete(OptimizationReportCache))
        await session.commit()
    validation_engine.reset_runtime_state()
    parameter_optimizer._latest_report = None
    parameter_optimizer._is_running = False
    await validation_engine.load_approved_threshold()


def _make_15m_candles(
    start_open_ts: datetime,
    closes: List[float],
    *,
    symbol: str = "BTCUSDT",
    exchange: str = "binance",
    step_min: int = 15,
) -> List[Dict[str, Any]]:
    out = []
    prev_close = closes[0]
    for i, c in enumerate(closes):
        op = prev_close
        hi = max(op, c) * 1.003
        lo = min(op, c) * 0.997
        out.append(
            {
                "symbol": symbol,
                "exchange": exchange,
                "timestamp": start_open_ts + timedelta(minutes=i * step_min),
                "interval": "15m",
                "open": op,
                "high": hi,
                "low": lo,
                "close": c,
                "volume": 100.0 + i * 5.0,
            }
        )
        prev_close = c
    return out


# 1. Signal with complete 60-minute forward data
def test_01_signal_complete_60m_forward_data() -> None:
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=75)
    candles = _make_15m_candles(t0, [101.0, 102.0, 101.5, 104.0])  # closes at +15, +30, +45, +60m
    res = evaluate_observation_forward_outcome(
        stored_ts=t0,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        candles_15m=candles,
        now_utc=now,
    )
    assert res.outcome_evaluated is True
    assert res.eval_status == "EVALUATED"
    assert res.outcome_15m_pct == pytest.approx(1.0, abs=1e-3)
    assert res.outcome_30m_pct == pytest.approx(2.0, abs=1e-3)
    assert res.outcome_60m_pct == pytest.approx(4.0, abs=1e-3)
    assert res.mfe_pct is not None and res.mfe_pct > 4.0


# 2. Signal without sufficient forward data
def test_02_signal_insufficient_elapsed_time_pending() -> None:
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=40)
    candles = _make_15m_candles(t0, [101.0, 102.0])
    res = evaluate_observation_forward_outcome(
        stored_ts=t0,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        candles_15m=candles,
        now_utc=now,
    )
    assert res.outcome_evaluated is False
    assert res.eval_status == "PENDING_FORWARD_DATA"
    assert res.outcome_60m_pct is None
    assert "40.0m / 60.0m elapsed" in res.diagnostic


# 3. Signal with missing candles in the middle (even if +60m boundary exists!)
def test_03_signal_with_missing_mid_candles_rejected() -> None:
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=90)
    # Provide bar at 12:00 (+15m) and 12:45 (+60m), missing 12:15 and 12:30!
    candles = [
        {"timestamp": t0, "open": 100.0, "high": 101.0, "low": 99.5, "close": 100.5, "exchange": "binance"},
        {"timestamp": t0 + timedelta(minutes=45), "open": 102.0, "high": 104.0, "low": 101.5, "close": 103.5, "exchange": "binance"},
    ]
    res = evaluate_observation_forward_outcome(
        stored_ts=t0,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        candles_15m=candles,
        now_utc=now,
    )
    assert res.outcome_evaluated is False
    assert res.eval_status == "INSUFFICIENT_CANDLE_COVERAGE"
    assert res.outcome_60m_pct is None
    assert "missing" in res.diagnostic.lower() or "insufficient" in res.diagnostic.lower()


# 4. UTC/local timezone alignment (+05:30 IST local vs UTC)
def test_04_utc_and_local_timezone_offset_alignment() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    t0_ist = datetime(2026, 6, 1, 17, 30, tzinfo=ist)  # == 12:00 UTC!
    t0_utc = normalize_utc(t0_ist)
    assert t0_utc == datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)

    candles = _make_15m_candles(t0_utc, [101.0, 102.0, 103.0, 105.0])
    res = evaluate_observation_forward_outcome(
        stored_ts=t0_ist,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        candles_15m=candles,
        now_utc=datetime(2026, 6, 1, 19, 0, tzinfo=ist),  # 13:30 UTC
    )
    assert res.outcome_evaluated is True
    assert res.outcome_60m_pct == pytest.approx(5.0, abs=1e-3)


# 5. Candle opening/closing boundary handling (legacy open_ts vs close_ts)
def test_05_candle_open_vs_close_boundary_handling() -> None:
    # Bar opens at 12:30, closes at 12:45 at px=100.0.
    # Next 4 closed bars: 12:45..13:00 (101), 13:00..13:15 (102), 13:15..13:30 (103), 13:30..13:45 (106 -> closes at 13:45!)
    t_open = datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)
    closes = [100.0, 101.0, 102.0, 103.0, 106.0]
    candles = _make_15m_candles(t_open, closes)

    # At 13:35 UTC: 13:30..13:45 is NOT closed yet (closes at 13:45), so +60m after bar close (12:45 -> 13:45) MUST still be PENDING!
    res_before_close = evaluate_observation_forward_outcome(
        stored_ts=t_open,  # legacy open_time storage matching bar 12:30..12:45 close price 100.0
        entry_price=100.0,
        origin="HIST_RECONSTRUCTED",
        candles_15m=candles,
        now_utc=datetime(2026, 6, 1, 13, 35, tzinfo=timezone.utc),
    )
    assert res_before_close.outcome_evaluated is False
    assert res_before_close.eval_status == "PENDING_FORWARD_DATA"

    # At 13:46 UTC: all 4 post-close bars closed cleanly -> evaluates exact +6.0% relative to 12:45 close, NEVER 13:15..13:30!
    res_after_close = evaluate_observation_forward_outcome(
        stored_ts=t_open,
        entry_price=100.0,
        origin="HIST_RECONSTRUCTED",
        candles_15m=candles,
        now_utc=datetime(2026, 6, 1, 13, 46, tzinfo=timezone.utc),
    )
    assert res_after_close.outcome_evaluated is True
    assert res_after_close.outcome_5m_pct is None  # NEVER fabricated for HIST_RECONSTRUCTED
    assert res_after_close.outcome_15m_pct == pytest.approx(1.0, abs=1e-3)
    assert res_after_close.outcome_30m_pct == pytest.approx(2.0, abs=1e-3)
    assert res_after_close.outcome_60m_pct == pytest.approx(6.0, abs=1e-3)


# 6. Duplicate observations & duplicate candles handling
def test_06_duplicate_candles_and_snapshots_deduplicated() -> None:
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    dup_candles = [
        {"timestamp": t0, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "exchange": "bybit"},
        {"timestamp": t0, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.2, "exchange": "binance"},
        {"timestamp": t0 + timedelta(minutes=15), "open": 100.2, "high": 102.0, "low": 100.0, "close": 101.0, "exchange": "binance"},
    ]
    dedup = deduplicate_candles_by_open_ts(dup_candles, now_utc=t0 + timedelta(hours=2))
    assert len(dedup) == 2
    # Prefers primary binance quote without throwing or duplicating bar
    assert dedup[0]["close"] == 100.2


# 7. Duplicate backfill execution (idempotent + dry-run mode)
@pytest.mark.asyncio
async def test_07_idempotent_backfill_and_dry_run() -> None:
    await _reset_all_tables()
    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=90)

    async with async_session_factory() as s:
        s.add(
            MarketFeatureObservation(
                obs_key="BTCUSDT:aggregated:2026-06-01T10:00:00+00:00:LIVE_COLLECTOR",
                symbol="BTCUSDT",
                exchange="aggregated",
                timeframe="24h",
                origin="LIVE_COLLECTOR",
                timestamp=t0,
                price=50000.0,
                funding_rate=-0.0005,
                price_change_pct_24h=2.5,
                volume_ratio=2.0,
                orderbook_imbalance=0.65,
                short_liq_dominance=0.75,
                oi_change_pct=3.5,
                outcome_evaluated=False,
            )
        )
        for m, px in ((1, 50050.0), (5, 50150.0), (15, 50400.0), (30, 50750.0), (45, 51000.0), (60, 51500.0)):
            s.add(MarketSnapshot(symbol="BTCUSDT", exchange="binance", timestamp=t0 + timedelta(minutes=m), price=px))
        await s.commit()

    # Dry-run MUST report 1 newly evaluated WITHOUT mutating DB
    dry = await backfill_observation_outcomes(dry_run=True, fetch_missing_candles=False, now_utc=now)
    assert dry.evaluated_count == 1
    async with async_session_factory() as s:
        row = (await s.execute(select(MarketFeatureObservation))).scalar_one()
        assert row.outcome_evaluated is False
        assert row.outcome_60m_pct is None

    # Real run persists +3.0% 60m return
    real1 = await backfill_observation_outcomes(dry_run=False, fetch_missing_candles=False, now_utc=now)
    assert real1.evaluated_count == 1
    assert real1.skipped_valid_count == 0

    # Immediate rerun is 100% idempotent (0 newly evaluated, 1 skipped_valid)
    real2 = await backfill_observation_outcomes(dry_run=False, fetch_missing_candles=False, now_utc=now)
    assert real2.evaluated_count == 0
    assert real2.repaired_count == 0
    assert real2.skipped_valid_count == 1


# 8. Multiple trading symbols isolation
@pytest.mark.asyncio
async def test_08_multiple_trading_symbols_isolated() -> None:
    await _reset_all_tables()
    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=90)

    async with async_session_factory() as s:
        for sym, px0, mult in (("BTCUSDT", 60000.0, 1.02), ("ETHUSDT", 2000.0, 0.98), ("XRPUSDT", 1.0, 1.05)):
            s.add(
                MarketFeatureObservation(
                    obs_key=f"{sym}:agg:{t0.isoformat()}",
                    symbol=sym,
                    exchange="aggregated",
                    timeframe="24h",
                    origin="LIVE_COLLECTOR",
                    timestamp=t0,
                    price=px0,
                    outcome_evaluated=False,
                )
            )
            for idx, m in enumerate((2, 5, 15, 30, 45, 60)):
                step_px = px0 * (1.0 + ((mult - 1.0) * (idx + 1) / 6.0))
                s.add(MarketSnapshot(symbol=sym, exchange="binance", timestamp=t0 + timedelta(minutes=m), price=step_px))
        await s.commit()

    res = await backfill_observation_outcomes(dry_run=False, fetch_missing_candles=False, now_utc=now)
    assert res.evaluated_count == 3
    async with async_session_factory() as s:
        by_sym = {r.symbol: r.outcome_60m_pct for r in (await s.execute(select(MarketFeatureObservation))).scalars().all()}
    assert by_sym["BTCUSDT"] == pytest.approx(2.0, abs=0.05)
    assert by_sym["ETHUSDT"] == pytest.approx(-2.0, abs=0.05)
    assert by_sym["XRPUSDT"] == pytest.approx(5.0, abs=0.05)


# 9. Historical reconstruction with 15-minute candles keeps 5m NULL
def test_09_historical_reconstruction_15m_no_synthetic_5m() -> None:
    now = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    klines = _make_15m_candles(now - timedelta(minutes=15 * 60), [100.0 + i * 0.2 for i in range(60)])
    oi = [{"timestamp": now - timedelta(minutes=15 * (60 - i)), "open_interest": 1000 + i} for i in range(60)]
    fund = [{"timestamp": now - timedelta(hours=8 * (5 - k)), "funding_rate": -0.0004} for k in range(5)]

    rows = reconstruct_symbol_bars_pure(
        symbol="SOLUSDT",
        exchange="binance",
        klines_15m=klines,
        oi_points=oi,
        funding_points=fund,
        now_utc=now,
    )
    assert len(rows) >= 30
    assert all(r.outcome_5m_pct is None for r in rows)
    evaluated = [r for r in rows if r.outcome_evaluated]
    assert len(evaluated) >= 25
    assert all(r.outcome_60m_pct is not None for r in evaluated)
    assert all(r.candle_open_timestamp is not None and r.timestamp == r.candle_open_timestamp + timedelta(minutes=15) for r in rows)


# 10. Prevention of look-ahead bias (excludes unclosed candles & snapshots before T_eff)
def test_10_lookahead_prevention_excludes_unclosed_and_prior_data() -> None:
    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(minutes=59)  # +59m -> 12:45..13:00 bar NOT closed yet!
    candles = _make_15m_candles(t0, [101.0, 102.0, 103.0, 109.0])
    # Also inject a pre-T snapshot spike (+25% BEFORE T0!) that must NEVER taint MFE
    snaps = [(t0 - timedelta(minutes=2), 125.0)]
    res = evaluate_observation_forward_outcome(
        stored_ts=t0,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        candles_15m=candles,
        snapshots=snaps,
        now_utc=now,
    )
    assert res.outcome_evaluated is False
    assert res.eval_status == "PENDING_FORWARD_DATA"
    assert res.mfe_pct is None


# 11 & 12. Correct LONG and SHORT outcome calculation
def test_11_12_directional_long_and_short_outcomes() -> None:
    assert compute_directional_return_pct(100.0, 105.0, "LONG") == pytest.approx(5.0)
    assert compute_directional_return_pct(100.0, 96.0, "LONG") == pytest.approx(-4.0)
    assert compute_directional_return_pct(100.0, 96.0, "SHORT") == pytest.approx(4.0)
    assert compute_directional_return_pct(100.0, 105.0, "SHORT") == pytest.approx(-5.0)

    t0 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    candles = _make_15m_candles(t0, [99.0, 98.0, 97.0, 95.0])
    res_short = evaluate_observation_forward_outcome(
        stored_ts=t0,
        entry_price=100.0,
        origin="LIVE_COLLECTOR",
        direction="SHORT",
        candles_15m=candles,
        now_utc=t0 + timedelta(minutes=90),
    )
    assert res_short.outcome_evaluated is True
    assert res_short.outcome_60m_pct == pytest.approx(5.0, abs=1e-3)


# 13. Preservation of valid existing outcomes & repair of corrupted NULL-60m / fake-5m rows
@pytest.mark.asyncio
async def test_13_preserves_valid_outcomes_and_repairs_corrupted_rows() -> None:
    await _reset_all_tables()
    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    now = t0 + timedelta(hours=3)

    async with async_session_factory() as s:
        # Row 1: already genuinely valid -> MUST remain untouched (exact 7.7777 preserved!)
        s.add(
            MarketFeatureObservation(
                obs_key="VALID-EXISTING",
                symbol="BTCUSDT",
                exchange="aggregated",
                timeframe="24h",
                origin="LIVE_COLLECTOR",
                timestamp=t0,
                price=50000.0,
                outcome_5m_pct=0.1,
                outcome_15m_pct=0.2,
                outcome_30m_pct=0.5,
                outcome_60m_pct=7.7777,
                mfe_pct=8.0,
                mae_pct=-0.2,
                outcome_evaluated=True,
                eval_status="EVALUATED",
            )
        )
        # Row 2: corrupted earlier (outcome_evaluated=True YET outcome_60m_pct=None) -> MUST repair!
        t_corr = t0 + timedelta(minutes=15)
        s.add(
            MarketFeatureObservation(
                obs_key="CORRUPT-NULL-60M",
                symbol="BTCUSDT",
                exchange="aggregated",
                timeframe="24h",
                origin="LIVE_COLLECTOR",
                timestamp=t_corr,
                price=50000.0,
                outcome_30m_pct=0.3,
                outcome_60m_pct=None,
                outcome_evaluated=True,
            )
        )
        # Provide closed 15m candles covering t_corr..t_corr+60m
        for idx, cl in enumerate((50100.0, 50250.0, 50400.0, 51000.0)):
            s.add(
                CandleHistory(
                    symbol="BTCUSDT",
                    exchange="binance",
                    interval="15m",
                    timestamp=t_corr + timedelta(minutes=idx * 15),
                    open=50000.0,
                    high=cl + 50.0,
                    low=49950.0,
                    close=cl,
                    volume=100.0,
                )
            )
        await s.commit()

    res = await backfill_observation_outcomes(dry_run=False, fetch_missing_candles=False, now_utc=now)
    assert res.skipped_valid_count == 1
    assert res.repaired_count == 1

    async with async_session_factory() as s:
        rows = {r.obs_key: r for r in (await s.execute(select(MarketFeatureObservation))).scalars().all()}
    assert rows["VALID-EXISTING"].outcome_60m_pct == pytest.approx(7.7777)
    assert rows["CORRUPT-NULL-60M"].outcome_evaluated is True
    assert rows["CORRUPT-NULL-60M"].outcome_60m_pct == pytest.approx(2.0, abs=1e-3)


# 14. NULL outcome diagnostics explain why every NULL observation stayed NULL
@pytest.mark.asyncio
async def test_14_null_outcome_diagnostics_and_audit_counts() -> None:
    await _reset_all_tables()
    now = datetime.now(timezone.utc)
    async with async_session_factory() as s:
        # 1 complete 6/6 row only 15m old -> PENDING_FORWARD_DATA
        s.add(
            MarketFeatureObservation(
                obs_key="PENDING-RECENT",
                symbol="ETHUSDT",
                exchange="aggregated",
                timeframe="24h",
                origin="LIVE_COLLECTOR",
                timestamp=now - timedelta(minutes=15),
                price=2000.0,
                funding_rate=-0.0004,
                price_change_pct_24h=2.0,
                volume_ratio=1.8,
                orderbook_imbalance=0.62,
                short_liq_dominance=0.7,
                oi_change_pct=2.5,
                outcome_evaluated=False,
            )
        )
        # 1 complete 6/6 row 3h old with zero forward DB candles/snapshots
        # Use a fake symbol so exchange REST fetch can't find data either
        s.add(
            MarketFeatureObservation(
                obs_key="NO-COVERAGE-OLD",
                symbol="FAKENOSYMBOL",
                exchange="aggregated",
                timeframe="24h",
                origin="LIVE_COLLECTOR",
                timestamp=now - timedelta(hours=3),
                price=80.0,
                funding_rate=-0.0004,
                price_change_pct_24h=2.0,
                volume_ratio=1.8,
                orderbook_imbalance=0.62,
                short_liq_dominance=0.7,
                oi_change_pct=2.5,
                outcome_evaluated=False,
            )
        )
        await s.commit()

    # First verify diagnostic behavior directly (no exchange fetch to isolate the test)
    bf = await backfill_observation_outcomes(
        dry_run=True, fetch_missing_candles=False, now_utc=now
    )
    assert bf.skipped_pending_count == 1
    assert bf.skipped_insufficient_coverage_count == 1

    # Then verify optimizer integration (may attempt exchange fetch, but fake symbol won't have data)
    rep = await parameter_optimizer.run_full_optimization(min_events_required=20)
    assert rep.data_audit.complete_all_6_conditions_count == 2
    # PENDING-RECENT stays pending regardless
    assert rep.data_audit.complete_6_pending_forward_count == 1
    # The fake symbol has no exchange data either
    assert rep.data_audit.complete_6_evaluated_count == 0
    assert rep.data_audit.excluded_insufficient_coverage_count == 1
    assert len(rep.complete_observations_diagnostics) == 2
    by_key = {d.obs_key: d for d in rep.complete_observations_diagnostics}
    assert by_key["PENDING-RECENT"].eval_status == "PENDING_FORWARD_DATA"
    assert by_key["NO-COVERAGE-OLD"].eval_status == "INSUFFICIENT_CANDLE_COVERAGE"
    assert "insufficient" in by_key["NO-COVERAGE-OLD"].diagnostic_reason.lower() or "no forward" in by_key["NO-COVERAGE-OLD"].diagnostic_reason.lower()


# 15 & 16. Integration with 6-condition optimizer, separated comparison columns, live config untouched & REST backfill endpoint
@pytest.mark.asyncio
async def test_15_16_optimizer_integration_comparison_and_backfill_endpoint() -> None:
    await _reset_all_tables()
    base_ts = datetime.now(timezone.utc) - timedelta(hours=40)
    async with async_session_factory() as s:
        # Insert 25 complete 6/6 bars WITHOUT prefilled outcomes + forward 15m candles covering all of them!
        for i in range(25):
            t_i = base_ts + timedelta(hours=i)
            s.add(
                MarketFeatureObservation(
                    obs_key=f"COMP6-{i}",
                    symbol="BTCUSDT",
                    exchange="aggregated",
                    timeframe="24h",
                    origin="LIVE_COLLECTOR",
                    timestamp=t_i,
                    price=60000.0,
                    funding_rate=-0.0006,
                    price_change_pct_24h=3.0,
                    volume_ratio=2.2,
                    orderbook_imbalance=0.68,
                    short_liq_dominance=0.80,
                    oi_change_pct=4.0,
                    volatility_regime="MEDIUM",
                    market_direction="BULLISH",
                    outcome_evaluated=False,
                )
            )
            # 4 forward closed 15m candles per bar (strong squeeze rally +2%)
            for step, gain in enumerate((1.003, 1.008, 1.014, 1.020)):
                s.add(
                    CandleHistory(
                        symbol="BTCUSDT",
                        exchange="binance",
                        interval="15m",
                        timestamp=t_i + timedelta(minutes=step * 15),
                        open=60000.0,
                        high=60000.0 * gain * 1.002,
                        low=59950.0,
                        close=60000.0 * gain,
                        volume=200.0,
                    )
                )
        await s.commit()

    # Before backfill: 0 evaluated; optimization itself auto-backfills all 25 and unlocks Phase 4+!
    rep = await parameter_optimizer.run_full_optimization(min_events_required=20)
    assert rep.data_audit.complete_6_evaluated_count == 25
    assert rep.last_backfill_summary is not None
    assert rep.last_backfill_summary["evaluated_count"] == 25
    # Comparison table exposes separated research candidate & approved/gate status columns
    assert len(rep.parameter_comparison) == 8
    assert all(r.research_candidate_value is not None for r in rep.parameter_comparison)
    assert all(r.approved_recommended_value is not None for r in rep.parameter_comparison)
    # Live baseline parameters remain UNTOUCHED without explicit approval
    assert validation_engine.get_active_parameters_sync().min_signal_strength == 65.0

    # Verify REST backfill endpoint returns structured dry-run response
    with TestClient(app) as client:
        r = client.post("/api/v1/optimization/backfill?dry_run=true")
        assert r.status_code == 200
        body = r.json()
        assert body["dry_run"] is True
        assert body["skipped_valid_count"] == 25
