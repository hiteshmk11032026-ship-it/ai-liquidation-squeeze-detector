"""Unit tests for pressure, squeeze, signals, and experimental ML analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.analytics.ml_experimental import evaluate_experimental_model
from app.analytics.pressure import analyze_pressure
from app.analytics.signals import _last_state, generate_signals, get_signal_history
from app.analytics.squeeze import analyze_squeeze
from app.database.session import init_db
from app.schemas.schemas import ConditionStatus, DataStatus, PressureDirection


def test_pressure_bullish_alignment():
    data = {
        "symbol": "BTCUSDT",
        "price": 62000.0,
        "high_24h": 63000.0,
        "low_24h": 59500.0,
        "price_change_pct_24h": 4.2,
        "avg_funding_rate": 0.0008,
        "orderbook_imbalance": 0.72,
        "taker_buy_sell_ratio": 1.45,
        "oi_history": [{"open_interest": 10000}, {"open_interest": 10600}],
        "klines_15m": [{"close": 61200}, {"close": 62000}],
        "klines_1h": [{"close": 60500}, {"close": 62000}],
        "long_liquidations_usd": 100_000.0,
        "short_liquidations_usd": 900_000.0,
        "has_reported_liquidations": True,
    }
    res = analyze_pressure(data)
    assert res.direction == PressureDirection.BUYING_HIGHER.value
    assert res.buying_score > 60
    assert pytest.approx(res.buying_score + res.selling_score, abs=0.05) == 100.0
    assert len(res.indicators) == 7
    assert res.data_status == DataStatus.LIVE


def test_pressure_forces_neutral_on_high_disagreement():
    data = {
        "symbol": "BTCUSDT",
        "price": 60000.0,
        "high_24h": 61000.0,
        "low_24h": 59000.0,
        "price_change_pct_24h": 4.0,  # bullish
        "avg_funding_rate": -0.0012,  # bearish
        "orderbook_imbalance": 0.25,  # bearish
        "taker_buy_sell_ratio": 1.35,  # bullish
        "oi_history": [{"open_interest": 10000}, {"open_interest": 10500}],
        "klines_15m": [{"close": 59000}, {"close": 60000}],  # bullish
        "klines_1h": [{"close": 59500}, {"close": 60000}],
        "long_liquidations_usd": 900_000.0,  # bearish
        "short_liquidations_usd": 50_000.0,
        "has_reported_liquidations": True,
    }
    res = analyze_pressure(data)
    assert res.direction == PressureDirection.NEUTRAL_MIXED.value
    assert "disagree" in res.explanation.lower()


def test_pressure_missing_data_returns_unavailable():
    res = analyze_pressure({"symbol": "BTCUSDT"})
    assert res.data_status == DataStatus.UNAVAILABLE
    assert res.direction == PressureDirection.NEUTRAL_MIXED.value
    assert res.buying_score == 50.0


def test_squeeze_requires_three_conditions_and_never_guarantees():
    # Only 2 met
    data_low = {
        "symbol": "ETHUSDT",
        "avg_funding_rate": -0.0008,  # MET
        "price_change_pct_24h": 2.5,  # MET
        "oi_history": [{"open_interest": 10000}, {"open_interest": 10050}],  # NOT MET
        "volume_24h": 100.0,
        "avg_volume": 100.0,  # NOT MET
        "orderbook_imbalance": 0.45,  # NOT MET
        "has_reported_liquidations": False,
    }
    res_low = analyze_squeeze(data_low)
    assert res_low.conditions_met == 2
    assert res_low.squeeze_potential is False

    # 4 met -> potential flagged, never claims squeeze IS happening
    data_high = {
        "symbol": "ETHUSDT",
        "avg_funding_rate": -0.0008,  # MET
        "price_change_pct_24h": 3.5,  # MET
        "oi_history": [{"open_interest": 10000}, {"open_interest": 10800}],  # MET
        "volume_24h": 250.0,
        "avg_volume": 100.0,  # MET
        "orderbook_imbalance": 0.65,  # MET
        "short_liquidation_count": 8,
        "long_liquidation_count": 2,
        "has_reported_liquidations": True,  # MET
    }
    res_high = analyze_squeeze(data_high)
    assert res_high.conditions_met == 6
    assert res_high.squeeze_potential is True
    assert len(res_high.supporting_evidence) == 6
    assert "not a prediction" in res_high.explanation.lower() or "potential" in res_high.explanation.lower()


def test_squeeze_missing_data_marks_insufficient():
    res = analyze_squeeze({"symbol": "SOLUSDT"})
    assert res.data_status == DataStatus.UNAVAILABLE
    assert all(c.status == ConditionStatus.INSUFFICIENT_DATA for c in res.conditions)


def test_ml_experimental_rejects_fewer_than_200_rows():
    now = datetime.now(timezone.utc)
    small = [
        {"timestamp": now + timedelta(minutes=i), "price": 50000 + i, "volume_24h": 1e8, "price_change_pct_24h": 1.0}
        for i in range(50)
    ]
    res = evaluate_experimental_model(small)
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["message"] == "INSUFFICIENT HISTORICAL DATA FOR RELIABLE MODEL TRAINING."


def test_ml_experimental_trains_chronologically_with_250_rows():
    now = datetime.now(timezone.utc)
    rows = [
        {
            "timestamp": now + timedelta(minutes=i),
            "price": 50000 + (i * 10 if i % 2 == 0 else -i * 5),
            "volume_24h": 1e8 + i * 1000,
            "price_change_pct_24h": 1.2 if i % 2 == 0 else -0.8,
        }
        for i in range(250)
    ]
    res = evaluate_experimental_model(rows)
    # sklearn may be blocked by Application Control policy on some machines
    assert res["status"] in ("TRAINED_EXPERIMENTAL", "ML_UNAVAILABLE")
    if res["status"] == "TRAINED_EXPERIMENTAL":
        assert res["rows_available"] >= 200
        assert "validation_accuracy" in res
        assert "test_accuracy" in res
        assert "precision" in res
        assert "recall" in res
        assert "f1_score" in res
        assert "confusion_matrix" in res
        assert len(res["confusion_matrix"]) == 2
        assert "false_positive_rate" in res
        assert "false_negative_rate" in res
    else:
        # ML_UNAVAILABLE is acceptable when DLLs are blocked
        assert "disclaimer" in res


@pytest.mark.asyncio
async def test_signal_dedup_and_resolution():
    await init_db()
    _last_state.clear()

    bullish = {
        "symbol": "XRPUSDT",
        "exchange": "aggregated",
        "price": 0.60,
        "high_24h": 0.63,
        "low_24h": 0.55,
        "price_change_pct_24h": 5.0,
        "avg_funding_rate": 0.001,
        "orderbook_imbalance": 0.75,
        "taker_buy_sell_ratio": 1.5,
        "oi_history": [{"open_interest": 1000}, {"open_interest": 1100}],
        "klines_15m": [{"close": 0.56}, {"close": 0.60}],
        "klines_1h": [{"close": 0.55}, {"close": 0.60}],
    }
    first = await generate_signals("XRPUSDT", bullish)
    assert len(first) >= 1

    # Small change (<15 pts) and same direction -> deduplicated
    second = await generate_signals("XRPUSDT", bullish)
    assert len(second) == 0

    # Flip to bearish -> emits new signal and resolves previous
    bearish = {
        "symbol": "XRPUSDT",
        "exchange": "aggregated",
        "price": 0.50,
        "high_24h": 0.60,
        "low_24h": 0.49,
        "price_change_pct_24h": -6.0,
        "avg_funding_rate": -0.001,
        "orderbook_imbalance": 0.20,
        "taker_buy_sell_ratio": 0.60,
        "oi_history": [{"open_interest": 1000}, {"open_interest": 1150}],
        "klines_15m": [{"close": 0.55}, {"close": 0.50}],
        "klines_1h": [{"close": 0.56}, {"close": 0.50}],
    }
    third = await generate_signals("XRPUSDT", bearish)
    assert any(s.signal_type == "PRESSURE" for s in third)

    history, total, _ = await get_signal_history(symbol="XRPUSDT", signal_type="PRESSURE")
    assert total >= 2
    assert any(h.resolved_at is not None for h in history)
