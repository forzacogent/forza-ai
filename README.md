# FORZA AI — Crypto Research & Paper Trading

FORZA AI is a research platform for cryptocurrency market analysis. The initial release is a **read-only market-data foundation**. It does not place orders and must not be used to execute live trades.

## Current scope

- Public OKX USDT-settled perpetual market data only.
- Health and service-status endpoints.
- Read-only endpoints for contract universe, live tickers, and confirmed historical candles.
- Explicit paper-only safety boundary.
- No API keys required for public market-data endpoints.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open:
- `/health`
- `/api/status`
- `/api/market/universe`
- `/api/market/ticker?symbol=BTCUSDT`\n- `/api/market/klines?symbol=BTCUSDT&interval=2h&limit=100`
- `/docs`

## Deployment

The repository includes a Render Blueprint. Review it before creating services. The app uses the `PORT` environment variable and binds to `0.0.0.0`.

## Safety

- This version is read-only.
- No live trading endpoints exist.
- Strategy signals, if added later, must use closed candles only.
- Paper execution must remain isolated from real exchange order APIs.
- Do not add exchange trading credentials to this project.

## Roadmap

1. Read-only market-data collector and data-quality checks.
2. Persistent storage and historical ingestion.
3. Six independent analytical engines.
4. Signal fusion and independent risk veto.
5. Conservative paper execution and performance accounting.
6. 30-day forward paper validation.
