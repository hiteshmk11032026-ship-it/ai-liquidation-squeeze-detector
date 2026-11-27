"""Bybit V5 exchange adapter using public REST API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.logging_config import get_logger
from app.exchanges.base import ExchangeAdapter

logger = get_logger(__name__)

BASE_URL = "https://api.bybit.com/v5"


class BybitAdapter(ExchangeAdapter):
    """Adapter for Bybit V5 linear/USDT perpetual endpoints."""

    def __init__(self) -> None:
        super().__init__("bybit")

    def map_symbol(self, symbol: str) -> str:
        return symbol.upper()

    def _extract_result(self, data: Optional[Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(data, dict):
            return None
        if data.get("retCode") != 0:
            logger.warning("[bybit] API error: %s", data.get("retMsg"))
            return None
        result = data.get("result")
        return result if isinstance(result, dict) else None

    async def _fetch_ticker_raw(self, symbol: str) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/tickers",
            params={"category": "linear", "symbol": mapped},
        )
        result = self._extract_result(data)
        if result is None:
            return None
        items = result.get("list", [])
        return items[0] if items else None

    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        t = await self._fetch_ticker_raw(symbol)
        if t is None:
            return None
        try:
            bid = float(t["bid1Price"]) if t.get("bid1Price") else None
            ask = float(t["ask1Price"]) if t.get("ask1Price") else None
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "price": float(t.get("lastPrice", 0)),
                "volume_24h": float(t.get("turnover24h", 0)),
                "high_24h": float(t.get("highPrice24h", 0)),
                "low_24h": float(t.get("lowPrice24h", 0)),
                "price_change_pct_24h": float(t["price24hPcnt"]) * 100
                if t.get("price24hPcnt")
                else None,
                "bid_price": bid,
                "ask_price": ask,
                "timestamp": datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[bybit] Failed to parse ticker for %s: %s", symbol, exc)
            return None

    async def get_open_interest(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Extract openInterest and openInterestValue (USD) from Bybit V5 tickers."""
        t = await self._fetch_ticker_raw(symbol)
        if t is not None and t.get("openInterest"):
            try:
                oi = float(t["openInterest"])
                oi_val = float(t["openInterestValue"]) if t.get("openInterestValue") else None
                return {
                    "symbol": symbol.upper(),
                    "exchange": self.name,
                    "open_interest": oi,
                    "open_interest_value": oi_val,
                    "timestamp": datetime.now(timezone.utc),
                }
            except (ValueError, TypeError) as exc:
                logger.warning("[bybit] Ticker OI parse fallback for %s: %s", symbol, exc)

        # Fallback to /v5/market/open-interest
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/open-interest",
            params={"category": "linear", "symbol": mapped, "intervalTime": "5min", "limit": 1},
        )
        result = self._extract_result(data)
        if result is None:
            return None
        items = result.get("list", [])
        if not items:
            return None
        item = items[0]
        try:
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "open_interest": float(item.get("openInterest", 0)),
                "open_interest_value": None,
                "timestamp": datetime.fromtimestamp(
                    int(item["timestamp"]) / 1000, tz=timezone.utc
                )
                if item.get("timestamp")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[bybit] Failed to parse OI for %s: %s", symbol, exc)
            return None

    async def get_open_interest_history(
        self, symbol: str, interval: str = "15min", limit: int = 12, price_hint: Optional[float] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch chronological historical open interest points from Bybit V5."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/open-interest",
            params={"category": "linear", "symbol": mapped, "intervalTime": interval, "limit": limit},
            optional=True,
        )
        result = self._extract_result(data)
        if result is None:
            return None
        items = result.get("list", [])
        points: List[Dict[str, Any]] = []
        for item in items:
            try:
                oi = float(item.get("openInterest", 0))
                oi_val = oi * price_hint if (price_hint and price_hint > 0) else None
                ts = datetime.fromtimestamp(int(item["timestamp"]) / 1000, tz=timezone.utc)
                points.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "open_interest": oi,
                        "open_interest_value": oi_val,
                        "timestamp": ts,
                    }
                )
            except (ValueError, TypeError, KeyError):
                continue
        points.sort(key=lambda p: p["timestamp"])
        return points

    async def get_funding_rate(self, symbol: str) -> Optional[Dict[str, Any]]:
        item = await self._fetch_ticker_raw(symbol)
        if item is None:
            return None
        try:
            rate = item.get("fundingRate")
            next_ts = item.get("nextFundingTime")
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "funding_rate": float(rate) if rate else None,
                "predicted_rate": None,
                "next_funding_time": datetime.fromtimestamp(
                    int(next_ts) / 1000, tz=timezone.utc
                )
                if next_ts
                else None,
                "timestamp": datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[bybit] Failed to parse funding for %s: %s", symbol, exc)
            return None

    async def get_funding_history(
        self, symbol: str, limit: int = 200
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch settled historical funding rates from Bybit V5 (optional)."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/funding/history",
            params={"category": "linear", "symbol": mapped, "limit": min(200, max(1, limit))},
            optional=True,
        )
        result = self._extract_result(data)
        if result is None:
            return None
        points: List[Dict[str, Any]] = []
        for item in result.get("list", []):
            try:
                points.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "funding_rate": float(item["fundingRate"]),
                        "timestamp": datetime.fromtimestamp(
                            int(item["fundingRateTimestamp"]) / 1000, tz=timezone.utc
                        ),
                    }
                )
            except (ValueError, TypeError, KeyError):
                continue
        points.sort(key=lambda p: p["timestamp"])
        return points

    async def get_recent_liquidations(self, symbol: str) -> Optional[List[Dict[str, Any]]]:
        """Bybit does NOT provide public liquidation REST endpoints. Return None (UNAVAILABLE)."""
        logger.debug("[bybit] Liquidation data is UNAVAILABLE via public REST API for %s", symbol)
        return None

    async def get_orderbook(self, symbol: str, depth: int = 20) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        limit = min(depth, 200)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/orderbook",
            params={"category": "linear", "symbol": mapped, "limit": limit},
        )
        result = self._extract_result(data)
        if result is None:
            return None
        try:
            bids = [[float(p), float(q)] for p, q in result.get("b", [])[:depth]]
            asks = [[float(p), float(q)] for p, q in result.get("a", [])[:depth]]
            bid_total = sum(q for _, q in bids)
            ask_total = sum(q for _, q in asks)
            imbalance = bid_total / (bid_total + ask_total) if (bid_total + ask_total) > 0 else 0.5
            spread = (asks[0][0] - bids[0][0]) if (bids and asks) else None
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "bids": bids,
                "asks": asks,
                "bid_total": bid_total,
                "ask_total": ask_total,
                "spread": spread,
                "imbalance_ratio": imbalance,
                "timestamp": datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[bybit] Failed to parse orderbook for %s: %s", symbol, exc)
            return None

    async def get_klines(
        self, symbol: str, interval: str = "1h", limit: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        mapped = self.map_symbol(symbol)
        interval_map = {
            "1m": "1",
            "3m": "3",
            "5m": "5",
            "15m": "15",
            "30m": "30",
            "1h": "60",
            "2h": "120",
            "4h": "240",
            "1d": "D",
            "1w": "W",
        }
        bybit_interval = interval_map.get(interval, "60")
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/kline",
            params={
                "category": "linear",
                "symbol": mapped,
                "interval": bybit_interval,
                "limit": limit,
            },
        )
        result = self._extract_result(data)
        if result is None:
            return None
        items = result.get("list", [])
        results: List[Dict[str, Any]] = []
        for candle in items:
            try:
                results.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "timestamp": datetime.fromtimestamp(
                            int(candle[0]) / 1000, tz=timezone.utc
                        ),
                        "interval": interval,
                        "open": float(candle[1]),
                        "high": float(candle[2]),
                        "low": float(candle[3]),
                        "close": float(candle[4]),
                        "volume": float(candle[5]),
                        "taker_buy_volume": None,
                        "taker_sell_volume": None,
                    }
                )
            except (ValueError, TypeError, IndexError) as exc:
                logger.warning("[bybit] Skipping kline parse error: %s", exc)
        # Bybit V5 returns newest-first -> sort ascending
        results.sort(key=lambda c: c["timestamp"])
        return results
