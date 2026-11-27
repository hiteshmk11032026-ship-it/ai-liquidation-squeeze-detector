"""Binance Futures exchange adapter using public REST API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.logging_config import get_logger
from app.exchanges.base import ExchangeAdapter

logger = get_logger(__name__)

BASE_URL = "https://fapi.binance.com"


class BinanceAdapter(ExchangeAdapter):
    """Adapter for Binance USDT-M Futures public endpoints."""

    def __init__(self) -> None:
        super().__init__("binance")

    def map_symbol(self, symbol: str) -> str:
        return symbol.upper()

    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/ticker/24hr",
            params={"symbol": mapped},
        )
        if not isinstance(data, dict):
            return None
        try:
            bid = float(data["bidPrice"]) if data.get("bidPrice") else None
            ask = float(data["askPrice"]) if data.get("askPrice") else None
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "price": float(data.get("lastPrice", 0)),
                "volume_24h": float(data.get("quoteVolume", 0)),
                "high_24h": float(data.get("highPrice", 0)),
                "low_24h": float(data.get("lowPrice", 0)),
                "price_change_pct_24h": float(data.get("priceChangePercent", 0)),
                "bid_price": bid,
                "ask_price": ask,
                "timestamp": datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[binance] Failed to parse ticker for %s: %s", symbol, exc)
            return None

    async def get_open_interest(
        self, symbol: str, price_hint: Optional[float] = None
    ) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/openInterest",
            params={"symbol": mapped},
        )
        if not isinstance(data, dict):
            return None
        try:
            oi = float(data.get("openInterest", 0))
            oi_val = oi * price_hint if (price_hint is not None and price_hint > 0) else None
            ts = (
                datetime.fromtimestamp(int(data["time"]) / 1000, tz=timezone.utc)
                if data.get("time")
                else datetime.now(timezone.utc)
            )
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "open_interest": oi,
                "open_interest_value": oi_val,
                "timestamp": ts,
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[binance] Failed to parse OI for %s: %s", symbol, exc)
            return None

    async def get_open_interest_history(
        self, symbol: str, period: str = "15m", limit: int = 12
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch chronological historical open interest points from Binance Futures."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/futures/data/openInterestHist",
            params={"symbol": mapped, "period": period, "limit": min(500, max(1, limit))},
            optional=True,
        )
        if not isinstance(data, list):
            return None
        points: List[Dict[str, Any]] = []
        for item in data:
            try:
                oi = float(item.get("sumOpenInterest", 0))
                oi_val = float(item.get("sumOpenInterestValue", 0))
                ts = datetime.fromtimestamp(int(item["timestamp"]) / 1000, tz=timezone.utc)
                points.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "open_interest": oi,
                        "open_interest_value": oi_val if oi_val > 0 else None,
                        "timestamp": ts,
                    }
                )
            except (ValueError, TypeError, KeyError):
                continue
        points.sort(key=lambda p: p["timestamp"])
        return points

    async def get_funding_rate(self, symbol: str) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/premiumIndex",
            params={"symbol": mapped},
        )
        if not isinstance(data, dict):
            return None
        try:
            rate = float(data.get("lastFundingRate", 0))
            next_time = (
                datetime.fromtimestamp(int(data["nextFundingTime"]) / 1000, tz=timezone.utc)
                if data.get("nextFundingTime")
                else None
            )
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "funding_rate": rate,
                "predicted_rate": float(data["interestRate"]) if data.get("interestRate") else None,
                "next_funding_time": next_time,
                "timestamp": datetime.fromtimestamp(
                    int(data["time"]) / 1000, tz=timezone.utc
                )
                if data.get("time")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[binance] Failed to parse funding for %s: %s", symbol, exc)
            return None

    async def get_funding_history(
        self, symbol: str, limit: int = 200
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch settled historical funding rates from Binance Futures (optional)."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/fundingRate",
            params={"symbol": mapped, "limit": min(1000, max(1, limit))},
            optional=True,
        )
        if not isinstance(data, list):
            return None
        points: List[Dict[str, Any]] = []
        for item in data:
            try:
                points.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "funding_rate": float(item["fundingRate"]),
                        "timestamp": datetime.fromtimestamp(
                            int(item["fundingTime"]) / 1000, tz=timezone.utc
                        ),
                    }
                )
            except (ValueError, TypeError, KeyError):
                continue
        points.sort(key=lambda p: p["timestamp"])
        return points

    async def get_taker_volume(
        self, symbol: str, period: str = "5m", limit: int = 12
    ) -> Optional[Dict[str, Any]]:
        """Fetch taker buy/sell ratio from Binance Futures data endpoint (optional)."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/futures/data/takerlongshortRatio",
            params={"symbol": mapped, "period": period, "limit": limit},
            optional=True,
        )
        if not isinstance(data, list) or not data:
            return None
        try:
            latest = data[-1]
            buy_vol = float(latest.get("buyVol", 0))
            sell_vol = float(latest.get("sellVol", 0))
            ratio = float(latest.get("buySellRatio", 1.0))
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "buy_volume": buy_vol,
                "sell_volume": sell_vol,
                "buy_sell_ratio": ratio,
                "timestamp": datetime.fromtimestamp(
                    int(latest["timestamp"]) / 1000, tz=timezone.utc
                )
                if latest.get("timestamp")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.debug("[binance] Failed to parse taker volume for %s: %s", symbol, exc)
            return None

    async def get_recent_liquidations(self, symbol: str) -> Optional[List[Dict[str, Any]]]:
        """
        Attempt to fetch forced liquidation orders.
        Note: Binance restricted /fapi/v1/forceOrders and /allForceOrders without auth;
        uses optional=True so 401/403 returns None cleanly without tripping circuit breaker.
        """
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/forceOrders",
            params={"symbol": mapped, "limit": 50},
            optional=True,
        )
        if not isinstance(data, list):
            return None
        results: List[Dict[str, Any]] = []
        for item in data:
            try:
                qty = float(item.get("origQty", 0) or item.get("executedQty", 0))
                px = float(item.get("averagePrice", 0) or item.get("price", 0))
                side_raw = str(item.get("side", "")).upper()
                liq_side = "LONG" if side_raw == "SELL" else "SHORT"
                ts = (
                    datetime.fromtimestamp(int(item["time"]) / 1000, tz=timezone.utc)
                    if item.get("time")
                    else datetime.now(timezone.utc)
                )
                results.append(
                    {
                        "symbol": symbol.upper(),
                        "exchange": self.name,
                        "side": liq_side,
                        "quantity": qty,
                        "price": px,
                        "value_usd": qty * px if qty and px else None,
                        "is_estimated": False,
                        "timestamp": ts,
                    }
                )
            except (ValueError, TypeError, KeyError) as exc:
                logger.warning("[binance] Skipping liquidation parse error: %s", exc)
        return results

    async def get_orderbook(self, symbol: str, depth: int = 20) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        # Binance supports limit in {5, 10, 20, 50, 100, 500, 1000}
        valid_limits = [5, 10, 20, 50, 100, 500, 1000]
        limit = next((x for x in valid_limits if x >= depth), 1000)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/depth",
            params={"symbol": mapped, "limit": limit},
        )
        if not isinstance(data, dict):
            return None
        try:
            bids = [[float(p), float(q)] for p, q in data.get("bids", [])[:depth]]
            asks = [[float(p), float(q)] for p, q in data.get("asks", [])[:depth]]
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
            logger.error("[binance] Failed to parse orderbook for %s: %s", symbol, exc)
            return None

    async def get_klines(
        self, symbol: str, interval: str = "1h", limit: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/fapi/v1/klines",
            params={"symbol": mapped, "interval": interval, "limit": limit},
        )
        if not isinstance(data, list):
            return None
        results: List[Dict[str, Any]] = []
        for candle in data:
            try:
                vol = float(candle[5])
                taker_buy = float(candle[9]) if len(candle) > 9 else None
                taker_sell = max(0.0, vol - taker_buy) if taker_buy is not None else None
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
                        "volume": vol,
                        "taker_buy_volume": taker_buy,
                        "taker_sell_volume": taker_sell,
                    }
                )
            except (ValueError, TypeError, IndexError) as exc:
                logger.warning("[binance] Skipping kline parse error: %s", exc)
        results.sort(key=lambda c: c["timestamp"])
        return results
