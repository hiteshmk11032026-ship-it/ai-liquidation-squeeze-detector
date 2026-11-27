"""Unit tests for Binance/Bybit WebSocket fallback collectors and MarketCollector integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.collectors.binance_ws_collector import BinanceWSCollector
from app.collectors.bybit_ws_collector import BybitWSCollector
from app.collectors.market_collector import MarketCollector


def test_binance_ws_payload_parsing():
    col = BinanceWSCollector()

    # Depth20 from /public/stream
    col._handle_stream_payload(
        {
            "stream": "btcusdt@depth20@500ms",
            "data": {
                "b": [["59900.0", "2.5"], ["59899.0", "1.5"]],
                "a": [["59901.0", "1.0"], ["59902.0", "1.0"]],
            },
        }
    )
    # 24hrTicker from /market/stream
    col._handle_stream_payload(
        {
            "stream": "btcusdt@ticker",
            "data": {
                "c": "59900.5",
                "q": "13400000000.0",
                "h": "62000.0",
                "l": "58700.0",
                "P": "1.65",
            },
        }
    )
    # MarkPrice from /market/stream (note `i` is index price, must NOT leak into predicted_rate)
    col._handle_stream_payload(
        {
            "stream": "btcusdt@markPrice@1s",
            "data": {
                "r": "-0.00042",
                "i": "59910.0",
                "T": 1795824000000,
            },
        }
    )
    # Klines from /market/stream
    col._handle_stream_payload(
        {
            "stream": "btcusdt@kline_15m",
            "data": {
                "k": {
                    "t": 1795798800000,
                    "i": "15m",
                    "o": "59800.0",
                    "h": "59950.0",
                    "l": "59750.0",
                    "c": "59900.5",
                    "v": "100.0",
                    "V": "62.0",
                    "x": False,
                }
            },
        }
    )

    snap = col.get_full_snapshot("BTCUSDT")
    assert snap["ticker"]["price"] == pytest.approx(59900.5)
    assert snap["ticker"]["bid_price"] == pytest.approx(59900.0)
    assert snap["ticker"]["ask_price"] == pytest.approx(59901.0)
    assert snap["funding"]["funding_rate"] == pytest.approx(-0.00042)
    assert snap["funding"]["predicted_rate"] is None
    assert snap["orderbook"]["bid_total"] == pytest.approx(4.0)
    assert snap["orderbook"]["ask_total"] == pytest.approx(2.0)
    assert snap["orderbook"]["imbalance_ratio"] == pytest.approx(4.0 / 6.0)
    assert snap["klines_15m"] is not None
    assert len(snap["klines_15m"]) == 1
    assert snap["klines_15m"][0]["taker_buy_volume"] == pytest.approx(62.0)
    assert snap["klines_15m"][0]["taker_sell_volume"] == pytest.approx(38.0)
    assert col.has_fresh_data("BTCUSDT") is True


def test_bybit_ws_snapshot_and_delta_merging():
    col = BybitWSCollector()

    # Initial ticker snapshot
    col._handle_payload(
        {
            "topic": "tickers.BTCUSDT",
            "type": "snapshot",
            "data": {
                "symbol": "BTCUSDT",
                "lastPrice": "59850.0",
                "turnover24h": "4500000000.0",
                "highPrice24h": "61000.0",
                "lowPrice24h": "58500.0",
                "price24hPcnt": "0.0185",
                "fundingRate": "-0.00035",
                "nextFundingTime": "1795824000000",
                "openInterest": "65000.0",
                "openInterestValue": "3890250000.0",
                "bid1Price": "59849.5",
                "ask1Price": "59850.5",
            },
        }
    )
    # Delta update ONLY touches bid1Price — must NOT zero out volume/high/low/funding/OI
    col._handle_payload(
        {
            "topic": "tickers.BTCUSDT",
            "type": "delta",
            "data": {"symbol": "BTCUSDT", "bid1Price": "59850.0"},
        }
    )

    ticker = col.get_ticker("BTCUSDT")
    assert ticker["price"] == pytest.approx(59850.0)
    assert ticker["volume_24h"] == pytest.approx(4500000000.0)
    assert ticker["high_24h"] == pytest.approx(61000.0)
    assert ticker["bid_price"] == pytest.approx(59850.0)
    assert ticker["price_change_pct_24h"] == pytest.approx(1.85)
    assert col.get_funding("BTCUSDT")["funding_rate"] == pytest.approx(-0.00035)
    assert col.get_open_interest("BTCUSDT")["open_interest_value"] == pytest.approx(3890250000.0)

    # Orderbook snapshot + delta delete & insert
    col._handle_payload(
        {
            "topic": "orderbook.50.BTCUSDT",
            "type": "snapshot",
            "data": {
                "b": [["59849.0", "2.0"], ["59848.0", "1.0"]],
                "a": [["59851.0", "3.0"]],
            },
        }
    )
    col._handle_payload(
        {
            "topic": "orderbook.50.BTCUSDT",
            "type": "delta",
            "data": {
                "b": [["59848.0", "0"], ["59850.0", "4.0"]],
                "a": [["59851.0", "2.0"]],
            },
        }
    )
    ob = col.get_orderbook("BTCUSDT")
    assert ob["bids"] == [[59850.0, 4.0], [59849.0, 2.0]]
    assert ob["asks"] == [[59851.0, 2.0]]
    assert ob["bid_total"] == pytest.approx(6.0)
    assert ob["ask_total"] == pytest.approx(2.0)
    assert ob["imbalance_ratio"] == pytest.approx(0.75)

    # Kline message
    col._handle_payload(
        {
            "topic": "kline.15.BTCUSDT",
            "data": [
                {
                    "start": 1795798800000,
                    "open": "59800",
                    "high": "59900",
                    "low": "59750",
                    "close": "59850",
                    "volume": "125.5",
                    "confirm": True,
                }
            ],
        }
    )
    assert len(col.get_klines("BTCUSDT", "15m")) == 1


@pytest.mark.asyncio
async def test_market_collector_uses_ws_fallback_when_rest_blocked():
    mc = MarketCollector()
    binance_ad = mc.adapters["binance"]
    for _ in range(5):
        binance_ad.circuit_breaker.record_failure()
    assert binance_ad.circuit_breaker.is_open

    ws_snap = {
        "exchange": "binance",
        "symbol": "BTCUSDT",
        "ticker": {
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "price": 60000.0,
            "volume_24h": 1_000_000_000.0,
            "high_24h": 61000.0,
            "low_24h": 59000.0,
            "price_change_pct_24h": 1.7,
            "bid_price": 59999.0,
            "ask_price": 60001.0,
            "timestamp": datetime.now(timezone.utc),
        },
        "open_interest": None,
        "funding": {
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "funding_rate": -0.0004,
            "predicted_rate": None,
            "timestamp": datetime.now(timezone.utc),
        },
        "orderbook": {
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "bids": [[59999.0, 5.0]],
            "asks": [[60001.0, 2.0]],
            "bid_total": 5.0,
            "ask_total": 2.0,
            "spread": 2.0,
            "imbalance_ratio": 5.0 / 7.0,
            "timestamp": datetime.now(timezone.utc),
        },
        "klines_15m": [
            {
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "timestamp": datetime.now(timezone.utc) - timedelta(minutes=15),
                "interval": "15m",
                "open": 59900.0,
                "high": 60050.0,
                "low": 59850.0,
                "close": 60000.0,
                "volume": 50.0,
                "is_closed": False,
            }
        ],
        "klines_1h": None,
        "collected_at": datetime.now(timezone.utc),
    }

    fake_ws = AsyncMock()
    fake_ws.is_connected = True
    fake_ws.has_fresh_data = lambda **kwargs: True
    fake_ws.get_full_snapshot = lambda sym: ws_snap

    with patch.object(binance_ad, "get_ticker", new_callable=AsyncMock, return_value=None), patch.object(
        mc, "get_ws_collector", return_value=fake_ws
    ):
        res = await mc._collect_symbol_from_exchange(binance_ad, "BTCUSDT")

    assert res["ticker"]["price"] == 60000.0
    assert res["funding"]["funding_rate"] == -0.0004
    assert res["orderbook"]["imbalance_ratio"] == pytest.approx(5.0 / 7.0)
    assert res["klines_15m"] is not None
