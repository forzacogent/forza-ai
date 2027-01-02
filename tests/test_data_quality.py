from app.data_quality import parse_okx_kline, validate_candle_sequence

def row(ts=0, confirm="1"):
    return [str(ts), "100", "110", "90", "105", "10", "12", "1260", confirm]

def test_confirmed_closed_candle():
    assert parse_okx_kline(row(), "BTCUSDT", "2h", 7200001).is_closed

def test_unconfirmed_candle_is_open():
    assert not parse_okx_kline(row(confirm="0"), "BTCUSDT", "2h", 7200001).is_closed

def test_rejects_bad_ohlc():
    bad = row()
    bad[2] = "99"
    try:
        parse_okx_kline(bad, "BTCUSDT", "2h", 8000000)
    except ValueError as exc:
        assert "high" in str(exc)
    else:
        raise AssertionError("invalid OHLC accepted")

def test_duplicate_detected():
    candle = parse_okx_kline(row(), "BTCUSDT", "2h", 8000000)
    assert any(x.startswith("duplicate_open_time") for x in validate_candle_sequence([candle, candle]))

def test_missing_candle_detected():
    a = parse_okx_kline(row(0), "BTCUSDT", "2h", 8000000)
    b = parse_okx_kline(row(14400000), "BTCUSDT", "2h", 8000000)
    assert any(x.startswith("candle_gap") for x in validate_candle_sequence([a, b]))


def test_walk_forward_backtest_reports_all_six_engines():
    from app.backtest import run_backtest
    candles = []
    price = 100.0
    for i in range(130):
        price *= 1.001 if i % 9 else 0.997
        candles.append({
            "open_time": i * 7200000,
            "close_time": (i + 1) * 7200000 - 1,
            "open": str(price * 0.999), "high": str(price * 1.003),
            "low": str(price * 0.997), "close": str(price),
            "volume": str(100 + (i % 13) * 5),
        })
    result = run_backtest(candles, "BTCUSDT", "2h")
    assert result["candles_tested"] == 130
    assert result["method"] == "walk_forward_next_open_stop_first"
    assert len(result["engines"]) == 6
    assert all("metrics" in engine for engine in result["engines"])


def test_backtest_rejects_insufficient_history():
    from app.backtest import run_backtest
    try:
        run_backtest([], "BTCUSDT", "2h")
    except ValueError as exc:
        assert "80" in str(exc)
    else:
        raise AssertionError("insufficient history accepted")
