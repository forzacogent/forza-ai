from __future__ import annotations
import os
import logging
from typing import Any
import httpx

logger = logging.getLogger(__name__)

BASE_URL = os.getenv("BINANCE_FUTURES_BASE_URL", "https://fapi.binance.com").rstrip("/")
TIMEOUT = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "10"))

class MarketDataError(RuntimeError):
    pass

class BinanceUsdMClient:
    """Read-only client for public Binance USD-M futures endpoints."""
    def __init__(self, base_url: str = BASE_URL, timeout: float = TIMEOUT):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(f"{self.base_url}{path}", params=params)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:240].replace("\\n", " ")
            logger.error("Binance HTTP failure status=%s body=%s", exc.response.status_code, body)
            raise MarketDataError(f"Binance returned HTTP {exc.response.status_code}: {body}") from exc
        except (httpx.RequestError, ValueError) as exc:
            logger.error("Binance connection/data failure type=%s detail=%s", type(exc).__name__, str(exc)[:240])
            raise MarketDataError(f"Binance market data unavailable ({type(exc).__name__})") from exc

    async def exchange_info(self): return await self.get("/fapi/v1/exchangeInfo")
    async def klines(self, symbol: str, interval: str, limit: int = 500):
        return await self.get("/fapi/v1/klines", {"symbol": symbol, "interval": interval, "limit": limit})
    async def ticker_24h(self): return await self.get("/fapi/v1/ticker/24hr")
