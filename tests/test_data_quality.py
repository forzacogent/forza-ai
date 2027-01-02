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
