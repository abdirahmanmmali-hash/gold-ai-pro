"""Replays real candles against a signal.
pending -> open -> won (TP3) / invalidated (closed beyond the invalidation level before entry) / lost (stop before TP1) / stopped (breakeven stop after TP1 or TP2) / timeout / expired.
Position is split in thirds: 1/3 closes at TP1, 1/3 at TP2, 1/3 at TP3. After TP1 the stop moves to entry.
Inside one candle the stop is checked before targets (pessimistic)."""
import pandas as pd

LIVE = ("pending", "open")

def _levels(s):
    return [s.get("tp1"), s.get("tp2"), s.get("tp3") or s.get("tp")]

def _result(s, k, exit_px=None, cost=0.0):
    """R for the whole position: thirds closed at TP1..TPk, the rest at exit_px."""
    risk = abs(s["entry"] - s["sl"])
    d = 1 if s["side"] == "BUY" else -1
    lv = _levels(s)
    parts = [d * (lv[i] - s["entry"]) / risk for i in range(k)]
    rest = 0.0 if exit_px is None else d * (float(exit_px) - s["entry"]) / risk
    parts += [rest] * (3 - k)
    return float(round(sum(parts) / 3 - cost / risk, 2))

def track(s, bars, pending_hrs=24, max_hold_hrs=72, cost=0.5):
    if s["status"] not in LIVE:
        return s
    s["tp_hit"] = int(s.get("tp_hit") or 0)
    d = 1 if s["side"] == "BUY" else -1
    lv = _levels(s)
    created = pd.Timestamp(s["created_at"])
    t0 = pd.Timestamp(s["filled_at"] or s["created_at"])
    sel = (bars.index >= created) if s["status"] == "pending" else (bars.index > t0)
    for t, b in bars[sel].iterrows():
        if s["status"] == "pending":
            exp = s.get("expires_at")
            expired = (t.timestamp() > float(exp)) if exp else (t - created).total_seconds() > pending_hrs * 3600
            if expired:
                s["status"], s["closed_at"] = "expired", t; break
            if s["order_type"] == "limit":
                fill = b.Low <= s["entry"] if d == 1 else b.High >= s["entry"]
            else:
                fill = b.High >= s["entry"] if d == 1 else b.Low <= s["entry"]
            if not fill:
                inv = s.get("invalid_level")            # price ran through the level without filling us
                ran = lv[0] is not None and ((b.High >= lv[0]) if d == 1 else (b.Low <= lv[0]))
                if ran or (inv is not None and ((b.Close < inv) if d == 1 else (b.Close > inv))):
                    s["status"], s["closed_at"] = "invalidated", t; break
                continue
            s["status"], s["filled_at"] = "open", t
            fill_bar = True
        else:
            fill_bar = False
        stop = s["sl"] if s["tp_hit"] == 0 else s["entry"]
        if (b.Low <= stop) if d == 1 else (b.High >= stop):
            k = s["tp_hit"]
            s["r"] = _result(s, k, stop, cost)
            s["status"], s["closed_at"] = ("lost" if k == 0 else "stopped"), t
            break
        if fill_bar and s.get("order_type") != "market":
            continue                                   # the high may have come before the fill: no targets this candle
        while s["tp_hit"] < 3 and ((b.High >= lv[s["tp_hit"]]) if d == 1 else (b.Low <= lv[s["tp_hit"]])):
            s["tp_hit"] += 1
        if s["tp_hit"] == 3:
            s["r"] = _result(s, 3, None, cost)
            s["status"], s["closed_at"] = "won", t
            break
        if (t - pd.Timestamp(s["filled_at"])).total_seconds() > max_hold_hrs * 3600:
            s["r"] = _result(s, s["tp_hit"], b.Close, cost)
            s["status"], s["closed_at"] = "timeout", t
            break
    return s
