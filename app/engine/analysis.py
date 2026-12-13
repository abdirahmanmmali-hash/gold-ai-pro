"""Full market read: indicators, multi-timeframe trend, Smart Money Concepts, regime, macro and news.
Input: frames {tf: DataFrame(Open, High, Low, Close[, Volume])} with UTC index; only data up to 'now'."""
import numpy as np
import pandas as pd
from app.engine.indicators import ema, rsi, atr, macd_hist, vwap, adx, bb_width
from app.engine import smc
from app.engine.sessions import session_view, location, displacement, labelled_swings

MTF = ["M1", "M5", "M15", "H1", "H4"]
MTF_WEIGHT = {"M1": 1, "M5": 1, "M15": 2, "H1": 3, "H4": 3}

# USD-side effect of a release beating forecast: +1 = stronger USD (bearish gold), -1 = weaker USD
NEWS_SIGN = [("unemployment rate", -1), ("jobless", -1), ("claims", -1), ("cpi", 1), ("pce", 1), ("ppi", 1),
             ("non-farm", 1), ("nonfarm", 1), ("nfp", 1), ("payroll", 1), ("retail sales", 1), ("gdp", 1),
             ("pmi", 1), ("ism", 1), ("federal funds", 1), ("interest rate", 1), ("rate decision", 1),
             ("jolts", 1), ("durable", 1), ("sentiment", 1), ("confidence", 1), ("adp", 1)]

def tf_view(df):
    c = df.Close
    e9, e20, e50, e200 = (float(ema(c, n).iloc[-1]) for n in (9, 20, 50, 200))
    px = float(c.iloc[-1])
    if px > e50 > e200 and e9 > e20: trend = "up"
    elif px < e50 < e200 and e9 < e20: trend = "down"
    elif px > e50 and e9 > e20: trend = "up"
    elif px < e50 and e9 < e20: trend = "down"
    else: trend = "flat"
    ev, st = smc.structure(df.tail(400))
    last = ev[-1] if ev else None
    return {"trend": trend, "structure": st, "ema9": e9, "ema20": e20, "ema50": e50, "ema200": e200,
            "rsi": float(rsi(c).iloc[-1]), "macd": float(macd_hist(c).iloc[-1]), "atr": float(atr(df).iloc[-1]),
            "last_event": f"{last['kind']} {last['dir']} at {last['level']:.2f}" if last else "none",
            "price": px}

def regime(h1, h1v):
    a = adx(h1).iloc[-1]; w = bb_width(h1.Close)
    wnow, wmed = float(w.iloc[-1]), float(w.tail(200).median())
    hi20, lo20 = float(h1.High.iloc[-21:-1].max()), float(h1.Low.iloc[-21:-1].min())
    px = h1v["price"]
    ev, _ = smc.structure(h1.tail(300))
    recent = [e for e in ev if e["i"] >= len(h1.tail(300)) - 8]
    if any(e["kind"] == "CHOCH" for e in recent):
        return "reversal", f"H1 change of character in the last 8 hours (ADX {a:.0f})"
    if (px > hi20 or px < lo20) and wnow > wmed * 1.1:
        return "breakout", f"price outside the 20-hour range with expanding volatility (ADX {a:.0f})"
    if a >= 25:
        return "trending", f"ADX {a:.0f}, strong directional move"
    if a < 20 and wnow < wmed:
        return "ranging", f"ADX {a:.0f}, compressed Bollinger width"
    return "mixed", f"ADX {a:.0f}, no clear regime"

def macro_view(macro):
    """macro: {'DXY': df, 'US10Y': df} hourly. Returns change over 24h and the implied gold bias."""
    out, votes = {}, 0
    for name, df in (macro or {}).items():
        if df is None or len(df) < 30 or name not in ("DXY", "US10Y"):
            continue
        c = df.Close
        ch = float(c.iloc[-1] - c.iloc[-min(len(c), 24)])
        tr = "up" if float(ema(c, 9).iloc[-1]) > float(ema(c, 21).iloc[-1]) else "down"
        out[name] = {"last": float(c.iloc[-1]), "change_24h": ch, "trend": tr}
        votes += -1 if tr == "up" else 1                                # rising USD / yields weigh on gold
    out["gold_bias"] = "bullish" if votes > 0 else "bearish" if votes < 0 else "neutral"
    return out

def smt_view(gold_h1, macro, look=24, recent=4):
    """SMT divergence (ICT): gold takes out a recent low (high) that silver does not, or that the dollar does not
    mirror with a new high (low). Suggests the move is a liquidity grab rather than real selling (buying)."""
    out = {"dir": None, "detail": "no SMT divergence"}
    if gold_h1 is None or len(gold_h1) < look:
        return out
    found = []
    for name, inverse in (("SILVER", False), ("DXY", True)):
        o = (macro or {}).get(name)
        if o is None or len(o) < look:
            continue
        idx = gold_h1.index.intersection(o.index)[-look:]
        if len(idx) < look:
            continue
        g, x = gold_h1.loc[idx], o.loc[idx]
        gl = g.Low.iloc[-recent:].min() < g.Low.iloc[:-recent].min()
        gh = g.High.iloc[-recent:].max() > g.High.iloc[:-recent].max()
        xl = x.Low.iloc[-recent:].min() < x.Low.iloc[:-recent].min()
        xh = x.High.iloc[-recent:].max() > x.High.iloc[:-recent].max()
        if not inverse:
            if gl and not xl: found.append(("up", f"gold made a lower low, silver did not"))
            if gh and not xh: found.append(("down", f"gold made a higher high, silver did not"))
        else:
            if gl and not xh: found.append(("up", f"gold made a lower low, the dollar made no new high"))
            if gh and not xl: found.append(("down", f"gold made a higher high, the dollar made no new low"))
    dirs = {d for d, _ in found}
    if len(dirs) == 1:
        out = {"dir": dirs.pop(), "detail": "; ".join(t for _, t in found)}
    return out


def news_view(events, now_ts, block_min=30):
    """events: rows with ts, title, currency, importance, actual, forecast."""
    usd = [e for e in (events or []) if (e.get("currency") or "").upper() == "USD"]
    near = [e for e in usd if e.get("importance", 0) >= 3 and abs(e["ts"] - now_ts) <= block_min * 60]
    upcoming = sorted([e for e in usd if e.get("importance", 0) >= 3 and 0 < e["ts"] - now_ts <= 12 * 3600],
                      key=lambda e: e["ts"])
    usd_score, surprises = 0, []
    for e in usd:
        if 0 <= now_ts - e["ts"] <= 4 * 3600 and e.get("actual") is not None and e.get("forecast") is not None \
                and e.get("importance", 0) >= 2:
            t = str(e.get("title", "")).lower()
            sign = next((s for k, s in NEWS_SIGN if k in t), 0)
            diff = e["actual"] - e["forecast"]
            if sign and diff:
                eff = sign * (1 if diff > 0 else -1)
                usd_score += eff
                surprises.append(f"{e['title']}: actual {e['actual']:g} vs forecast {e['forecast']:g} "
                                 f"({'USD positive' if eff > 0 else 'USD negative'})")
    bias = "bearish" if usd_score > 0 else "bullish" if usd_score < 0 else "neutral"
    return {"blocked": bool(near), "near": [e["title"] for e in near],
            "upcoming": [{"title": e["title"], "ts": e["ts"]} for e in upcoming[:3]],
            "gold_bias": bias, "surprises": surprises}

def analyze(frames, macro=None, events=None, now_ts=None, tick=None, max_spread=0.8, block_min=30):
    now_ts = now_ts or int(frames["M5"].index[-1].timestamp())
    views = {tf: tf_view(frames[tf]) for tf in MTF if tf in frames and len(frames[tf]) >= 210}
    up = sum(MTF_WEIGHT[t] for t, v in views.items() if v["trend"] == "up")
    dn = sum(MTF_WEIGHT[t] for t, v in views.items() if v["trend"] == "down")
    total = sum(MTF_WEIGHT[t] for t in views) or 1
    h1, m15, m5 = frames["H1"], frames["M15"], frames["M5"]
    reg, reg_why = regime(h1, views["H1"])
    a_h1 = atr(h1)
    pct = float((a_h1.tail(500) < a_h1.iloc[-1]).mean() * 100)
    vw = float(vwap(m5.tail(400)).iloc[-1])
    px = float((tick or {}).get("bid") or m5.Close.iloc[-1])
    spread = (tick or {}).get("spread")
    zones = []
    for tf, df in (("M15", m15.tail(400)), ("H1", h1.tail(400))):
        ev, _ = smc.structure(df)
        for ob in smc.order_blocks(df, ev[-12:]):
            zones.append({"tf": tf, "kind": "order block", **{k: ob[k] for k in ("dir", "top", "bottom")},
                          "age": len(df) - 1 - ob["i"]})
        for g in smc.fvgs(df, min_size=float(atr(df).iloc[-1]) * 0.15)[-12:]:
            zones.append({"tf": tf, "kind": "fair value gap", **{k: g[k] for k in ("dir", "top", "bottom")},
                          "age": len(df) - 1 - g["i"]})
    zones = [z for z in zones if z["age"] <= (60 if z["tf"] == "M15" else 120)]
    sw = {tf: smc.sweeps(df.tail(300), recent=3) for tf, df in (("M5", m5), ("M15", m15))}
    pools = smc.liquidity_pools(m15.tail(300))
    mv, nv = macro_view(macro), news_view(events, now_ts, block_min)
    vol_state = "dead" if pct < 10 else "extreme" if pct > 97 else "normal"
    poor = []
    if spread is not None and spread > max_spread: poor.append(f"spread {spread:.2f} above {max_spread:.2f}")
    if vol_state != "normal": poor.append(f"volatility {vol_state} ({pct:.0f}th percentile)")
    if nv["blocked"]: poor.append("high-impact USD news: " + ", ".join(nv["near"]))
    sess = session_view(m15, h1, now_ts)
    for name, lvl, side in (("PDH", sess.get("pdh"), "buy-side"), ("PDL", sess.get("pdl"), "sell-side"),
                            ("Asian high", sess.get("asian_high"), "buy-side"), ("Asian low", sess.get("asian_low"), "sell-side")):
        if lvl is not None:
            pools.append({"side": side, "level": float(lvl), "name": name})
    ev15, _ = smc.structure(m15.tail(120))
    m15t = m15.tail(120)
    events15 = [{"ts": int(m15t.index[e["i"]].timestamp()), "kind": e["kind"], "dir": e["dir"], "level": round(e["level"], 2),
                 "from_ts": int(m15t.index[e["swing_i"]].timestamp())} for e in ev15[-8:]]
    return {"now": now_ts, "price": px, "spread": spread, "views": views, "mtf_up": up / total, "mtf_down": dn / total,
            "regime": reg, "regime_why": reg_why, "atr_pct": pct, "vol_state": vol_state, "vwap": vw,
            "zones": zones, "sweeps": sw, "pools": pools, "macro": mv, "news": nv, "poor_conditions": poor,
            "sessions": sess, "location": location(h1, px), "displacement": displacement(m15, views["M15"]["atr"]),
            "swings_m15": labelled_swings(m15), "events_m15": events15, "smt": smt_view(h1, macro)}

def summary(a):
    v = a["views"]
    parts = [f"{tf} {v[tf]['trend']}" for tf in MTF if tf in v]
    h4 = v.get("H4", {}); h1 = v.get("H1", {})
    mac = a["macro"]
    m = ", ".join(f"{k} {'rising' if d['trend'] == 'up' else 'falling'}" for k, d in mac.items() if isinstance(d, dict))
    return (f"Regime: {a['regime']} ({a['regime_why']}). Timeframes: {', '.join(parts)}. "
            f"H4 structure {h4.get('structure') or 'unclear'}, last {h4.get('last_event', 'none')}; "
            f"H1 RSI {h1.get('rsi', 0):.0f}. Price {'above' if a['price'] > a['vwap'] else 'below'} VWAP {a['vwap']:.2f}. "
            + (f"Macro: {m} ({mac['gold_bias']} for gold). " if m else "")
            + (f"News bias: {a['news']['gold_bias']} ({'; '.join(a['news']['surprises'])}). " if a['news']['surprises'] else ""))
