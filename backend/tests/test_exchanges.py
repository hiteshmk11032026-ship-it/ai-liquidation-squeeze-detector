"""Unit tests for exchange adapters, rate limiting, retries, and circuit breaker."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.exchanges.base import CircuitBreaker, ExchangeAdapter
from app.exchanges.binance import BinanceAdapter
from app.exchanges.bybit import BybitAdapter
from app.exchanges.okx import OKXAdapter


class _MockResponse:
    def __init__(self, status: int, json_data=None, text_data: str = ""):
        self.status = status
        self._json_data = json_data
        self._text_data = text_data

    async def json(self):
        return self._json_data

    async def text(self):
        return self._text_data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_symbol_mapping():
    b = BinanceAdapter()
    by = BybitAdapter()
    okx = OKXAdapter()
    assert b.map_symbol("btcusdt") == "BTCUSDT"
    assert by.map_symbol("ethusdt") == "ETHUSDT"
    assert okx.map_symbol("BTCUSDT") == "BTC-USDT-SWAP"
    assert okx.map_symbol("DOGEUSDT") == "DOGE-USDT-SWAP"


def test_circuit_breaker_trips_and_resets():
    cb = CircuitBreaker(failure_threshold=5, reset_timeout_seconds=0.05)
    assert not cb.is_open
    for _ in range(4):
        cb.record_failure()
        assert not cb.is_open
    cb.record_failure()
    assert cb.is_open
    time.sleep(0.06)
    assert not cb.is_open


@pytest.mark.asyncio
async def test_optional_endpoint_does_not_trip_circuit_breaker():
    adapter = BinanceAdapter()
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.close = AsyncMock()
    mock_session.request = MagicMock(return_value=_MockResponse(401, text_data="Unauthorized"))
    adapter._session = mock_session

    for _ in range(7):
        res = await adapter.get_recent_liquidations("BTCUSDT")
        assert res is None

    assert not adapter.circuit_breaker.is_open
    assert adapter.health.consecutive_failures == 0
    await adapter.close()


@pytest.mark.asyncio
async def test_non_optional_failures_trip_circuit_breaker():
    adapter = BinanceAdapter()
    adapter.MAX_RETRIES = 0
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.close = AsyncMock()
    mock_session.request = MagicMock(return_value=_MockResponse(500, text_data="Server Error"))
    adapter._session = mock_session

    for _ in range(5):
        res = await adapter.get_ticker("BTCUSDT")
        assert res is None

    assert adapter.circuit_breaker.is_open
    assert not adapter.health.is_healthy
    await adapter.close()


@pytest.mark.asyncio
async def test_rate_limiting_enforces_min_interval():
    adapter = BinanceAdapter()
    adapter.RATE_LIMIT_MIN_INTERVAL = 0.05
    t0 = time.monotonic()
    await adapter._rate_limit()
    await adapter._rate_limit()
    elapsed = time.monotonic() - t0
    assert elapsed >= 0.045
    await adapter.close()


@pytest.mark.asyncio
async def test_binance_ticker_klines_and_oi():
    adapter = BinanceAdapter()
    with patch.object(adapter, "_request", new_callable=AsyncMock) as req:
        req.return_value = {
            "lastPrice": "60000.5",
            "quoteVolume": "1500000000",
            "highPrice": "61000",
            "lowPrice": "59000",
            "priceChangePercent": "2.5",
            "bidPrice": "60000.0",
            "askPrice": "60001.0",
        }
        ticker = await adapter.get_ticker("BTCUSDT")
        assert ticker is not None
        assert ticker["price"] == 60000.5
        assert ticker["exchange"] == "binance"

        req.return_value = {"openInterest": "80000", "time": 1700000000000}
        oi = await adapter.get_open_interest("BTCUSDT", price_hint=60000.0)
        assert oi is not None
        assert oi["open_interest"] == 80000.0
        assert oi["open_interest_value"] == pytest.approx(4_800_000_000.0)

        # Klines with takerBuyBaseAssetVolume at index 9
        req.return_value = [
            [1700003600000, "100", "105", "99", "104", "50", 0, "0", 10, "30", "0", "0"],
            [1700000000000, "95", "101", "94", "100", "40", 0, "0", 10, "25", "0", "0"],
        ]
        klines = await adapter.get_klines("BTCUSDT")
        assert klines is not None
        assert len(klines) == 2
        assert klines[0]["timestamp"] < klines[1]["timestamp"]
        assert klines[1]["taker_buy_volume"] == 30.0
        assert klines[1]["taker_sell_volume"] == 20.0
    await adapter.close()


@pytest.mark.asyncio
async def test_bybit_klines_sorted_ascending_and_liquidations_unavailable():
    adapter = BybitAdapter()
    assert await adapter.get_recent_liquidations("BTCUSDT") is None

    with patch.object(adapter, "_request", new_callable=AsyncMock) as req:
        # Bybit returns newest first
        req.return_value = {
            "retCode": 0,
            "result": {
                "list": [
                    ["1700003600000", "101", "106", "100", "105", "200"],
                    ["1700000000000", "98", "102", "97", "101", "150"],
                ]
            },
        }
        klines = await adapter.get_klines("BTCUSDT")
        assert klines is not None
        assert len(klines) == 2
        assert klines[0]["timestamp"] < klines[1]["timestamp"]

        req.return_value = {
            "retCode": 0,
            "result": {
                "list": [
                    {
                        "symbol": "BTCUSDT",
                        "lastPrice": "58000",
                        "openInterest": "70000",
                        "openInterestValue": "4060000000",
                        "fundingRate": "0.0001",
                        "nextFundingTime": "1700006400000",
                    }
                ]
            },
        }
        oi = await adapter.get_open_interest("BTCUSDT")
        assert oi is not None
        assert oi["open_interest_value"] == 4060000000.0
        funding = await adapter.get_funding_rate("BTCUSDT")
        assert funding is not None
        assert funding["funding_rate"] == 0.0001
        assert funding["next_funding_time"] is not None
    await adapter.close()


@pytest.mark.asyncio
async def test_okx_normalization_and_ascending_klines():
    adapter = OKXAdapter()
    with patch.object(adapter, "_request", new_callable=AsyncMock) as req:
        req.return_value = {
            "code": "0",
            "data": [
                {
                    "last": "60000",
                    "open24h": "58000",
                    "volCcy24h": "10000",
                    "high24h": "60500",
                    "low24h": "57500",
                    "bidPx": "59999",
                    "askPx": "60001",
                    "ts": "1700000000000",
                }
            ],
        }
        ticker = await adapter.get_ticker("BTCUSDT")
        assert ticker is not None
        assert ticker["volume_24h"] == pytest.approx(600_000_000.0)

        req.return_value = {
            "code": "0",
            "data": [{"oi": "500000", "oiCcy": "5000", "ts": "1700000000000"}],
        }
        oi = await adapter.get_open_interest("BTCUSDT")
        assert oi is not None
        assert oi["open_interest"] == 5000.0
        assert oi["open_interest_value"] == pytest.approx(300_000_000.0)
        assert oi["is_estimated"] is True

        req.return_value = {
            "code": "0",
            "data": [
                ["1700003600000", "101", "105", "100", "104", "50"],
                ["1700000000000", "99", "102", "98", "101", "40"],
            ],
        }
        klines = await adapter.get_klines("BTCUSDT")
        assert klines is not None
        assert klines[0]["timestamp"] < klines[1]["timestamp"]
    await adapter.close()
