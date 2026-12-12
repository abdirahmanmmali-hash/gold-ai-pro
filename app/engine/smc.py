"""Smart Money Concepts on one timeframe (DataFrame with Open, High, Low, Close).
All functions use only information available at each bar (swings are confirmed `k` bars later)."""
import numpy as np

def swings(df, k=3):
    """Confirmed swing points: [(index, price, 'H'|'L', confirmed_at_index)]."""
    h, l, n, out = df.High.values, df.Low.values, len(df), []
    for i in range(k, n - k):
        if h[i] == h[i - k:i + k + 1].max() and (h[i] > h[i - k:i]).all():
            out.append((i, float(h[i]), "H", i + k))
        if l[i] == l[i - k:i + k + 1].min() and (l[i] < l[i - k:i]).all():
            out.append((i, float(l[i]), "L", i + k))
    return out

def structure(df, k=3):
    """Break of structure (BOS) and change of character (CHOCH) from closes beyond confirmed swings.
    Returns (events, trend): events [{i, kind, dir, level}], trend 'up'|'down'|None."""
    sw = swings(df, k)
    c = df.Close.values
    events, trend = [], None
    last_h = last_l = None
    by_conf = {}
    for s in sw:
        by_conf.setdefault(s[3], []).append(s)
    broken_h = broken_l = True
    for i in range(len(df)):
        for s in by_conf.get(i, []):
            if s[2] == "H": last_h, broken_h = s, False
            else: last_l, broken_l = s, False
        if last_h and not broken_h and c[i] > last_h[1]:
            kind = "BOS" if trend in (None, "up") else "CHOCH"
            events.append({"i": i, "kind": kind, "dir": "up", "level": last_h[1], "swing_i": last_h[0]})
            trend, broken_h = "up", True
        if last_l and not broken_l and c[i] < last_l[1]:
            kind = "BOS" if trend in (None, "down") else "CHOCH"
            events.append({"i": i, "kind": kind, "dir": "down", "level": last_l[1], "swing_i": last_l[0]})
            trend, broken_l = "down", True
    return events, trend

def fvgs(df, min_size=0.0):
    """Fair value gaps still open at the last bar: [{i, dir, top, bottom}]."""
    h, l, out = df.High.values, df.Low.values, []
    n = len(df)
    for i in range(2, n):
        if l[i] > h[i - 2] and l[i] - h[i - 2] > min_size:             # bullish gap
            top, bot = l[i], h[i - 2]
            later = l[i + 1:] if i + 1 < n else np.array([])
            if not (later <= bot).any():                               # not fully filled
                filled_top = min(top, later.min()) if len(later) else top
                out.append({"i": i, "dir": "up", "top": float(filled_top), "bottom": float(bot)})
        if h[i] < l[i - 2] and l[i - 2] - h[i] > min_size:             # bearish gap
            top, bot = l[i - 2], h[i]
            later = h[i + 1:] if i + 1 < n else np.array([])
            if not (later >= top).any():
                filled_bot = max(bot, later.max()) if len(later) else bot
                out.append({"i": i, "dir": "down", "top": float(top), "bottom": float(filled_bot)})
    return [g for g in out if g["top"] > g["bottom"]]

def order_blocks(df, events, lookback=10):
    """Last opposite candle before the impulse that broke structure. Kept while price hasn't closed through it.
    [{i, dir, top, bottom, tested}]"""
    o, c, h, l = df.Open.values, df.Close.values, df.High.values, df.Low.values
    out = []
    for e in events:
        j = e["i"]
        for m in range(j - 1, max(j - lookback, 0) - 1, -1):
            if (e["dir"] == "up" and c[m] < o[m]) or (e["dir"] == "down" and c[m] > o[m]):
                top, bot = float(h[m]), float(l[m])
                after_c, after_l, after_h = c[j + 1:], l[j + 1:], h[j + 1:]
                if e["dir"] == "up":
                    if (after_c < bot).any(): break                   # closed through: dead
                    tested = bool((after_l <= top).any())
                else:
                    if (after_c > top).any(): break
                    tested = bool((after_h >= bot).any())
                out.append({"i": m, "dir": e["dir"], "top": top, "bottom": bot, "tested": tested, "bos_i": j})
                break
    return out

def sweeps(df, k=3, lookback=60, recent=3):
    """Liquidity sweeps in the last `recent` bars: wick beyond a prior swing, close back inside.
    [{i, dir, level}] where dir 'up' = sell-side liquidity taken (bullish), 'down' = buy-side taken (bearish)."""
    sw = swings(df, k)
    h, l, c, n, out = df.High.values, df.Low.values, df.Close.values, len(df), []
    for i in range(max(0, n - recent), n):
        prior = [s for s in sw if s[3] < i and s[0] >= i - lookback]
        lows = [s[1] for s in prior if s[2] == "L"]
        highs = [s[1] for s in prior if s[2] == "H"]
        swept_l = [v for v in lows if l[i] < v < c[i]]
        swept_h = [v for v in highs if c[i] < v < h[i]]
        if swept_l: out.append({"i": i, "dir": "up", "level": float(min(swept_l))})
        if swept_h: out.append({"i": i, "dir": "down", "level": float(max(swept_h))})
    return out

def liquidity_pools(df, k=3, tol=None, lookback=120):
    """Equal highs / lows (two or more swings within `tol`) that price hasn't taken yet."""
    sw = [s for s in swings(df, k) if s[0] >= len(df) - lookback]
    tol = tol if tol is not None else float((df.High - df.Low).tail(50).mean()) * 0.25
    hi_after = lambda i: df.High.values[i + 1:].max() if i + 1 < len(df) else -np.inf
    lo_after = lambda i: df.Low.values[i + 1:].min() if i + 1 < len(df) else np.inf
    pools = []
    for kind in ("H", "L"):
        pts = sorted([s for s in sw if s[2] == kind], key=lambda s: s[1])
        for a, b in zip(pts, pts[1:]):
            if abs(a[1] - b[1]) <= tol:
                lvl = max(a[1], b[1]) if kind == "H" else min(a[1], b[1])
                last = max(a[0], b[0])
                taken = hi_after(last) > lvl if kind == "H" else lo_after(last) < lvl
                if not taken:
                    pools.append({"side": "buy-side" if kind == "H" else "sell-side", "level": float(lvl)})
    return pools
