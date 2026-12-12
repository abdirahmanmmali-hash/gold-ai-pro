"""Three daily setups from H1/H4/D1 candles (columns Open, High, Low, Close)."""
from app.engine.indicators import ema, rsi, atr, macd_hist
OZ_PER_LOT = 100

def order_type(name):
    n = name.lower()
    return "limit" if "limit" in n else "stop" if "stop order" in n else "market"

def daily_bias(d1):
    c = d1.Close
    e50, e200 = ema(c, 50).iloc[-1], ema(c, 200).iloc[-1]
    if c.iloc[-1] > e50 > e200: return "bull"
    if c.iloc[-1] < e50 < e200: return "bear"
    return "neutral"

def trend_analysis(h1, h4, d1):
    """Plain-language market read across daily, H4 and H1."""
    c = d1.Close; px = float(h1.Close.iloc[-1])
    e50, e200 = float(ema(c, 50).iloc[-1]), float(ema(c, 200).iloc[-1])
    bias = daily_bias(d1)
    daily = {"bull": "uptrend (price above the 50 and 200-day averages)",
             "bear": "downtrend (price below the 50 and 200-day averages)",
             "neutral": "no clear trend (averages mixed)"}[bias]
    e21 = float(ema(h4.Close, 21).iloc[-1]); mh = float(macd_hist(h4.Close).iloc[-1])
    h4t = ("above" if px > e21 else "below") + " its 21 EMA, momentum " + ("rising" if mh > 0 else "falling")
    r1 = float(rsi(h1.Close).iloc[-1])
    rs = "overbought" if r1 > 70 else "oversold" if r1 < 30 else "neutral"
    a = atr(d1); ad, avg = float(a.iloc[-1]), float(a.rolling(50).mean().iloc[-1])
    vol = "high" if ad > 1.2 * avg else "low" if ad < 0.8 * avg else "normal"
    hi20, lo20 = float(d1.High.iloc[-21:-1].max()), float(d1.Low.iloc[-21:-1].min())
    return (f"Daily: {daily}. H4: {h4t}. H1 RSI {r1:.0f} ({rs}). "
            f"Volatility {vol} (daily range about {ad:.0f}). 20-day range {lo20:.0f} to {hi20:.0f}.")

def generate(h1, h4, d1, account=10_000, risk_pct=1.0):
    def size(entry, sl):
        return float(round(account * risk_pct / 100 / (abs(entry - sl) * OZ_PER_LOT), 2))
    def build(name, side, entry, sl, tp, score, why):
        """TP1/TP2/TP3 at 1R/2R/3R from entry. The strategy's own target is noted in `why`."""
        risk = abs(entry - sl); d = 1 if side == "BUY" else -1
        tps = [round(float(entry + d * k * risk), 2) for k in (1, 2, 3)]
        return dict(name=name, side=side, entry=round(float(entry), 2), sl=round(float(sl), 2),
                    tp1=tps[0], tp2=tps[1], tp3=tps[2], tp=tps[2], rr=3.0,
                    lots=size(entry, sl), confidence=int(max(1, min(5, score))),
                    why=f"{why}; strategy target {float(tp):.2f}", trend=trend_text)
    bias, px, out = daily_bias(d1), float(h1.Close.iloc[-1]), []
    trend_text = trend_analysis(h1, h4, d1)

    # 1) trend pullback (H4 EMA21 limit order, with the daily trend)
    a4, e21, mh = atr(h4).iloc[-1], ema(h4.Close, 21).iloc[-1], macd_hist(h4.Close).iloc[-1]
    if bias in ("bull", "bear"):
        buy = bias == "bull"
        sl = e21 - 1.5 * a4 if buy else e21 + 1.5 * a4
        tp = e21 + 3 * a4 if buy else e21 - 3 * a4
        score = 2 + (mh > 0 if buy else mh < 0) + (40 <= rsi(h4.Close).iloc[-1] <= 60) + (abs(px - e21) < a4)
        out.append(build("Trend pullback (limit order)", "BUY" if buy else "SELL", e21, sl, tp, int(score),
                         f"Daily {bias} trend; limit at H4 EMA21"))
    else:
        buy = px > e21
        out.append(build("Trend pullback (low conviction)", "BUY" if buy else "SELL", px,
                         px - 1.5 * a4 if buy else px + 1.5 * a4,
                         px + 2 * a4 if buy else px - 2 * a4, 1, "Daily trend unclear; half size"))

    # 2) mean reversion (H1 RSI extremes, target EMA50)
    a1, r1, m50 = atr(h1).iloc[-1], rsi(h1.Close).iloc[-1], ema(h1.Close, 50).iloc[-1]
    if r1 < 35 or r1 > 65:
        buy = r1 < 35
        sl = px - 1.2 * a1 if buy else px + 1.2 * a1
        score = 2 + (r1 < 30 or r1 > 70) + (buy == (bias != "bear")) + (abs(px - m50) > 1.5 * a1)
        out.append(build("Mean reversion", "BUY" if buy else "SELL", px, sl, m50, int(score),
                         f"H1 RSI {r1:.0f}, stretched from EMA50"))

    # 3) 20-day breakout (stop order beyond the level)
    ad = atr(d1).iloc[-1]
    hi, lo = d1.High.iloc[-21:-1].max(), d1.Low.iloc[-21:-1].min()
    if hi - px <= px - lo:
        side, entry, sl, tp, lvl = "BUY", hi + 0.1 * ad, hi - ad, hi + 2.5 * ad, hi
    else:
        side, entry, sl, tp, lvl = "SELL", lo - 0.1 * ad, lo + ad, lo - 2.5 * ad, lo
    score = 2 + (min(hi - px, px - lo) < ad) + ((side == "BUY") == (bias == "bull") and bias != "neutral") \
            + (ad > atr(d1).rolling(50).mean().iloc[-1])
    out.append(build("20-day breakout (stop order)", side, entry, sl, tp, int(score),
                     f"Break of {lvl:.2f}, daily ATR {ad:.1f}"))
    return bias, px, out

def is_duplicate(s, existing, tol):
    """Same direction and nearly the same entry as a signal already sent/active."""
    return any(e["side"] == s["side"] and abs(e["entry"] - s["entry"]) <= tol for e in existing)

def aligned(s, bias):
    return (bias == "bull" and s["side"] == "BUY") or (bias == "bear" and s["side"] == "SELL")
