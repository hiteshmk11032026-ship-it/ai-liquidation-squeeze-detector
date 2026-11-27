"""In-memory TTLCache wrapper with bounded size and get_or_fetch helper."""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Optional, TypeVar

from cachetools import TTLCache

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
T = TypeVar("T")


class CacheService:
    """Thread/async-safe bounded TTLCache wrapper."""

    def __init__(self, maxsize: int = 1024, ttl: Optional[int] = None) -> None:
        self._ttl = ttl if ttl is not None else settings.CACHE_TTL
        self._cache: TTLCache[str, Any] = TTLCache(maxsize=maxsize, ttl=self._ttl)
        self._locks: dict[str, asyncio.Lock] = {}

    def get(self, key: str, default: Any = None) -> Any:
        """Retrieve a value from the cache if present and unexpired."""
        return self._cache.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Store a value in the cache."""
        self._cache[key] = value

    def delete(self, key: str) -> None:
        """Remove a key from the cache if present."""
        self._cache.pop(key, None)

    def clear(self) -> None:
        """Clear all entries."""
        self._cache.clear()

    def stats(self) -> dict[str, int]:
        """Return cache size and capacity metrics."""
        return {
            "currsize": len(self._cache),
            "maxsize": int(self._cache.maxsize),
            "ttl": int(self._cache.ttl),
        }

    async def get_or_fetch(
        self,
        key: str,
        fetcher: Callable[[], Awaitable[T]],
        ttl_override: Optional[int] = None,  # kept for interface symmetry
    ) -> T:
        """Return cached value or await fetcher once per key on cache miss."""
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            value = await fetcher()
            if value is not None:
                self._cache[key] = value
            return value


cache_service = CacheService(maxsize=2048, ttl=settings.CACHE_TTL)
