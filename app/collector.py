import time
from app import config, db

# Yahoo: refresh slow timeframes less often to stay well under its rate limits
YAHOO_EVERY = {"M1": 60, "M5": 60, "M15": 180, "H1": 600, "H4": 600, "D1": 1800}
_last = {}

def collect_once(reader):
    """Backfills history on first run, then refreshes the latest 300 candles per timeframe."""
    db.set_state("broker_offset", reader.offset_hours)
    for tf in config.TIMEFRAMES:
        if reader.kind == "yahoo" and time.time() - _last.get(tf, 0) < YAHOO_EVERY[tf]:
            continue
        _last[tf] = time.time()
        have = db.candle_count(reader.symbol, tf)
        n = config.BACKFILL[tf] if have < 300 else 300
        rows = reader.rates(tf, n)
        if reader.kind == "yahoo":
            from app import live_candles
            live_candles.merge_history(reader.symbol, tf, rows)      # keep the real-time candles intact
        else:
            db.upsert_candles(reader.symbol, tf, rows)
        if have < 300:
            print(f"[collect] backfilled {tf}")


def collect_macro():
    """DXY and 10-year yield, hourly. Failures are reported but never stop the program."""
    from app.yahoo_reader import macro_rates
    got = []
    for name, sym in config.MACRO.items():
        try:
            have = db.candle_count(name, "H1")
            db.upsert_candles(name, "H1", macro_rates(sym, 3000 if have < 300 else 100))
            got.append(name)
        except Exception as e:
            print(f"[macro] {name} unavailable: {e}")
    return got
