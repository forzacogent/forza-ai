from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

INTERVAL_MS = {"1m":60000,"3m":180000,"5m":300000,"15m":900000,"30m":1800000,
               "1h":3600000,"2h":7200000,"4h":14400000,"6h":21600000,
               "8h":28800000,"12h":43200000,"1d":86400000}

@dataclass(frozen=True)
class Candle:
    symbol: str
    interval: str
    open_time: int
    close_time: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal
    trade_count: int | None
    is_closed: bool
    source: str = "okx_usdt_swap"

    def as_dict(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "interval": self.interval, "open_time": self.open_time,
                "close_time": self.close_time, "open": str(self.open), "high": str(self.high),
                "low": str(self.low), "close": str(self.close), "volume": str(self.volume),
                "quote_volume": str(self.quote_volume), "trade_count": self.trade_count,
                "is_closed": self.is_closed, "source": self.source}

def _decimal(value: Any, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} is not a valid decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result

def parse_okx_kline(row: list[Any], symbol: str, interval: str,
                    now_ms: int | None = None) -> Candle:
    """Parse native OKX candle: ts,o,h,l,c,vol,volCcy,volCcyQuote,confirm."""
    if len(row) < 9:
        raise ValueError("OKX candle row must contain at least 9 fields")
    if interval not in INTERVAL_MS:
        raise ValueError(f"Unsupported candle interval: {interval}")
    now_ms = now_ms if now_ms is not None else int(datetime.now(timezone.utc).timestamp() * 1000)
    open_time = int(row[0])
    close_time = open_time + INTERVAL_MS[interval] - 1
    values = {name: _decimal(row[index], name) for name, index in
              (("open",1),("high",2),("low",3),("close",4),("volume",6),("quote_volume",7))}
    if min(values["open"], values["high"], values["low"], values["close"]) <= 0:
        raise ValueError("OHLC prices must be positive")
    if values["high"] < max(values["open"], values["close"], values["low"]):
        raise ValueError("high is inconsistent with OHLC values")
    if values["low"] > min(values["open"], values["close"], values["high"]):
        raise ValueError("low is inconsistent with OHLC values")
    if values["volume"] < 0 or values["quote_volume"] < 0:
        raise ValueError("volume cannot be negative")
    confirm = str(row[8])
    if confirm not in {"0", "1"}:
        raise ValueError("OKX candle confirmation flag is invalid")
    return Candle(symbol=symbol, interval=interval, open_time=open_time, close_time=close_time,
                  trade_count=None, is_closed=(confirm == "1"), **values)

def validate_candle_sequence(candles: Iterable[Candle]) -> list[str]:
    issues: list[str] = []
    seen: set[tuple[str,str,int]] = set()
    previous: dict[tuple[str,str], int] = {}
    for candle in candles:
        key = (candle.symbol,candle.interval,candle.open_time)
        if key in seen:
            issues.append(f"duplicate_open_time:{candle.symbol}:{candle.interval}:{candle.open_time}")
        seen.add(key)
        series = (candle.symbol,candle.interval)
        if series in previous:
            delta = candle.open_time - previous[series]
            if delta <= 0:
                issues.append(f"non_increasing_timestamp:{candle.symbol}:{candle.interval}:{candle.open_time}")
            elif delta != INTERVAL_MS[candle.interval]:
                issues.append(f"candle_gap:{candle.symbol}:{candle.interval}:{previous[series]}:{candle.open_time}")
        previous[series] = candle.open_time
    return issues
