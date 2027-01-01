# FORZA AI — Technical Implementation Specification v1.0

Status: approved design baseline; implementation pending.
Execution boundary: paper trading only. No live order endpoints, exchange trading credentials, or real-money execution.

## 1. Product contract

FORZA AI is a research and paper-trading system for liquid cryptocurrency markets. It evaluates markets on a two-hour decision cycle, using multi-timeframe quantitative analysis and AI-assisted context. The system must prefer no trade over a weak trade.

Core principles:
- Closed-candle decisions only; never use an unfinished candle for a signal.
- Every signal must be reproducible from stored input data, strategy version, and configuration.
- AI may summarize and classify context, but cannot create or override a quantitative entry or risk veto.
- Every rejection must carry machine-readable reason codes.
- Paper fills must model fees, spread, slippage, funding, and latency assumptions.
- No claim of profitability or win rate without out-of-sample and forward-paper evidence.

## 2. Service architecture

1. API layer: FastAPI endpoints for health, status, market data, signals, paper portfolio, and metrics.
2. Data adapters: Binance USDⓈ-M public market data; CoinGlass derivatives metrics subject to API entitlement; CoinGecko asset metadata/discovery; optional news provider adapter.
3. Ingestion and validation: normalize timestamps to UTC, validate OHLCV, detect gaps/duplicates/outliers, and record provider/source metadata.
4. Storage: PostgreSQL for candles, market snapshots, features, strategy evaluations, signals, paper orders/fills, portfolio snapshots, and audit events.
5. Feature engine: indicators and market structure calculated from closed candles only.
6. Strategy engines: six independent evaluators.
7. Fusion and risk: combine evidence, apply hard vetoes, and determine eligible paper setups.
8. Paper broker: simulated order lifecycle and realistic cost model.
9. Observability: structured logs, provider health, data freshness, strategy metrics, and daily summaries.

## 3. Timeframes and market universe

- Decision timeframe: 2h.
- Context timeframes: 1d and 4h.
- Execution/refinement timeframe: 15m; it may refine a 2h setup but must not independently bypass the decision cycle.
- Initial universe: active USDT-margined perpetual contracts on Binance, filtered by configurable rolling quote-volume, spread, and data-quality thresholds.
- Rank by liquidity, not by price movement. Exclude newly listed, stale, thin, or anomalous markets.
- Store the universe snapshot and the exact eligibility reason for each symbol.

Initial universe filters are configurable research defaults, not permanent exchange rules. Start with a 24h quote-volume floor of 20m USDT, estimated spread no greater than 10 bps, and at least 250 valid 2h candles. Recalibrate after observing actual coverage and execution costs.

## 4. Data sources and requirements

### Binance USDⓈ-M public API
Use exchange metadata, klines, mark price, premium index/funding, open interest, and order-book/ticker data where available. Respect endpoint weights, rate limits, retries, and provider outages. Public market-data endpoints only.

### CoinGlass
Use funding, open-interest history, liquidations, and long/short positioning only where the account entitlement and endpoint terms permit. Store source, retrieval time, units, and coverage. Missing CoinGlass data must be marked unavailable, never fabricated or silently replaced with zero.

### CoinGecko
Use asset metadata and discovery/cross-reference only. It is not the execution-price source.

### News/context
Use a separately configurable reputable news feed or provider. Persist article URL, publisher, publication time, retrieval time, assets/entities, and classification. Deduplicate syndicated stories. News context can reduce confidence or trigger a risk pause; it cannot independently create a trade.

### Data quality
Reject or quarantine candles with invalid OHLC relationships, negative volume, duplicate open times, timestamp disorder, unexplained gaps, or stale provider timestamps. Preserve raw provider payloads or a replayable normalized record. All timestamps are UTC.

## 5. Six independent strategy engines

Each engine returns: symbol, direction, entry zone, invalidation, target logic, evidence, score, data requirements, strategy version, and rejection reasons. No engine may place orders.

1. Multi-timeframe trend continuation
   - 1d/4h trend alignment using EMA structure and slope.
   - 2h pullback/reclaim confirmation.
   - 15m used only for entry refinement.
   - Reject when higher timeframes conflict or price is excessively extended.

2. Relative-strength momentum
   - Compare normalized 2h and 4h returns against BTC and the eligible-universe median.
   - Require positive/negative relative strength, adequate volume participation, and directional structure.
   - Reject weak breadth, low liquidity, or a momentum move already materially extended.

3. VWAP pullback
   - Use session/anchored VWAP with volume-weighted deviation bands.
   - Require trend context, pullback toward VWAP, and a closed-candle reclaim/rejection.
   - Reject flat/choppy VWAP, abnormal spread, or missing volume.

4. Range breakout and retest
   - Define a prior range from completed 2h candles; require a close outside the range and volume expansion.
   - Prefer a successful retest; avoid chasing a candle far beyond the breakout level.
   - Reject false-break evidence, low volume, or immediate higher-timeframe resistance/support.

5. Mean reversion
   - Conditional strategy only in a demonstrably range-bound regime.
   - Require statistical extension from a rolling mean plus reversal confirmation; use RSI/z-score as supporting features, not standalone triggers.
   - Disable during strong trend, volatility shock, or major scheduled/news risk.

6. Derivatives positioning and squeeze-risk
   - Combine funding, open-interest change, price change, and liquidation/positioning context.
   - Detect crowded positioning and possible squeeze/flush conditions.
   - This engine is a confirmation or risk-warning input; it cannot trade on a single funding or long/short ratio reading.
   - If required derivatives data is unavailable or stale, mark the engine unavailable.

## 6. Regime classification and signal fusion

Classify each symbol/market state as trending, ranging, high-volatility, low-liquidity, or uncertain using volatility, trend strength, breadth, and liquidity features.

Each available strategy emits a direction and normalized score from 0–100. Initial fusion policy:
- Require at least two independent strategy confirmations for a normal setup.
- Require a minimum fused score of 70/100 to become a candidate.
- Penalize correlated evidence so multiple indicators from one underlying price move do not count as independent confirmations.
- Mean reversion is eligible only in a range regime.
- Derivatives data may confirm or reduce confidence, never fabricate missing evidence.
- If long and short evidence conflict materially, reject the setup.
- AI context may apply a documented confidence reduction or risk pause; it cannot raise a failing setup above threshold or remove a veto.
- Return WAIT / NO-TRADE when no setup passes.

All thresholds are versioned configuration and must be tuned on training data only, then frozen for out-of-sample testing.

## 7. Central risk veto and paper sizing

The risk layer runs after signal fusion and before paper order creation. It is independent of strategy code.

Initial conservative paper defaults:
- Risk per setup: 0.25% of paper equity.
- Maximum aggregate open risk: 1.0% of paper equity.
- Maximum concurrent positions: 3.
- Daily loss stop: 1.0% of start-of-day paper equity.
- Pause after 3 consecutive losses pending next scheduled review.
- No averaging down, martingale sizing, or automatic leverage escalation.
- Reject when stop distance, spread, volatility, funding, or estimated slippage makes the setup uneconomic.
- Reject when data is stale, a candle is incomplete, the market is halted/unavailable, or the risk state cannot be calculated.

Position quantity = (paper equity × risk fraction) / absolute(entry price − stop price), adjusted down for contract step size and capped by notional and portfolio exposure limits. Costs and funding must be included in expected-risk and realized-P&L calculations. These are initial test parameters, not a recommendation for real-money trading.

## 8. Paper execution model

Support simulated marketable and limit orders only. Record:
- signal and strategy version;
- decision timestamp and candle close timestamp;
- intended entry, stop, and target;
- order submission/acceptance/rejection;
- simulated fill price, quantity, fee, spread, slippage, and latency;
- funding charges/credits where applicable;
- partial fills, cancellations, stop/target exits, and final realized P&L.

Never assume a fill at the signal candle's close if the signal only became available after that close. Use the next eligible market observation and conservative slippage. Prevent look-ahead and duplicate order creation with idempotency keys.

## 9. Initial API contracts

- GET /health — service health.
- GET /api/status — implementation and safety status.
- GET /api/market/universe — currently eligible contracts and exclusion metadata.
- GET /api/market/klines — normalized OHLCV with candle-closed status.
- GET /api/signals/latest — latest evaluated candidates and rejection reasons.
- GET /api/signals/history — historical signal/evaluation records.
- GET /api/paper/portfolio — equity, exposure, open positions, and risk state.
- GET /api/paper/trades — simulated order/fill history.
- GET /api/metrics/summary — trade count, win rate, expectancy, profit factor, drawdown, fees, and per-strategy breakdown.
- POST /api/paper/positions/close — close a simulated position only; no exchange call.

All write endpoints require explicit paper-mode checks. Live trading routes must not exist.

## 10. Database entities

- instruments: symbol, exchange, contract type, quote asset, status.
- candles: symbol, timeframe, open/close timestamps, OHLCV, source, validation state.
- market_snapshots: funding, open interest, spread, mark/index prices, provider timestamps.
- news_items: URL, publisher, published/retrieved times, asset tags, classification.
- feature_snapshots: calculated features, input candle watermark, feature version.
- strategy_runs: strategy/version, symbol, direction, score, evidence, rejection codes.
- fused_signals: component strategy runs, final score, regime, decision, reason codes.
- paper_orders and paper_fills: simulated lifecycle and execution costs.
- paper_positions and portfolio_snapshots: exposure, equity, realized/unrealized P&L.
- audit_events: append-only record of configuration and decision changes.

Use unique constraints on symbol/timeframe/open_time and idempotency keys for evaluations/orders. Store timestamps as timezone-aware UTC.

## 11. Testing and validation gates

1. Unit tests: indicators, candle validation, regime logic, each strategy, scoring, risk veto, sizing, fees, and P&L.
2. Integration tests: provider adapters with recorded fixtures, database persistence, API contracts, retry/rate-limit behavior, and provider outages.
3. Historical backtests: chronological splits, walk-forward evaluation, no look-ahead, realistic fees/spread/slippage/funding, and delisted/unavailable data considerations. Avoid optimizing on the test period.
4. Paper forward test: minimum 30 calendar days after all gates pass, with immutable daily records and no parameter changes mid-test unless the run is explicitly restarted.

Report per-strategy and portfolio: sample size, win rate, average win/loss, expectancy, profit factor, max drawdown, exposure, turnover, costs, rejected setups, missed/invalid data, and performance by regime. Compare against simple baselines. A high win rate alone is not proof of edge.

Release gates:
- No critical data-integrity or look-ahead defects.
- All risk-veto and paper-only safety tests pass.
- Backtest results are reproducible from stored data/config versions.
- Out-of-sample results remain positive after conservative costs, with acceptable drawdown.
- Forward-paper test completes without safety violations.
- If evidence is weak or sample size inadequate, remain in research mode.

## 12. Build sequence

Phase A: data validation, provider adapters, normalized models, and persistence.
Phase B: feature calculations and regime classification.
Phase C: six isolated strategy engines with unit tests.
Phase D: fusion, risk veto, paper broker, and audit trail.
Phase E: metrics dashboard, daily summaries, and 30-day forward-paper validation.

Do not start live trading integration. The project is explicitly research and paper execution only.
