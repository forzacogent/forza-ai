from __future__ import annotations

from math import isfinite
from statistics import mean
from typing import Any

from app.strategy import analyse


def _atr(candles: list[dict[str, Any]], period: int = 14) -> float:
    sample = candles[-period-1:]
    ranges = []
    for previous, current in zip(sample, sample[1:]):
        high, low, previous_close = float(current["high"]), float(current["low"]), float(previous["close"])
        ranges.append(max(high-low, abs(high-previous_close), abs(low-previous_close)))
    return mean(ranges) if ranges else 0.0


def _metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    returns = [float(t["net_return_pct"]) for t in trades]
    equity, peak, max_drawdown = 1.0, 1.0, 0.0
    gross_profit = gross_loss = 0.0
    for value in returns:
        equity *= 1.0 + value / 100.0
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak-equity) / peak * 100.0)
        if value > 0:
            gross_profit += value
        elif value < 0:
            gross_loss += abs(value)
    wins = sum(1 for value in returns if value > 0)
    return {
        "trades": len(trades),
        "win_rate_pct": round(wins / len(trades) * 100.0, 2) if trades else 0.0,
        "net_return_pct": round((equity-1.0) * 100.0, 3),
        "expectancy_pct_per_trade": round(mean(returns), 4) if returns else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (None if not gross_profit else "infinite"),
        "max_drawdown_pct": round(max_drawdown, 3),
        "average_hold_candles": round(mean(t["hold_candles"] for t in trades), 2) if trades else 0.0,
    }


def run_backtest(
    candles: list[dict[str, Any]],
    symbol: str,
    interval: str,
    fee_bps_per_side: float = 5.0,
    slippage_bps_per_side: float = 2.0,
    max_hold_candles: int = 12,
) -> dict[str, Any]:
    """Walk-forward test: signal at close, enter next candle open, conservative stop-first fills."""
    if not 0 <= fee_bps_per_side <= 100 or not 0 <= slippage_bps_per_side <= 100:
        raise ValueError("Fee and slippage assumptions must be between 0 and 100 bps per side")
    if max_hold_candles < 1 or max_hold_candles > 100:
        raise ValueError("max_hold_candles must be between 1 and 100")
    if len(candles) < 80:
        raise ValueError("At least 80 closed candles are required for a meaningful warm-up and test window")
    for candle in candles:
        values = [float(candle[key]) for key in ("open", "high", "low", "close")]
        if not all(isfinite(value) and value > 0 for value in values):
            raise ValueError("Backtest candle contains invalid OHLC values")

    total_cost_pct = (2.0 * (fee_bps_per_side + slippage_bps_per_side)) / 100.0
    names = [e["engine"] for e in analyse(candles[:80], symbol, interval).get("engines", [])]
    trade_map: dict[str, list[dict[str, Any]]] = {name: [] for name in names}
    next_available_index = {name: 60 for name in names}
    for signal_index in range(59, len(candles)-1):
        history = candles[:signal_index+1]
        result = analyse(history, symbol, interval)
        if result.get("status") != "ready" or result.get("fusion", {}).get("direction") not in ("LONG", "SHORT"):
            continue
        atr = _atr(history)
        if atr <= 0 or not isfinite(atr):
            continue
        entry_bar = candles[signal_index+1]
        entry = float(entry_bar["open"])
        if entry <= 0:
            continue
        risk_distance = atr * 1.5
        for engine in result.get("engines", []):
            direction = engine.get("direction")
            if direction != result["fusion"]["direction"] or signal_index + 1 < next_available_index[engine["engine"]]:
                continue
            stop = entry-risk_distance if direction == "LONG" else entry+risk_distance
            target = entry+risk_distance*2 if direction == "LONG" else entry-risk_distance*2
            exit_price = float(candles[min(signal_index+max_hold_candles, len(candles)-1)]["close"])
            exit_reason = "time_exit"
            exit_index = min(signal_index+max_hold_candles, len(candles)-1)
            for bar_index in range(signal_index+1, exit_index+1):
                bar = candles[bar_index]
                high, low = float(bar["high"]), float(bar["low"])
                stop_hit = low <= stop if direction == "LONG" else high >= stop
                target_hit = high >= target if direction == "LONG" else low <= target
                # If both levels are touched in one OHLC candle, assume the adverse stop filled first.
                if stop_hit:
                    exit_price, exit_reason, exit_index = stop, "stop_loss", bar_index
                    break
                if target_hit:
                    exit_price, exit_reason, exit_index = target, "take_profit", bar_index
                    break
            gross = ((exit_price-entry)/entry*100.0) * (1 if direction == "LONG" else -1)
            net = gross-total_cost_pct
            trade_map[engine["engine"]].append({
                "direction": direction, "signal_candle_close_time": history[-1]["close_time"],
                "entry_time": entry_bar["open_time"], "entry_price": round(entry, 8),
                "exit_time": candles[exit_index]["close_time"], "exit_price": round(exit_price, 8),
                "exit_reason": exit_reason, "gross_return_pct": round(gross, 4),
                "estimated_cost_pct": round(total_cost_pct, 4), "net_return_pct": round(net, 4),
                "hold_candles": exit_index-signal_index,
            })
            next_available_index[engine["engine"]] = exit_index + 1

    engines = []
    for name, trades in trade_map.items():
        engines.append({"engine": name, "metrics": _metrics(trades), "sample_trades": trades[-20:]})
    return {
        "symbol": symbol, "interval": interval, "method": "walk_forward_next_open_stop_first",
        "candles_tested": len(candles), "warmup_candles": 60,
        "assumptions": {"fee_bps_per_side": fee_bps_per_side,
                        "slippage_bps_per_side": slippage_bps_per_side,
                        "total_round_trip_cost_pct": round(total_cost_pct, 4),
                        "risk_distance_atr_multiple": 1.5, "reward_risk_ratio": 2.0,
                        "max_hold_candles": max_hold_candles,
                        "same_candle_stop_and_target": "stop_loss_first"},
        "engines": engines,
        "warning": "Historical simulation is not proof of future performance. Results are sensitive to execution assumptions and limited history.",
    }
