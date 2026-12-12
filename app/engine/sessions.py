"""Session intelligence (times in UTC, standard time; London and New York shift 1 h earlier in summer)."""
import numpy as np
import pandas as pd

SESSIONS = {"Asia": (0, 9), "London": (8, 17), "New York": (13, 22)}
ASIAN_RANGE = (0, 7)          # hours used for the Asian range (breakout reference)

def session_view(m15, h1, now_ts):
    now = pd.Timestamp(now_ts, unit="s", tz="UTC")
    day = now.floor("D")
    h = now.hour + now.minute / 60
    active = [k for k, (a, b) in SESSIONS.items() if a <= h < b]
    out = {"utc_time": now.strftime("%H:%M"), "active": active,
           "overlap": "London" in active and "New York" in active}
    a = m15[(m15.index >= day + pd.Timedelta(hours=ASIAN_RANGE[0])) & (m15.index < day + pd.Timedelta(hours=ASIAN_RANGE[1]))]
    out["asian_high"] = float(a.High.max()) if len(a) >= 8 else None
    out["asian_low"] = float(a.Low.min()) if len(a) >= 8 else None
    out["asian_complete"] = now >= day + pd.Timedelta(hours=ASIAN_RANGE[1])
    prev = h1[h1.index < day]
    if len(prev):
        last_day = prev.index[-1].floor("D")
        d = prev[prev.index >= last_day]
        out["pdh"], out["pdl"], out["prev_day"] = float(d.High.max()), float(d.Low.min()), last_day.strftime("%Y-%m-%d")
    else:
        out["pdh"] = out["pdl"] = None
    hist = h1.tail(24 * 70)
    rng = (hist.High - hist.Low)
    wk = hist.index.weekday
    heat = np.full((5, 24), np.nan)
    for d in range(5):
        for hr in range(24):
            v = rng[(wk == d) & (hist.index.hour == hr)]
            if len(v):
                heat[d, hr] = float(v.mean())
    by_hour = [None if np.isnan(x) else round(float(x), 2) for x in np.nanmean(heat, axis=0)] if np.isfinite(heat).any() else [None] * 24
    out["heatmap"] = [[None if np.isnan(x) else round(float(x), 2) for x in row] for row in heat]
    out["avg_range_by_hour"] = by_hour
    out["now_hour"] = now.hour
    return out

def location(h1, px, n=50):
    """Premium / discount inside the recent H1 dealing range."""
    d = h1.tail(n)
    hi, lo = float(d.High.max()), float(d.Low.min())
    pos = (px - lo) / (hi - lo) if hi > lo else 0.5
    zone = "discount" if pos < 0.45 else "premium" if pos > 0.55 else "equilibrium"
    return {"range_high": hi, "range_low": lo, "equilibrium": (hi + lo) / 2, "position": round(pos, 3), "zone": zone}

def displacement(m15, atr15, lookback=12):
    """Three same-direction candles whose combined bodies exceed 2.5 ATR within the last `lookback` bars."""
    d = m15.tail(lookback + 2)
    body = (d.Close - d.Open).values
    best = None
    for i in range(len(body) - 2):
        b = body[i:i + 3]
        if (b > 0).all() and b.sum() >= 2.5 * atr15: best = ("up", float(b.sum()))
        if (b < 0).all() and -b.sum() >= 2.5 * atr15: best = ("down", float(-b.sum()))
    return {"dir": best[0], "size": round(best[1], 2)} if best else {"dir": None, "size": 0.0}

def labelled_swings(df, k=3, n=120):
    """Swing points tagged HH / HL / LH / LL with timestamps, for drawing structure."""
    from app.engine.smc import swings
    d = df.tail(n)
    out, last = [], {"H": None, "L": None}
    for i, p, t, _ in swings(d, k):
        prev = last[t]
        if t == "H": lab = "HH" if prev is None or p > prev else "LH"
        else: lab = "HL" if prev is not None and p > prev else ("LL" if prev is not None else "HL")
        last[t] = p
        out.append({"ts": int(d.index[i].timestamp()), "price": round(p, 2), "label": lab})
    return out
