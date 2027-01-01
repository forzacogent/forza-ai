from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)
BASE_URL = os.getenv("OKX_PUBLIC_BASE_URL", "https://www.okx.com").rstrip("/")
TIMEOUT = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "12"))

class MarketDataError(RuntimeError):
    pass

class OKXSwapClient:
    """Read-only OKX USDT-settled perpetual market-data client. No trading endpoints."""
    def __init__(self, base_url: str = BASE_URL, timeout: float = TIMEOUT):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": "FORZA-AI-Research/1.0"}) as client:
                response = await client.get(f"{self.base_url}{path}", params=params)
                response.raise_for_status()
                payload = response.json()
                if payload.get("code") != "0":
                    raise MarketDataError(f"OKX API error {payload.get('code')}: {payload.get('msg', 'unknown error')}")
                return payload.get("data", [])
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:240].replace("\\n", " ")
            logger.error("OKX HTTP failure status=%s body=%s", exc.response.status_code, body)
            raise MarketDataError(f"OKX returned HTTP {exc.response.status_code}: {body}") from exc
        except httpx.RequestError as exc:
            logger.error("OKX connection failure type=%s detail=%s", type(exc).__name__, str(exc)[:240])
            raise MarketDataError(f"OKX market data unavailable ({type(exc).__name__})") from exc

    async def exchange_info(self):
        rows = await self.get("/api/v5/public/instruments", {"instType": "SWAP"})
        symbols = []
        for item in rows:
            inst_id = item.get("instId", "")
            if not (inst_id.endswith("-USDT-SWAP") and item.get("settleCcy") == "USDT"
                    and item.get("state") == "live"):
                continue
            base = item.get("baseCcy") or inst_id.split("-")[0]
            symbols.append({"symbol": f"{base}USDT", "baseAsset": base,
                            "quoteAsset": "USDT", "contractType": "PERPETUAL",
                            "status": "TRADING"})
        return {"symbols": symbols}

    async def ticker_24h(self):
        rows = await self.get("/api/v5/market/tickers", {"instType": "SWAP"})
        result = []
        for item in rows:
            inst_id = item.get("instId", "")
            if not inst_id.endswith("-USDT-SWAP"):
                continue
            base = inst_id.split("-")[0]
            try:
                quote_volume = float(item.get("volCcy24h", 0)) * float(item.get("last", 0))
            except (TypeError, ValueError):
                quote_volume = 0.0
            result.append({"symbol": f"{base}USDT", "quoteVolume": str(quote_volume),
                           "bidPrice": item.get("bidPx", "0"), "askPrice": item.get("askPx", "0")})
        return result

    async def klines(self, symbol: str, interval: str, limit: int = 300):
        if not symbol.endswith("USDT"):
            raise MarketDataError("Only USDT-settled perpetual symbols are supported")
        base = symbol[:-4]
        inst_id = f"{base}-USDT-SWAP"
        bars = {"1m":"1m", "3m":"3m", "5m":"5m", "15m":"15m", "30m":"30m",
                "1h":"1H", "2h":"2H", "4h":"4H", "6h":"6H", "8h":"8H",
                "12h":"12H", "1d":"1D"}
        bar = bars.get(interval)
        if not bar:
            raise MarketDataError(f"Unsupported OKX candle interval: {interval}")
        rows = await self.get("/api/v5/market/candles",
                              {"instId": inst_id, "bar": bar, "limit": str(min(limit, 300))})
        duration_ms = {"1m":60000,"3m":180000,"5m":300000,"15m":900000,"30m":1800000,
                       "1h":3600000,"2h":7200000,"4h":14400000,"6h":21600000,
                       "8h":28800000,"12h":43200000,"1d":86400000}[interval]
        normalized = []
        for row in reversed(rows):
            if len(row) < 9:
                raise MarketDataError("OKX returned a malformed candle")
            open_ms = int(row[0])
            close_ms = open_ms + duration_ms - 1
            normalized.append([row[0], row[1], row[2], row[3], row[4],
                               row[6], str(close_ms), row[7], "0", "0", "0"])
        return normalized
