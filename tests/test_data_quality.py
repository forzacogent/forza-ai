from app.data_quality import parse_binance_kline, validate_candle_sequence

def row(open_time=0, close_time=7199999):
    return [open_time, "100", "110", "90", "105", "12", close_time, "1260", 42, "6", "630", "0"]

def test_closed_candle():
    assert parse_binance_kline(row(), "BTCUSDT", "2h", 7200001).is_closed

def test_open_candle():
    assert not parse_binance_kline(row(0, 7200000), "BTCUSDT", "2h", 7200000).is_closed

def test_rejects_bad_ohlc():
    bad = row(); bad[2] = "99"
    try: parse_binance_kline(bad, "BTCUSDT", "2h", 8000000)
    except ValueError as exc: assert "high" in str(exc)
    else: raise AssertionError("invalid OHLC accepted")

def test_duplicate_detected():
    c = parse_binance_kline(row(), "BTCUSDT", "2h", 8000000)
    assert any(x.startswith("duplicate_open_time") for x in validate_candle_sequence([c, c]))
