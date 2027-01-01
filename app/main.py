from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query

APP_NAME = "FORZA AI Crypto Research"
BINANCE_BASE_URL = os.getenv(
    "BINANCE_FUTURES_BASE_URL", "https://fapi.binance.com"
).rstrip("/")
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "10"))

app = FastAPI(
    title=APP_NAME,
    version="0.1.0",
    description=(
        "Read-only cryptocurrency market-data foundation. "
        "Paper research only; no live trading functionality."
    ),
)


async def binance_get(path: str, params: dict[str, Any] | None = None) -> Any:
    """Fetch public Binance USDⓈ-M futures market data."""
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            response = await client.get(f"{BINANCE_BASE_URL}{path}", params=params)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Market-data provider returned HTTP {exc.response.status_code}",
        ) from exc
    except (httpx.RequestError, ValueError) as exc:
        raise HTTPException(
            status_code=502, detail="Market-data provider unavailable or invalid response"
        ) from exc


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": APP_NAME,
        "status": "online",
        "mode": "read-only",
        "docs": "/docs",
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/api/status")
async def status() -> dict[str, Any]:
    return {
        "project": "FORZA AI",
        "version": "0.1.0",
        "mode": "paper-research-only",
        "live_trading_enabled": False,
        "market_data_provider": "Binance USDⓈ-M public API",
        "implemented": ["health", "contract universe", "historical candles"],
        "not_yet_implemented": [
            "database persistence",
            "six strategy engines",
            "signal fusion",
            "paper execution",
            "performance analytics",
        ],
    }


@app.get("/api/market/universe")
async def market_universe() -> dict[str, Any]:
    """Return active USDT perpetual contracts from exchange metadata."""
    data = await binance_get("/fapi/v1/exchangeInfo")
    symbols = [
        {
            "symbol": item.get("symbol"),
            "base_asset": item.get("baseAsset"),
            "quote_asset": item.get("quoteAsset"),
            "status": item.get("status"),
            "contract_type": item.get("contractType"),
        }
        for item in data.get("symbols", [])
        if item.get("quoteAsset") == "USDT"
        and item.get("contractType") == "PERPETUAL"
        and item.get("status") == "TRADING"
    ]
    return {"count": len(symbols), "symbols": symbols}


@app.get("/api/market/klines")
async def market_klines(
    symbol: str = Query("BTCUSDT", min_length=5, max_length=30, pattern=r"^[A-Z0-9]+$"),
    interval: str = Query("2h", pattern=r"^(1m|3m|5m|15m|30m|1h|2h|4h|6h|8h|12h|1d)$"),
    limit: int = Query(100, ge=1, le=1000),
) -> dict[str, Any]:
    """Return raw OHLCV candles. Consumers must exclude the still-open candle."""
    data = await binance_get(
        "/fapi/v1/klines",
        {"symbol": symbol, "interval": interval, "limit": limit},
    )
    candles = [
        {
            "open_time": row[0],
            "open": row[1],
            "high": row[2],
            "low": row[3],
            "close": row[4],
            "volume": row[5],
            "close_time": row[6],
            "quote_volume": row[7],
            "trade_count": row[8],
            "taker_buy_base_volume": row[9],
            "taker_buy_quote_volume": row[10],
        }
        for row in data
    ]
    return {
        "symbol": symbol,
        "interval": interval,
        "count": len(candles),
        "note": "Raw provider candles; exclude any candle whose close time has not passed.",
        "candles": candles,
    }
