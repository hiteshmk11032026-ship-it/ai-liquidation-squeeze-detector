"""API integration tests using FastAPI TestClient with mocked market cache."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.collectors.market_collector import market_collector
from app.core.config import Settings, normalize_database_url
from app.main import app
from app.services.cache_service import cache_service


def _seed_cache() -> None:
    now = datetime.now(timezone.utc)
    klines = [
        {
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "timestamp": now,
            "interval": "1h",
            "open": 58000.0,
            "high": 58500.0,
            "low": 57800.0,
            "close": 58300.0,
            "volume": 1200.0,
            "taker_buy_volume": 700.0,
            "taker_sell_volume": 500.0,
        }
    ]
    sample = {
        "BTCUSDT:binance": {
            "exchange": "binance",
            "symbol": "BTCUSDT",
            "collected_at": now,
            "ticker": {
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "price": 58300.0,
                "volume_24h": 1_500_000_000.0,
                "high_24h": 59200.0,
                "low_24h": 57100.0,
                "price_change_pct_24h": 1.8,
                "bid_price": 58299.0,
                "ask_price": 58301.0,
                "timestamp": now,
            },
            "open_interest": {
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "open_interest": 95000.0,
                "open_interest_value": 5_538_500_000.0,
                "timestamp": now,
            },
            "funding": {
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "funding_rate": 0.0001,
                "predicted_rate": 0.0001,
                "timestamp": now,
            },
            "orderbook": {
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "bids": [[58299.0, 2.0]],
                "asks": [[58301.0, 1.5]],
                "bid_total": 2.0,
                "ask_total": 1.5,
                "spread": 2.0,
                "imbalance_ratio": 0.571,
                "timestamp": now,
            },
            "klines_15m": klines,
            "klines_1h": klines,
            "taker_volume": {"buy_sell_ratio": 1.15},
            "liquidations": None,
        }
    }
    cache_service.set("latest_market_data", sample)


def test_normalize_database_url():
    assert normalize_database_url("postgres://u:p@host/db") == "postgresql+asyncpg://u:p@host/db"
    assert normalize_database_url("postgresql://u:p@host/db") == "postgresql+asyncpg://u:p@host/db"
    assert normalize_database_url("sqlite:///./data/test.db") == "sqlite+aiosqlite:///./data/test.db"


def test_settings_env_parsing_csv_and_json(monkeypatch):
    monkeypatch.setenv(
        "CORS_ORIGINS",
        "https://ai-liquidation-squeeze-detector-1.onrender.com/, http://localhost:5173 ",
    )
    monkeypatch.setenv("CORS_ORIGIN_REGEX", "  ")
    monkeypatch.setenv("SUPPORTED_SYMBOLS", "btcusdt, ethusdt")
    monkeypatch.setenv("SUPPORTED_EXCHANGES", '["BINANCE", "OKX"]')
    monkeypatch.setenv("BACKTEST_CANDIDATE_THRESHOLDS", "55, 65, 75")

    parsed = Settings(_env_file=None)
    assert parsed.CORS_ORIGINS == [
        "https://ai-liquidation-squeeze-detector-1.onrender.com",
        "http://localhost:5173",
    ]
    assert parsed.CORS_ORIGIN_REGEX is None
    assert parsed.SUPPORTED_SYMBOLS == ["BTCUSDT", "ETHUSDT"]
    assert parsed.SUPPORTED_EXCHANGES == ["binance", "okx"]
    assert parsed.BACKTEST_CANDIDATE_THRESHOLDS == [55, 65, 75]

    monkeypatch.setenv("CORS_ORIGINS", '["https://example.onrender.com/"]')
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"^https://example(-[a-z0-9]+)?\.onrender\.com$")
    parsed_json = Settings(_env_file=None)
    assert parsed_json.CORS_ORIGINS == ["https://example.onrender.com"]
    assert parsed_json.CORS_ORIGIN_REGEX == r"^https://example(-[a-z0-9]+)?\.onrender\.com$"


def test_rest_endpoints_and_csv_export():
    with patch.object(market_collector, "start", new_callable=AsyncMock), patch.object(
        market_collector, "stop", new_callable=AsyncMock
    ):
        with TestClient(app) as client:
            _seed_cache()

            r = client.get("/health")
            assert r.status_code == 200
            assert r.json()["status"] == "ok"

            r = client.get("/api/v1/overview")
            assert r.status_code == 200
            assert "markets" in r.json()

            r = client.get("/api/v1/markets?symbol=BTCUSDT")
            assert r.status_code == 200
            assert r.json()["symbol"] == "BTCUSDT"

            r = client.get("/api/v1/exchanges")
            assert r.status_code == 200
            assert len(r.json()["exchanges"]) >= 1

            r = client.get("/api/v1/open-interest?symbol=BTCUSDT")
            assert r.status_code == 200
            assert r.json()["total_open_interest_value"] == pytest.approx(5_538_500_000.0)

            r = client.get("/api/v1/funding?symbol=BTCUSDT")
            assert r.status_code == 200
            assert r.json()["avg_funding_rate"] == pytest.approx(0.0001)

            r = client.get("/api/v1/liquidations?symbol=BTCUSDT")
            assert r.status_code == 200
            liq_data = r.json()
            assert "reported_events" in liq_data
            assert "estimated_zones" in liq_data
            assert len(liq_data["estimated_zones"]) == 8  # 4 tiers x 2 sides
            assert "unavailable_exchanges" in liq_data

            r = client.get("/api/v1/analytics/pressure?symbol=BTCUSDT")
            assert r.status_code == 200
            p = r.json()
            assert "buying_score" in p and "selling_score" in p
            assert len(p["indicators"]) == 7

            r = client.get("/api/v1/analytics/squeeze?symbol=BTCUSDT")
            assert r.status_code == 200
            sq = r.json()
            assert sq["conditions_total"] == 6

            r = client.get("/api/v1/analytics/ml-status?symbol=BTCUSDT")
            assert r.status_code == 200
            assert r.json()["status"] in ("INSUFFICIENT_DATA", "TRAINED_EXPERIMENTAL")

            r = client.get("/api/v1/signals?symbol=BTCUSDT")
            assert r.status_code == 200

            r = client.get("/api/v1/signals/history?symbol=BTCUSDT&page=1&size=10")
            assert r.status_code == 200

            r = client.get("/api/v1/history?symbol=BTCUSDT")
            assert r.status_code == 200

            r = client.get("/api/v1/history/export?symbol=BTCUSDT")
            assert r.status_code == 200
            assert "text/csv" in r.headers["content-type"]

            r = client.post(
                "/api/v1/ai/explain",
                json={"question": "Why is buying pressure higher?", "symbol": "BTCUSDT"},
            )
            assert r.status_code == 200
            assert "answer" in r.json()

            r = client.get("/api/v1/data-health")
            assert r.status_code == 200
            assert "items" in r.json()

            # Invalid symbol error handling
            r_bad = client.get("/api/v1/markets?symbol=INVALIDCOIN")
            assert r_bad.status_code == 400


def test_websocket_market_stream():
    with patch.object(market_collector, "start", new_callable=AsyncMock), patch.object(
        market_collector, "stop", new_callable=AsyncMock
    ):
        with TestClient(app) as client:
            _seed_cache()
            with client.websocket_connect("/ws/market") as ws:
                msg = ws.receive_json()
                assert msg["type"] == "market_update"
                assert "symbols" in msg["data"]
                ws.send_text("ping")
                pong = ws.receive_json()
                assert pong["type"] == "pong"
