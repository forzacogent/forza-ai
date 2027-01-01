from __future__ import annotations

from math import isfinite, sqrt
from statistics import mean, pstdev
from typing import Any


def _ema(values: list[float], period: int) -> list[float]:
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(alpha * value + (1.0 - alpha) * out[-1])
    return out


def _rsi(values: list[float], period: int = 14) -> float:
    changes = [b - a for a, b in zip(values[-period-1:], values[-period:])]
    gains = sum(max(x, 0.0) for x in changes) / period
    losses = sum(max(-x, 0.0) for x in changes) / period
    if losses == 0:
        return 100.0 if gains else 50.0
    rs = gains / losses
    return 100.0 - 100.0 / (1.0 + rs)


def _atr(candles: list[dict[str, Any]], period: int = 14) -> float:
    ranges = []
    for prev, cur in zip(candles[-period-1:-1], candles[-period:]):
        high, low, prev_close = float(cur["high"]), float(cur["low"]), float(prev["close"])
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return mean(ranges)


def _result(name: str, direction: str, confidence: float, reason: str) -> dict[str, Any]:
    return {"engine": name, "direction": direction, "confidence": round(max(0, min(100, confidence)), 1), "reason": reason}


def analyse(candles: list[dict[str, Any]], symbol: str, interval: str) -> dict[str, Any]:
    """Six transparent, deterministic research engines. Closed candles only."""
    if len(candles) < 60:
        return {"symbol": symbol, "interval": interval, "status": "insufficient_data",
                "required_closed_candles": 60, "available_closed_candles": len(candles),
                "engines": [], "fusion": {"direction": "WAIT", "reason": "At least 60 closed candles are required."}}
    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    volumes = [float(c["volume"]) for c in candles]
    if not all(isfinite(x) and x > 0 for x in closes + highs + lows) or not all(isfinite(x) and x >= 0 for x in volumes):
        return {"symbol": symbol, "interval": interval, "status": "invalid_data", "engines": [],
                "fusion": {"direction": "WAIT", "reason": "Non-finite or invalid candle values."}}
    last = closes[-1]
    engines: list[dict[str, Any]] = []

    fast, slow = _ema(closes, 12)[-1], _ema(closes, 26)[-1]
    trend_dir = "LONG" if fast > slow and last > fast else "SHORT" if fast < slow and last < fast else "NEUTRAL"
    engines.append(_result("EMA trend", trend_dir, 58 + min(35, abs(fast-slow)/last*2500),
                           "12/26 EMA alignment and price position."))

    rsi = _rsi(closes)
    rsi_dir = "LONG" if rsi >= 55 and rsi < 72 else "SHORT" if rsi <= 45 and rsi > 28 else "NEUTRAL"
    engines.append(_result("RSI momentum", rsi_dir, 55 + min(35, abs(rsi-50)*1.1),
                           f"14-period RSI is {rsi:.1f}."))

    macd_line = _ema(closes, 12)[-1] - _ema(closes, 26)[-1]
    macd_hist = macd_line - (_ema([_ema(closes, 12)[i] - _ema(closes, 26)[i] for i in range(len(closes))], 9)[-1])
    macd_dir = "LONG" if macd_hist > 0 and macd_line > 0 else "SHORT" if macd_hist < 0 and macd_line < 0 else "NEUTRAL"
    engines.append(_result("MACD momentum", macd_dir, 55 + min(35, abs(macd_hist)/last*5000),
                           "MACD line and histogram direction."))

    prior_high, prior_low = max(highs[-21:-1]), min(lows[-21:-1])
    breakout_dir = "LONG" if last > prior_high else "SHORT" if last < prior_low else "NEUTRAL"
    breakout_conf = 75 + min(20, abs(last-(prior_high if breakout_dir == "LONG" else prior_low))/last*5000) if breakout_dir != "NEUTRAL" else 50
    engines.append(_result("Donchian breakout", breakout_dir, breakout_conf,
                           "Close versus the previous 20-candle high/low."))

    window = closes[-20:]
    mid, deviation = mean(window), pstdev(window)
    z = (last-mid)/(deviation or 1e-12)
    mr_dir = "LONG" if z <= -1.8 else "SHORT" if z >= 1.8 else "NEUTRAL"
    engines.append(_result("Bollinger mean reversion", mr_dir, 55 + min(35, abs(z)*12),
                           f"20-candle price z-score is {z:.2f}; contrarian signal."))

    recent_vol = mean(volumes[-5:])
    baseline_vol = mean(volumes[-30:-5])
    volume_ratio = recent_vol/(baseline_vol or 1e-12)
    flow_dir = trend_dir if volume_ratio >= 1.25 else "NEUTRAL"
    engines.append(_result("Volume-confirmed trend", flow_dir, 55 + min(35, (volume_ratio-1)*20),
                           f"Recent/ baseline volume ratio is {volume_ratio:.2f}."))

    votes = {d: sum(1 for e in engines if e["direction"] == d) for d in ("LONG", "SHORT")}
    chosen = max(votes, key=votes.get)
    agreement = votes[chosen]
    confidence = mean(e["confidence"] for e in engines if e["direction"] == chosen) if agreement else 0
    atr = _atr(candles)
    atr_pct = atr / last * 100
    vetoes = []
    if agreement < 4:
        vetoes.append("Fewer than four of six engines agree.")
    if confidence < 65:
        vetoes.append("Average agreeing-engine confidence is below 65%.")
    if atr_pct > 4.5:
        vetoes.append("Two-hour ATR exceeds 4.5% of price.")
    if votes["LONG"] and votes["SHORT"]:
        if max(votes.values()) - min(votes.values()) < 2:
            vetoes.append("Directional disagreement is too high.")
    direction = chosen if not vetoes else "WAIT"
    stop_distance = atr * 1.5
    entry = last
    stop = entry - stop_distance if chosen == "LONG" else entry + stop_distance
    target = entry + stop_distance * 2 if chosen == "LONG" else entry - stop_distance * 2
    return {
        "symbol": symbol, "interval": interval, "status": "ready", "last_closed_price": entry,
        "engines": engines,
        "fusion": {"direction": direction, "raw_majority": chosen, "agreement": agreement,
                   "total_engines": 6, "confidence": round(confidence, 1),
                   "risk_vetoes": vetoes, "reason": "All minimum filters passed." if not vetoes else "Risk veto: " + " ".join(vetoes),
                   "paper_reference": {"entry": round(entry, 8), "stop_loss": round(stop, 8),
                                       "take_profit_2r": round(target, 8), "risk_reward": 2.0,
                                       "atr_14": round(atr, 8), "atr_percent": round(atr_pct, 3)} if direction != "WAIT" else None},
        "disclaimer": "Research output only; not a recommendation or live order. Validate out-of-sample before use."
    }
