from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable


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
    trade_count: int
    is_closed: bool
    source: str = "okx_usdt_swap"

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol, "interval": self.interval,
            "open_time": self.open_time, "close_time": self.close_time,
            "open": str(self.open), "high": str(self.high), "low": str(self.low),
            "close": str(self.close), "volume": str(self.volume),
            "quote_volume": str(self.quote_volume), "trade_count": self.trade_count,
            "is_closed": self.is_closed, "source": self.source,
        }


def _decimal(value: Any, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} is not a valid decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def parse_binance_kline(row: list[Any], symbol: str, interval: str,
                        now_ms: int | None = None) -> Candle:
    if len(row) < 11:
        raise ValueError("Binance kline row must contain at least 11 fields")
    now_ms = now_ms if now_ms is not None else int(datetime.now(timezone.utc).timestamp() * 1000)
    open_time, close_time = int(row[0]), int(row[6])
    values = {name: _decimal(row[index], name) for name, index in
              (("open", 1), ("high", 2), ("low", 3), ("close", 4),
               ("volume", 5), ("quote_volume", 7))}
    if min(values["open"], values["high"], values["low"], values["close"]) <= 0:
        raise ValueError("OHLC prices must be positive")
    if values["high"] < max(values["open"], values["close"], values["low"]):
        raise ValueError("high is inconsistent with OHLC values")
    if values["low"] > min(values["open"], values["close"], values["high"]):
        raise ValueError("low is inconsistent with OHLC values")
    if values["volume"] < 0 or values["quote_volume"] < 0:
        raise ValueError("volume cannot be negative")
    if close_time < open_time:
        raise ValueError("candle close_time precedes open_time")
    return Candle(
        symbol=symbol, interval=interval, open_time=open_time, close_time=close_time,
        trade_count=int(row[8]), is_closed=close_time < now_ms, **values
    )


def validate_candle_sequence(candles: Iterable[Candle]) -> list[str]:
    issues: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    previous: dict[tuple[str, str], int] = {}
    for candle in candles:
        key = (candle.symbol, candle.interval, candle.open_time)
        if key in seen:
            issues.append(f"duplicate_open_time:{candle.symbol}:{candle.interval}:{candle.open_time}")
        seen.add(key)
        series = (candle.symbol, candle.interval)
        if series in previous and candle.open_time <= previous[series]:
            issues.append(f"non_increasing_timestamp:{candle.symbol}:{candle.interval}:{candle.open_time}")
        previous[series] = candle.open_time
    return issues
