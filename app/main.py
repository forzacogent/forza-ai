from __future__ import annotations

import base64
import binascii
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

from app.data_quality import parse_okx_kline, validate_candle_sequence
from app.providers.binance import OKXSwapClient, MarketDataError
from app.storage import configure_database, database_configured, upsert_candles
from app.strategy import analyse as analyse_market

APP_NAME = "FORZA AI Crypto Research"
app = FastAPI(
    title=APP_NAME,
    version="0.3.0",
    description="Read-only crypto market data and validated research foundation. Paper mode only.",
)
client = OKXSwapClient()


@app.middleware("http")
async def private_access_gate(request: Request, call_next):
    # Render health checks remain public; all application and documentation routes
    # require HTTP Basic credentials configured as Render environment variables.
    if request.url.path == "/health" or (request.method == "HEAD" and request.url.path == "/"):
        return await call_next(request)
    expected_user = os.getenv("FORZA_ACCESS_USERNAME", "")
    expected_password = os.getenv("FORZA_ACCESS_PASSWORD", "")
    if not expected_user or not expected_password:
        return Response("Service access is not configured", status_code=503)
    header = request.headers.get("Authorization", "")
    try:
        scheme, encoded = header.split(" ", 1)
        if scheme.lower() != "basic":
            raise ValueError("unsupported auth scheme")
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
        username, password = decoded.split(":", 1)
    except (ValueError, UnicodeDecodeError, binascii.Error):
        username, password = "", ""
    valid = secrets.compare_digest(username, expected_user) and secrets.compare_digest(password, expected_password)
    if not valid:
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="FORZA AI Crypto"'},
        )
    return await call_next(request)


@app.on_event("startup")
def startup() -> None:
    configure_database()


@app.get("/", response_class=HTMLResponse)
async def root() -> HTMLResponse:
    dashboard = Path(__file__).with_name("dashboard.html")
    return HTMLResponse(dashboard.read_text(encoding="utf-8"))


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy"}


@app.get("/health/market")
async def market_health() -> dict[str, Any]:
    """Unauthenticated, read-only upstream connectivity probe; exposes no credentials or account data."""
    try:
        rows = await client.klines("BTCUSDT", "2h", 2)
        if not isinstance(rows, list) or len(rows) < 1:
            return {"status": "degraded", "provider": "okx_usdt_swap", "error": "Unexpected kline response"}
        return {"status": "healthy", "provider": "okx_usdt_swap", "symbol": "BTCUSDT",
                "interval": "2h", "candles_received": len(rows)}
    except MarketDataError as exc:
        return {"status": "degraded", "provider": "okx_usdt_swap", "error": str(exc)}


@app.get("/api/status")
async def status() -> dict[str, Any]:
    return {
        "project": "FORZA AI", "version": "0.3.0", "mode": "paper-research-only",
        "live_trading_enabled": False, "database_configured": database_configured(),
        "market_data_provider": "OKX public USDT perpetual swaps API",
        "implemented": ["health", "contract universe", "validated closed candles",
                        "data-quality checks", "optional PostgreSQL candle persistence",
                        "six independent research engines", "signal fusion", "independent risk veto"],
        "not_yet_implemented": ["paper execution", "performance analytics", "30-day forward validation"],
    }


@app.get("/api/market/universe")
async def market_universe(
    min_quote_volume: float = Query(20_000_000, ge=0),
    max_spread_bps: float = Query(10, gt=0, le=500),
) -> dict[str, Any]:
    try:
        info = await client.exchange_info()
        tickers = await client.ticker_24h()
        ticker_by_symbol = {x.get("symbol"): x for x in tickers}
        symbols = []
        excluded = []
        for item in info.get("symbols", []):
            if not (item.get("quoteAsset") == "USDT" and
                    item.get("contractType") == "PERPETUAL" and
                    item.get("status") == "TRADING"):
                continue
            symbol = item.get("symbol")
            ticker = ticker_by_symbol.get(symbol, {})
            try:
                quote_volume = float(ticker.get("quoteVolume", 0))
                bid, ask = float(ticker.get("bidPrice", 0)), float(ticker.get("askPrice", 0))
                mid = (bid + ask) / 2 if bid > 0 and ask > 0 else 0
                spread_bps = ((ask - bid) / mid * 10000) if mid else None
            except (TypeError, ValueError, ZeroDivisionError):
                quote_volume, spread_bps = 0, None
            reason = None
            if quote_volume < min_quote_volume:
                reason = "quote_volume_below_threshold"
            elif spread_bps is None or spread_bps > max_spread_bps:
                reason = "spread_unavailable_or_too_wide"
            record = {"symbol": symbol, "base_asset": item.get("baseAsset"),
                      "quote_volume_24h": quote_volume, "spread_bps": spread_bps,
                      "status": item.get("status"), "contract_type": item.get("contractType"),
                      "eligible": reason is None, "exclusion_reason": reason}
            (symbols if reason is None else excluded).append(record)
        symbols.sort(key=lambda x: x["quote_volume_24h"], reverse=True)
        return {"count": len(symbols), "excluded_count": len(excluded),
                "filters": {"min_quote_volume": min_quote_volume, "max_spread_bps": max_spread_bps},
                "symbols": symbols, "excluded_sample": excluded[:100]}
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/market/ticker")
async def market_ticker(
    symbol: str = Query("BTCUSDT", min_length=5, max_length=30, pattern=r"^[A-Z0-9]+$"),
) -> dict[str, Any]:
    try:
        return await client.ticker(symbol)
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/market/klines")
async def market_klines(
    symbol: str = Query("BTCUSDT", min_length=5, max_length=30, pattern=r"^[A-Z0-9]+$"),
    interval: str = Query("2h", pattern=r"^(1m|3m|5m|15m|30m|1h|2h|4h|6h|8h|12h|1d)$"),
    limit: int = Query(300, ge=1, le=300),
    persist: bool = Query(True),
) -> dict[str, Any]:
    try:
        raw = await client.klines(symbol, interval, limit)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        candles = [parse_okx_kline(row, symbol, interval, now_ms) for row in raw]
        issues = validate_candle_sequence(candles)
        closed = [c for c in candles if c.is_closed]
        inserted = upsert_candles(closed) if persist else 0
        return {
            "symbol": symbol, "interval": interval, "count": len(candles),
            "closed_count": len(closed), "open_candle_excluded_from_research": len(candles) - len(closed),
            "data_quality": {"valid": not issues, "issues": issues},
            "persistence": {"enabled": persist and database_configured(), "inserted": inserted},
            "candles": [c.as_dict() for c in candles],
        }
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"Invalid market data: {exc}") from exc
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/research/scan")
async def research_scan(
    symbol: str = Query("BTCUSDT", min_length=5, max_length=30, pattern=r"^[A-Z0-9]+$"),
    interval: str = Query("2h", pattern=r"^(1m|3m|5m|15m|30m|1h|2h|4h|6h|8h|12h|1d)$"),
    limit: int = Query(300, ge=60, le=300),
) -> dict[str, Any]:
    """Run six independent research engines on completed candles; never places orders."""
    try:
        raw = await client.klines(symbol, interval, limit)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        parsed = [parse_okx_kline(row, symbol, interval, now_ms) for row in raw]
        issues = validate_candle_sequence(parsed)
        closed = [c.as_dict() for c in parsed if c.is_closed]
        interval_ms = {"1m":60000,"3m":180000,"5m":300000,"15m":900000,"30m":1800000,
                       "1h":3600000,"2h":7200000,"4h":14400000,"6h":21600000,
                       "8h":28800000,"12h":43200000,"1d":86400000}[interval]
        latest_close = closed[-1]["close_time"] if closed else None
        stale = latest_close is None or now_ms - latest_close > interval_ms * 2
        if issues or stale:
            reasons = list(issues)
            if stale:
                reasons.append("stale_or_missing_latest_closed_candle")
            return {"symbol": symbol, "interval": interval, "status": "data_quality_veto",
                    "issues": reasons, "engines": [],
                    "data_quality": {"valid": False, "closed_candles": len(closed),
                                     "latest_closed_candle_close_time": latest_close,
                                     "latest_data_age_seconds": max(0, (now_ms - latest_close) // 1000) if latest_close else None},
                    "fusion": {"direction": "WAIT", "reason": "Candle sequence failed validation or market data is stale."}}
        result = analyse_market(closed, symbol, interval)
        result["data_quality"] = {"valid": True, "closed_candles": len(closed),
                                  "latest_closed_candle_close_time": closed[-1]["close_time"] if closed else None,
                                  "open_candles_excluded": len(parsed) - len(closed),
                                  "latest_data_age_seconds": max(0, (now_ms - closed[-1]["close_time"]) // 1000) if closed else None}
        calculated_at = datetime.now(timezone.utc).isoformat()
        input_candle_close_time = closed[-1]["close_time"] if closed else None
        for engine in result.get("engines", []):
            engine["calculated_at"] = calculated_at
            engine["input_candle_close_time"] = input_candle_close_time
        result["execution"] = {
            "mode": "research_only", "orders_placed": 0,
            "calculated_at": calculated_at,
            "input_candle_close_time": input_candle_close_time,
        }
        return result
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"Invalid market data: {exc}") from exc
    except MarketDataError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
