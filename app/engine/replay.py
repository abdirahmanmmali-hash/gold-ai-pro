"""Walk-forward replay of the live signal engine over stored history (no look-ahead):
at each step only candles closed before that moment are used, then the trade is scored on later M5 candles."""
import numpy as np
import pandas as pd
from app.engine.analysis import analyze
from app.engine.setups import candidates
from app.engine.tracker import track

KEEP = {"M1": 300, "M5": 600, "M15": 600, "H1": 600, "H4": 400}
DUR = {"M1": "1min", "M5": "5min", "M15": "15min", "H1": "1h", "H4": "4h", "D1": "1D"}

def _upto(df, t, n, tf="H1"):
    """Only candles that have CLOSED by time t (index = candle open time)."""
    i = df.index.searchsorted(t - pd.Timedelta(DUR.get(tf, "1h")), side="right")
    return df.iloc[max(0, i - n):i]

def replay(frames, macro=None, step="1h", min_quality=60, cost=0.5, max_hold_h=72, account=10_000,
           risk_pct=1.0, progress=None, start=None, end=None):
    m5 = frames["M5"]
    first = max(frames["H4"].index[min(210, len(frames["H4"]) - 1)], frames["H1"].index[min(210, len(frames["H1"]) - 1)],
                m5.index[min(210, len(m5) - 1)])
    times = pd.date_range(max(first, start or first), end or m5.index[-1], freq=step)
    trades, busy_until = [], None
    for k, t in enumerate(times):
        if progress and k % 200 == 0:
            progress(k, len(times))
        if busy_until is not None and t <= busy_until:
            continue
        fr = {tf: _upto(df, t, KEEP.get(tf, 400), tf) for tf, df in frames.items() if tf in KEEP}
        if any(len(fr[tf]) < 210 for tf in ("M5", "M15", "H1", "H4")):
            continue
        mac = {k2: _upto(v, t, 200, "H1") for k2, v in (macro or {}).items()}
        try:
            a = analyze(fr, macro=mac, now_ts=int(t.timestamp()))
        except Exception:
            continue
        if a["poor_conditions"]:
            continue
        c = [x for x in candidates(a, fr, account, risk_pct) if x["quality"] >= min_quality]
        if not c:
            continue
        s = max(c, key=lambda x: x["quality"])
        s = dict(s, created_at=t, filled_at=t if s["order_type"] == "market" else None, closed_at=None, r=None,
                 status="open" if s["order_type"] == "market" else "pending", tp_hit=0,
                 expires_at=t.timestamp() + s["expires_h"] * 3600)
        fut = m5.loc[(m5.index >= t) & (m5.index <= t + pd.Timedelta(hours=max_hold_h + s["expires_h"]))]
        track(s, fut, max_hold_hrs=max_hold_h, cost=cost)
        if s["status"] in ("pending", "open"):
            if fut.empty or fut.index[-1] < t + pd.Timedelta(hours=max_hold_h):
                continue                                             # ran out of data: unscored
            s["status"] = "timeout"
        busy_until = pd.Timestamp(s["closed_at"]) if s.get("closed_at") is not None else t
        trades.append({"time": t.isoformat(), "setup": s["setup"], "side": s["side"], "quality": s["quality"],
                       "grade": s["grade"], "status": s["status"], "r": s["r"], "regime": s["regime"],
                       "confirmations": s["confirmations"]})
    return trades
