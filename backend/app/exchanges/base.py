"""Abstract base exchange adapter with rate limiting, retries, circuit breaker, and health tracking."""

from __future__ import annotations

import asyncio
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import aiohttp

from app.core.logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class HealthStats:
    """Track exchange health metrics."""
    is_healthy: bool = True
    last_success: Optional[datetime] = None
    last_failure: Optional[datetime] = None
    last_error: Optional[str] = None
    consecutive_failures: int = 0
    total_requests: int = 0
    total_errors: int = 0
    response_times: List[float] = field(default_factory=list)

    @property
    def avg_response_ms(self) -> Optional[float]:
        if not self.response_times:
            return None
        recent = self.response_times[-100:]
        return round(sum(recent) / len(recent), 2)

    def record_success(self, response_ms: float) -> None:
        self.total_requests += 1
        self.consecutive_failures = 0
        self.last_success = datetime.now(timezone.utc)
        self.is_healthy = True
        self.response_times.append(response_ms)
        if len(self.response_times) > 200:
            self.response_times = self.response_times[-100:]

    def record_failure(self, error: str) -> None:
        self.total_requests += 1
        self.total_errors += 1
        self.consecutive_failures += 1
        self.last_failure = datetime.now(timezone.utc)
        self.last_error = error
        if self.consecutive_failures >= 5:
            self.is_healthy = False


@dataclass
class CircuitBreaker:
    """Circuit breaker with adaptive cooldown backoff for persistently unreachable exchanges."""
    failure_threshold: int = 5
    reset_timeout_seconds: float = 60.0
    _failure_count: int = 0
    _trip_count: int = 0
    _last_failure_time: Optional[float] = None
    _is_open: bool = False

    @property
    def effective_timeout(self) -> float:
        # First trip uses exact reset_timeout_seconds; consecutive trips back off cleanly (up to 5x)
        mult = min(5, max(1, 2 ** max(0, self._trip_count - 1)))
        return self.reset_timeout_seconds * mult

    @property
    def is_open(self) -> bool:
        if self._is_open and self._last_failure_time is not None:
            elapsed = time.monotonic() - self._last_failure_time
            if elapsed >= self.effective_timeout:
                self._is_open = False
                self._failure_count = 0
                logger.info("Circuit breaker reset (half-open)")
                return False
        return self._is_open

    def record_success(self) -> None:
        self._failure_count = 0
        self._trip_count = 0
        self._is_open = False

    def record_failure(self) -> None:
        self._failure_count += 1
        self._last_failure_time = time.monotonic()
        if self._failure_count >= self.failure_threshold:
            if not self._is_open:
                self._trip_count += 1
            self._is_open = True
            logger.warning(
                "Circuit breaker OPEN after %d consecutive failures (cooldown %.0fs)",
                self._failure_count,
                self.effective_timeout,
            )


class ExchangeAdapter(ABC):
    """Base class for exchange API adapters."""

    RATE_LIMIT_MIN_INTERVAL: float = 0.1
    REQUEST_TIMEOUT: float = 10.0
    MAX_RETRIES: int = 2
    RETRY_CAP_SECONDS: float = 2.0

    def __init__(self, name: str) -> None:
        self.name = name
        self.health = HealthStats()
        self.circuit_breaker = CircuitBreaker()
        self._last_request_time: float = 0.0
        self._session: Optional[aiohttp.ClientSession] = None
        self._lock = asyncio.Lock()

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.REQUEST_TIMEOUT)
            connector = aiohttp.TCPConnector(limit=24, limit_per_host=6, ttl_dns_cache=300)
            self._session = aiohttp.ClientSession(timeout=timeout, connector=connector)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _rate_limit(self) -> None:
        """Enforce minimum interval between requests."""
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request_time
            if elapsed < self.RATE_LIMIT_MIN_INTERVAL:
                await asyncio.sleep(self.RATE_LIMIT_MIN_INTERVAL - elapsed)
            self._last_request_time = time.monotonic()

    def _backoff_delay(self, attempt: int) -> float:
        base = min(self.RETRY_CAP_SECONDS, 0.25 * (2 ** attempt))
        jitter = random.uniform(0.0, 0.2)
        return min(self.RETRY_CAP_SECONDS, base + jitter)

    async def _request(
        self,
        method: str,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        optional: bool = False,
    ) -> Optional[Any]:
        """
        Make a rate-limited, circuit-broken HTTP request with bounded retries.

        When optional=True, restricted/unsupported endpoints (401/403/404) do NOT
        increment consecutive_failures or trip the exchange circuit breaker.
        """
        if self.circuit_breaker.is_open:
            logger.warning("[%s] Circuit breaker is OPEN, skipping request to %s", self.name, url)
            return None

        last_err = "Unknown error"
        for attempt in range(self.MAX_RETRIES + 1):
            await self._rate_limit()
            start = time.monotonic()
            try:
                session = await self._get_session()
                async with session.request(method, url, params=params) as resp:
                    elapsed_ms = (time.monotonic() - start) * 1000

                    if resp.status in (401, 403, 404) and optional:
                        logger.debug(
                            "[%s] Optional endpoint returned HTTP %d on %s",
                            self.name,
                            resp.status,
                            url,
                        )
                        return None

                    if resp.status == 429 or resp.status >= 500:
                        last_err = f"HTTP {resp.status}"
                        logger.warning(
                            "[%s] Transient HTTP %d on %s (attempt %d/%d)",
                            self.name,
                            resp.status,
                            url,
                            attempt + 1,
                            self.MAX_RETRIES + 1,
                        )
                        if attempt < self.MAX_RETRIES:
                            await asyncio.sleep(self._backoff_delay(attempt))
                            continue
                        if not optional:
                            self.health.record_failure(last_err)
                            self.circuit_breaker.record_failure()
                        return None

                    if resp.status == 403:
                        logger.warning("[%s] Forbidden (403) on %s — may be geo-blocked", self.name, url)
                        if not optional:
                            self.health.record_failure("Forbidden (403)")
                            self.circuit_breaker.record_failure()
                        return None

                    if resp.status >= 400:
                        body = await resp.text()
                        logger.error("[%s] HTTP %d on %s: %s", self.name, resp.status, url, body[:200])
                        if not optional:
                            self.health.record_failure(f"HTTP {resp.status}")
                            self.circuit_breaker.record_failure()
                        return None

                    data = await resp.json()
                    self.health.record_success(elapsed_ms)
                    self.circuit_breaker.record_success()
                    return data

            except asyncio.TimeoutError:
                elapsed_ms = (time.monotonic() - start) * 1000
                last_err = "Timeout"
                logger.warning(
                    "[%s] Timeout (%.0fms) on %s (attempt %d/%d)",
                    self.name,
                    elapsed_ms,
                    url,
                    attempt + 1,
                    self.MAX_RETRIES + 1,
                )
                if attempt < self.MAX_RETRIES:
                    await asyncio.sleep(self._backoff_delay(attempt))
                    continue
            except aiohttp.ClientError as exc:
                last_err = str(exc) or exc.__class__.__name__
                logger.warning("[%s] Client error on %s: %s", self.name, url, last_err)
                if attempt < self.MAX_RETRIES:
                    await asyncio.sleep(self._backoff_delay(attempt))
                    continue
            except Exception as exc:
                last_err = str(exc) or exc.__class__.__name__
                logger.error("[%s] Unexpected error on %s: %s", self.name, url, last_err)
                break

        if not optional:
            self.health.record_failure(last_err)
            self.circuit_breaker.record_failure()
        return None

    # ------------------------------------------------------------------
    # Abstract interface — every adapter must implement these
    # ------------------------------------------------------------------

    @abstractmethod
    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Fetch current ticker/price data for a symbol."""
        ...

    @abstractmethod
    async def get_open_interest(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Fetch current open interest for a symbol."""
        ...

    @abstractmethod
    async def get_funding_rate(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Fetch current funding rate for a symbol."""
        ...

    @abstractmethod
    async def get_recent_liquidations(self, symbol: str) -> Optional[List[Dict[str, Any]]]:
        """Fetch recent liquidation events. Return None if unavailable."""
        ...

    @abstractmethod
    async def get_orderbook(self, symbol: str, depth: int = 20) -> Optional[Dict[str, Any]]:
        """Fetch order book snapshot."""
        ...

    @abstractmethod
    async def get_klines(
        self, symbol: str, interval: str = "1h", limit: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch OHLCV klines sorted ascending by timestamp."""
        ...

    @abstractmethod
    def map_symbol(self, symbol: str) -> str:
        """Map a canonical symbol (e.g. BTCUSDT) to exchange-specific format."""
        ...
