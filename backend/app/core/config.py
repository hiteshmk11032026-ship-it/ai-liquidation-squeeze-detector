"""Application configuration using Pydantic BaseSettings."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings


def normalize_database_url(url: str) -> str:
    """Normalize Render-style postgres:// or postgresql:// URLs to asyncpg."""
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+asyncpg://" + cleaned[len("postgres://"):]
    if cleaned.startswith("postgresql://") and "+asyncpg" not in cleaned:
        return "postgresql+asyncpg://" + cleaned[len("postgresql://"):]
    if cleaned.startswith("sqlite:///") and "+aiosqlite" not in cleaned:
        return "sqlite+aiosqlite:///" + cleaned[len("sqlite:///"):]
    return cleaned


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/liq_ssd.db"

    # CORS
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5173"]
    CORS_ORIGIN_REGEX: Optional[str] = None

    # Collection & Cache
    COLLECTION_INTERVAL_SECONDS: int = 30
    WS_BROADCAST_INTERVAL: int = 5
    CACHE_TTL: int = 45
    RETENTION_DAYS: int = 7

    # -----------------------------------------------------------------------
    # Short-Squeeze 6-Condition Thresholds (Verified & Configurable)
    # -----------------------------------------------------------------------
    # 1. High Negative Funding Rate (8h mean across reporting venues)
    SQUEEZE_FUNDING_THRESHOLD: float = -0.0003
    # 2. Bullish Price Movement threshold (%) and source timeframe
    SQUEEZE_PRICE_CHANGE_THRESHOLD_PCT: float = 1.5
    SQUEEZE_PRICE_TIMEFRAME: str = "24h"
    # 3. Volume Spike threshold (ratio vs same-venue 24h-normalized baseline)
    SQUEEZE_VOLUME_SPIKE_THRESHOLD: float = 1.5
    # 4. Order Book Buy Pressure bid depth share (top-N levels, e.g., 0.58 = 58.0% bids)
    SQUEEZE_ORDERBOOK_BID_THRESHOLD: float = 0.58
    SQUEEZE_ORDERBOOK_DEPTH: int = 20
    # 5. Short Liquidation Dominance ratio (short / total reported forced liqs)
    SQUEEZE_SHORT_LIQ_DOMINANCE_THRESHOLD: float = 0.60
    SQUEEZE_SHORT_LIQ_MIN_EVENTS: int = 1
    # 6. Open Interest Change threshold (%) over chronological lookback window
    SQUEEZE_OI_CHANGE_THRESHOLD_PCT: float = 2.0
    SQUEEZE_OI_LOOKBACK_MINUTES: int = 60

    # -----------------------------------------------------------------------
    # Centralized Validation Engine, Lifecycle & Deduplication
    # -----------------------------------------------------------------------
    DEFAULT_APPROVED_SQUEEZE_THRESHOLD: float = 65.0
    DATA_FRESHNESS_MAX_AGE_SECONDS: int = 120
    SQUEEZE_EVENT_COOLDOWN_SECONDS: int = 900
    SQUEEZE_EVENT_TTL_SECONDS: int = 14400
    REJECTED_AUDIT_SAMPLE_INTERVAL_SECONDS: int = 120

    # Separate LONG Entry Confirmation rules (never guarantees profit)
    LONG_ENTRY_MIN_NET_SCORE: float = 12.0
    LONG_ENTRY_MIN_15M_MOMENTUM_PCT: float = 0.05
    LONG_ENTRY_MAX_SPREAD_PCT: float = 0.20

    # -----------------------------------------------------------------------
    # Historical Backtesting & Adaptive Threshold Discovery
    # -----------------------------------------------------------------------
    BACKTEST_CANDIDATE_THRESHOLDS: List[int] = [50, 55, 60, 65, 70, 75, 80, 85, 90, 95]
    BACKTEST_EVAL_WINDOWS_MINUTES: List[int] = [5, 15, 30, 60]
    BACKTEST_TAKER_FEE_BPS: float = 5.0
    BACKTEST_SLIPPAGE_BPS: float = 5.0
    BACKTEST_SUCCESS_MIN_NET_RETURN_PCT: float = 0.50
    BACKTEST_ADVERSE_STOP_PCT: float = -1.00
    OPTIMIZER_MIN_EVENTS_REQUIRED: int = 20
    OPTIMIZER_MIN_TEST_PRECISION: float = 0.55
    OPTIMIZER_MAX_TEST_FPR: float = 0.45

    # Optional public unauthenticated WebSocket liquidation feeds (Binance/Bybit)
    PUBLIC_LIQ_WS_ENABLED: bool = True
    # Optional public unauthenticated WebSocket market-data fallback (Binance/Bybit)
    PUBLIC_WS_MARKET_DATA_ENABLED: bool = True

    # Logging
    LOG_LEVEL: str = "INFO"

    # Supported symbols & exchanges
    SUPPORTED_SYMBOLS: List[str] = [
        "BTCUSDT",
        "ETHUSDT",
        "SOLUSDT",
        "XRPUSDT",
        "BNBUSDT",
    ]
    SUPPORTED_EXCHANGES: List[str] = ["binance", "bybit", "okx"]

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def validate_database_url(cls, v: object) -> str:
        if isinstance(v, str):
            return normalize_database_url(v)
        return str(v)

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @field_validator("SUPPORTED_SYMBOLS", mode="before")
    @classmethod
    def parse_symbols(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip().upper() for s in v.split(",") if s.strip()]
        return v

    @field_validator("SUPPORTED_EXCHANGES", mode="before")
    @classmethod
    def parse_exchanges(cls, v: object) -> object:
        if isinstance(v, str):
            return [e.strip().lower() for e in v.split(",") if e.strip()]
        return v

    def ensure_sqlite_dir(self) -> None:
        """Create parent directory for file-based SQLite databases."""
        prefix = "sqlite+aiosqlite:///"
        if self.DATABASE_URL.startswith(prefix):
            db_path = self.DATABASE_URL[len(prefix):]
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
    }


settings = Settings()
