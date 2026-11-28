"""OKX exchange adapter using public REST API v5."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.logging_config import get_logger
from app.exchanges.base import ExchangeAdapter

logger = get_logger(__name__)

BASE_URL = "https://www.okx.com/api/v5"

SYMBOL_MAP: Dict[str, str] = {
    "BTCUSDT": "BTC-USDT-SWAP",
    "ETHUSDT": "ETH-USDT-SWAP",
    "SOLUSDT": "SOL-USDT-SWAP",
    "XRPUSDT": "XRP-USDT-SWAP",
    "BNBUSDT": "BNB-USDT-SWAP",
}


class OKXAdapter(ExchangeAdapter):
    """Adapter for OKX V5 public endpoints with contract normalization."""

    def __init__(self) -> None:
        super().__init__("okx")
        self._last_prices: Dict[str, float] = {}

    def map_symbol(self, symbol: str) -> str:
        upper = symbol.upper()
        if upper in SYMBOL_MAP:
            return SYMBOL_MAP[upper]
        if upper.endswith("USDT"):
            base = upper[:-4]
            return f"{base}-USDT-SWAP"
        return upper

    def _extract_data(self, data: Optional[Any]) -> Optional[List[Any]]:
        if not isinstance(data, dict):
            return None
        if str(data.get("code")) != "0":
            logger.warning("[okx] API error: %s", data.get("msg"))
            return None
        items = data.get("data")
        return items if isinstance(items, list) else None

    async def get_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/ticker",
            params={"instId": mapped},
        )
        items = self._extract_data(data)
        if not items:
            return None
        t = items[0]
        try:
            last = float(t.get("last", 0))
            if last > 0:
                self._last_prices[symbol.upper()] = last

            open_24h = float(t["open24h"]) if t.get("open24h") else None
            change_pct = ((last - open_24h) / open_24h) * 100 if (open_24h and open_24h > 0) else None

            # For OKX USDT-margined SWAP, volCcy24h is base currency volume -> multiply by last for USD
            vol_ccy = float(t.get("volCcy24h", 0) or 0)
            vol_usd = vol_ccy * last if (vol_ccy > 0 and last > 0) else 0.0

            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "price": last,
                "volume_24h": vol_usd,
                "high_24h": float(t.get("high24h", 0)),
                "low_24h": float(t.get("low24h", 0)),
                "price_change_pct_24h": change_pct,
                "bid_price": float(t["bidPx"]) if t.get("bidPx") else None,
                "ask_price": float(t["askPx"]) if t.get("askPx") else None,
                "timestamp": datetime.fromtimestamp(
                    int(t["ts"]) / 1000, tz=timezone.utc
                )
                if t.get("ts")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[okx] Failed to parse ticker for %s: %s", symbol, exc)
            return None

    async def get_open_interest(
        self, symbol: str, price_hint: Optional[float] = None
    ) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/public/open-interest",
            params={"instType": "SWAP", "instId": mapped},
        )
        items = self._extract_data(data)
        if not items:
            return None
        item = items[0]
        try:
            oi_contracts = float(item.get("oi", 0))
            oi_ccy = float(item["oiCcy"]) if item.get("oiCcy") else None
            oi_usd: Optional[float] = float(item["oiUsd"]) if item.get("oiUsd") else None
            is_estimated = False

            px = price_hint or self._last_prices.get(symbol.upper())
            if oi_usd is None and oi_ccy is not None and px and px > 0:
                oi_usd = oi_ccy * px
                is_estimated = True

            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "open_interest": oi_ccy if oi_ccy is not None else oi_contracts,
                "open_interest_value": oi_usd,
                "is_estimated": is_estimated,
                "timestamp": datetime.fromtimestamp(
                    int(item["ts"]) / 1000, tz=timezone.utc
                )
                if item.get("ts")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[okx] Failed to parse OI for %s: %s", symbol, exc)
            return None

    async def get_funding_rate(self, symbol: str) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/public/funding-rate",
            params={"instId": mapped},
        )
        items = self._extract_data(data)
        if not items:
            return None
        item = items[0]
        try:
            next_time = (
                datetime.fromtimestamp(int(item["nextFundingTime"]) / 1000, tz=timezone.utc)
                if item.get("nextFundingTime")
                else None
            )
            return {
                "symbol": symbol.upper(),
                "exchange": self.name,
                "funding_rate": float(item.get("fundingRate", 0)),
                "predicted_rate": float(item["nextFundingRate"])
                if item.get("nextFundingRate")
                else None,
                "next_funding_time": next_time,
                "timestamp": datetime.fromtimestamp(
                    int(item["fundingTime"]) / 1000, tz=timezone.utc
                )
                if item.get("fundingTime")
                else datetime.now(timezone.utc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            logger.error("[okx] Failed to parse funding for %s: %s", symbol, exc)
            return None

    async def get_funding_history(
        self, symbol: str, limit: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch settled historical funding rates from OKX V5 public endpoint (optional)."""
        mapped = self.map_symbol(symbol)
        data = await self._request(
            "GET",
            f"{BASE_URL}/public/funding-rate-history",
            params={"instId": mapped, "limit": str(min(100, max(1, limit)))},
            optional=True,
        )
        items = self._extract_data(data)
        if not items:
            return None
        points: List[Dict[str, Any]] = []
        for item in items:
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

    async def get_recent_liquidations(self, symbol: str) -> Optional[List[Dict[str, Any]]]:
        mapped = self.map_symbol(symbol)
        # OKX /public/liquidation-orders expects uly (e.g. BTC-USDT) or instId
        uly = "-".join(mapped.split("-")[:2]) if "-" in mapped else mapped
        data = await self._request(
            "GET",
            f"{BASE_URL}/public/liquidation-orders",
            params={"instType": "SWAP", "uly": uly, "state": "filled", "limit": "50"},
            optional=True,
        )
        items = self._extract_data(data)
        if not items:
            return None
        results: List[Dict[str, Any]] = []
        for entry in items:
            for d in entry.get("details", []):
                try:
                    side_raw = str(d.get("side", "")).lower()
                    liq_side = "LONG" if side_raw == "sell" else "SHORT"
                    qty = float(d.get("sz", 0))
                    px = float(d.get("bkPx") or d.get("px") or 0)
                    ts = (
                        datetime.fromtimestamp(int(d["ts"]) / 1000, tz=timezone.utc)
                        if d.get("ts")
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
                    logger.warning("[okx] Skipping liquidation parse error: %s", exc)
        return results

    async def get_orderbook(self, symbol: str, depth: int = 20) -> Optional[Dict[str, Any]]:
        mapped = self.map_symbol(symbol)
        limit = min(depth, 400)
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/books",
            params={"instId": mapped, "sz": str(limit)},
        )
        items = self._extract_data(data)
        if not items:
            return None
        book = items[0]
        try:
            bids = [[float(e[0]), float(e[1])] for e in book.get("bids", [])[:depth]]
            asks = [[float(e[0]), float(e[1])] for e in book.get("asks", [])[:depth]]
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
            logger.error("[okx] Failed to parse orderbook for %s: %s", symbol, exc)
            return None

    async def get_klines(
        self, symbol: str, interval: str = "1h", limit: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        mapped = self.map_symbol(symbol)
        interval_map = {
            "1m": "1m",
            "3m": "3m",
            "5m": "5m",
            "15m": "15m",
            "30m": "30m",
            "1h": "1H",
            "2h": "2H",
            "4h": "4H",
            "1d": "1D",
            "1w": "1W",
        }
        okx_interval = interval_map.get(interval, "1H")
        data = await self._request(
            "GET",
            f"{BASE_URL}/market/candles",
            params={"instId": mapped, "bar": okx_interval, "limit": str(limit)},
        )
        items = self._extract_data(data)
        if not items:
            return None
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
                logger.warning("[okx] Skipping kline parse error: %s", exc)
        # OKX returns newest-first -> sort ascending
        results.sort(key=lambda c: c["timestamp"])
        return results
