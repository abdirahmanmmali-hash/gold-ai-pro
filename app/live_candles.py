"""Real-time candles built from the live spot price (Swissquote, polled every few seconds).

Yahoo candles arrive several minutes late, so while live prices are flowing the most recent candles are built
here from every price update, and Yahoo only fills in older history (see YahooReader.rates). The engine,
trade tracking (stop-loss / take-profit) and the dashboard therefore see the market within seconds."""
import time

from app import db

TF_SEC = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400}
LIVE_WINDOW = 15 * 60          # newest 15 minutes belong to the live builder while it is running


def active(max_age=120):
    """True while live prices were applied in the last `max_age` seconds."""
    return time.time() - float(db.get_state("live_candles_at") or 0) < max_age


def update(symbol, tick):
    """Fold one price into the current M1..H4 candles. Uses the bid, like broker charts."""
    if not tick or not tick.get("bid"):
        return False
    t, px = int(tick.get("time") or time.time()), float(tick["bid"])
    if time.time() - t > 60:
        return False                                            # stale quote (market closed): don't paint candles
    rows = {}
    for tf, sec in TF_SEC.items():
        start = t - t % sec
        cur = db.q("SELECT open, high, low, close, tick_volume FROM candles WHERE symbol=%s AND tf=%s AND ts=%s",
                   (symbol, tf, start))
        if cur:
            c = cur[0]
            rows[tf] = (start, c["open"], max(c["high"], px), min(c["low"], px), px, int(c["tick_volume"] or 0) + 1)
        else:
            prev = db.q("SELECT close FROM candles WHERE symbol=%s AND tf=%s AND ts<%s ORDER BY ts DESC LIMIT 1",
                        (symbol, tf, start))
            o = prev[0]["close"] if prev and tf != "M1" and abs(prev[0]["close"] - px) < 0.01 * px else px
            rows[tf] = (start, o, max(o, px), min(o, px), px, 1)
    for tf, r in rows.items():
        db.upsert_candles(symbol, tf, [r])
    db.set_state("live_candles_at", time.time())
    return True


def merge_history(symbol, tf, rows, now=None):
    """Store candles from a delayed source without wiping out the live ones: recent candles keep the live close
    and combine highs/lows; older candles (fully in the past) are stored as they come."""
    now = now or time.time()
    sec = TF_SEC.get(tf)
    if not sec or not active():
        db.upsert_candles(symbol, tf, rows)
        return
    old = [r for r in rows if r[0] + sec <= now - LIVE_WINDOW]
    recent = [r for r in rows if r[0] + sec > now - LIVE_WINDOW]
    db.upsert_candles(symbol, tf, old)
    out = []
    for t, o, h, l, c, v in recent:
        cur = db.q("SELECT high, low, close, tick_volume FROM candles WHERE symbol=%s AND tf=%s AND ts=%s", (symbol, tf, t))
        if cur:
            x = cur[0]
            out.append((t, o, max(h, x["high"]), min(l, x["low"]), x["close"], max(int(v or 0), int(x["tick_volume"] or 0))))
        else:
            out.append((t, o, h, l, c, v))
    db.upsert_candles(symbol, tf, out)
