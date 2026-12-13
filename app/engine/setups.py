"""Signal candidates from an analysis, each scored by independent confirmations.
The quality score (0-100) measures how many confirmations agree. It is NOT a win probability:
measured win rates come from the tracker and the engine backtest and are shown separately."""
from app.engine.indicators import atr, rsi
from app.engine import smc

OZ_PER_LOT = 100
EXPIRY_H = {"M5": 2, "M15": 6, "H1": 12}
WEIGHTS = {"htf_trend": 15, "h1_trend": 10, "mtf_alignment": 10, "structure": 10, "smc_zone": 10,
           "liquidity": 8, "momentum": 7, "vwap": 5, "ema_stack": 5, "volatility": 5, "macro": 8,
           "news": 7, "room": 5, "location": 8, "displacement": 6, "session": 4, "smt": 5, "positioning": 4}
TOTAL = sum(WEIGHTS.values())

def grade(q):
    return "A" if q >= 80 else "B" if q >= 65 else "C" if q >= 50 else "D"

def _positioning(c, d):
    """Big funds (CFTC managed money): avoid joining a crowded side."""
    if not c:
        return (False, "fund positioning not available")
    p = c.get("pctile", 50)
    crowded = p >= 90 if d == 1 else p <= 10
    return (not crowded, f"funds net {c.get('net', 0):+,} contracts ({p:.0f}th pct of 3y)"
                         + (" - crowded on this side" if crowded else ""))


def _confirm(a, side, setup, entry, sl, tp2, frames):
    d = 1 if side == "BUY" else -1
    want = "up" if d == 1 else "down"
    v = a["views"]
    h4, h1, m15 = v.get("H4", {}), v.get("H1", {}), v.get("M15", {})
    align = a["mtf_up"] if d == 1 else a["mtf_down"]
    near_zone = any(z["dir"] == want and z["bottom"] - 0.2 * h1.get("atr", 0) <= entry <= z["top"] + 0.2 * h1.get("atr", 0)
                    for z in a["zones"])
    swept = any(s["dir"] == want for tf in ("M5", "M15") for s in a["sweeps"].get(tf, []))
    r = h1.get("rsi", 50)
    mom = (h1.get("macd", 0) * d > 0) and ((40 <= r <= 72) if d == 1 else (28 <= r <= 60))
    if setup in ("Liquidity sweep reversal", "Range reversion"):
        mom = (r < 45) if d == 1 else (r > 55)
    vw_ok = (a["price"] >= a["vwap"]) if d == 1 else (a["price"] <= a["vwap"])
    if setup in ("Liquidity sweep reversal", "Range reversion"):
        vw_ok = abs(a["price"] - a["vwap"]) < 1.5 * m15.get("atr", 1)
    stack = (m15.get("ema9", 0) > m15.get("ema20", 0) > m15.get("ema50", 0)) if d == 1 else \
            (m15.get("ema9", 0) < m15.get("ema20", 0) < m15.get("ema50", 0))
    struct_ok = (h1.get("structure") == want) or (m15.get("structure") == want)
    blocking = [z for z in a["zones"] if z["dir"] != want and
                (entry < (z["bottom"] + z["top"]) / 2 < tp2 if d == 1 else tp2 < (z["bottom"] + z["top"]) / 2 < entry)]
    blocking += [p for p in a["pools"] if (entry < p["level"] < tp2 if d == 1 else tp2 < p["level"] < entry)]
    mac = a["macro"].get("gold_bias", "neutral"); nb = a["news"]["gold_bias"]
    loc = a.get("location", {}); disp = a.get("displacement", {}); sess = a.get("sessions", {})
    loc_ok = loc.get("zone") == ("discount" if d == 1 else "premium")
    if setup in ("Breakout retest", "London breakout"):
        loc_ok = True                          # breakouts happen at the edge of the range by design
    gold_want = "bullish" if d == 1 else "bearish"
    checks = {
        "htf_trend": (h4.get("trend") == want, f"H4 trend {h4.get('trend', '?')}"),
        "h1_trend": (h1.get("trend") == want, f"H1 trend {h1.get('trend', '?')}"),
        "mtf_alignment": (align >= 0.6, f"{align * 100:.0f}% of weighted timeframes agree"),
        "structure": (struct_ok, f"H1 structure {h1.get('structure') or '?'}, M15 {m15.get('structure') or '?'}"),
        "smc_zone": (near_zone, "entry inside an order block / fair value gap" if near_zone else "no SMC zone at entry"),
        "liquidity": (swept, "liquidity swept in trade direction" if swept else "no recent sweep"),
        "momentum": (mom, f"H1 RSI {r:.0f}, MACD {'rising' if h1.get('macd', 0) > 0 else 'falling'}"
                          + ("" if mom else (" (oversold: late to sell)" if d == -1 and r < 28 else
                                             " (overbought: late to buy)" if d == 1 and r > 72 else
                                             " (momentum against the trade)"))),
        "vwap": (vw_ok, f"price {'above' if a['price'] > a['vwap'] else 'below'} VWAP {a['vwap']:.2f}"),
        "ema_stack": (stack, "M15 EMA 9/20/50 stacked" if stack else "M15 EMAs not stacked"),
        "volatility": (a["vol_state"] == "normal", f"H1 ATR at {a['atr_pct']:.0f}th percentile"),
        "macro": (mac == gold_want, f"USD/yields {mac} for gold" if mac != "neutral" else "macro data neutral or missing"),
        "news": (not a["news"]["blocked"] and nb != ("bearish" if d == 1 else "bullish"),
                 "no news against the trade" if nb == "neutral" else f"recent data {nb} for gold"),
        "room": (not blocking, "clear path to TP2" if not blocking else f"{len(blocking)} opposing level(s) before TP2"),
        "location": (loc_ok, f"price in {loc.get('zone', '?')} ({loc.get('position', 0) * 100:.0f}% of the H1 range)"),
        "displacement": (disp.get("dir") == want, f"M15 displacement {disp.get('dir') or 'none'}"
                                                   + (f" ({disp.get('size', 0):.1f})" if disp.get("dir") else "")),
        "session": (bool(sess.get("active")) and sess.get("active") != ["Asia"],
                    "active session: " + (", ".join(sess.get("active") or []) or "none")),
        "smt": ((a.get("smt") or {}).get("dir") == want, (a.get("smt") or {}).get("detail", "no SMT divergence")),
        "positioning": _positioning(a.get("cot"), d),
    }
    score = sum(WEIGHTS[k] for k, (ok, _) in checks.items() if ok)
    return round(score * 100 / TOTAL), [{"name": k, "ok": bool(ok), "weight": WEIGHTS[k], "detail": det}
                                        for k, (ok, det) in checks.items()]

def _make(a, frames, setup, side, tf, zone_lo, zone_hi, sl, order, why, account, risk_pct):
    d = 1 if side == "BUY" else -1
    entry = round((zone_lo + zone_hi) / 2, 2) if order == "limit" else round(a["price"], 2)
    risk = abs(entry - sl)
    min_risk = max(1.0 * a["views"]["M15"]["atr"], 0.5 * a["views"]["H1"]["atr"])
    if risk < min_risk:                                          # keep stops outside normal noise
        sl = entry - d * min_risk; risk = min_risk
    if (sl >= entry) if d == 1 else (sl <= entry):
        return None
    tps = [round(entry + d * k * risk, 2) for k in (1, 2, 3)]
    if order == "limit" and ((a["price"] >= tps[0]) if d == 1 else (a["price"] <= tps[0])):
        return None                                              # price already beyond TP1: nothing left to catch
    q, conf = _confirm(a, side, setup, entry, sl, tps[1], frames)
    from app import config as _c
    step, oz = _c.LOT_STEP or 0.01, _c.CONTRACT_OZ or OZ_PER_LOT
    lots = round(int(account * risk_pct / 100 / (risk * oz) / step + 1e-9) * step, 2)     # rounded DOWN to the lot step
    exp_h = EXPIRY_H.get(tf, 6)
    inval = (f"Before entry: cancel if price reaches TP1 {tps[0]:.2f} first, if a candle closes "
             f"{'below' if d == 1 else 'above'} {sl:.2f}, or if not filled within {exp_h} h. "
             f"After entry: the idea is wrong if the stop {sl:.2f} is hit.")
    return {"setup": setup, "name": setup, "side": side, "timeframe": tf, "order_type": order,
            "entry_low": round(min(zone_lo, zone_hi), 2), "entry_high": round(max(zone_lo, zone_hi), 2),
            "entry": entry, "sl": round(sl, 2), "tp1": tps[0], "tp2": tps[1], "tp3": tps[2], "tp": tps[2],
            "rr": 3.0, "lots": max(lots, _c.MIN_LOT), "quality": q, "grade": grade(q), "confidence": max(1, min(5, round(q / 20))),
            "confirmations": conf, "why": why, "invalidation": inval, "invalid_level": round(sl, 2),
            "expires_h": exp_h, "regime": a["regime"]}

def candidates(a, frames, account=10_000, risk_pct=1.0):
    out = []
    v = a["views"]; h1v, m15v = v["H1"], v["M15"]
    px = a["price"]; atr15 = m15v["atr"]; atr1 = h1v["atr"]
    bias = "up" if a["mtf_up"] >= 0.6 else "down" if a["mtf_down"] >= 0.6 else None

    # 1. SMC pullback: trend continuation from an untested order block / FVG
    if bias and a["regime"] in ("trending", "breakout", "mixed"):
        side = "BUY" if bias == "up" else "SELL"
        cands = [z for z in a["zones"] if z["dir"] == bias and
                 (0 < px - z["top"] <= 1.5 * atr1 if bias == "up" else 0 < z["bottom"] - px <= 1.5 * atr1)]
        if cands:
            z = min(cands, key=lambda z: abs(px - (z["top"] + z["bottom"]) / 2))
            sl = z["bottom"] - 0.3 * atr15 if bias == "up" else z["top"] + 0.3 * atr15
            out.append(_make(a, frames, "SMC pullback", side, z["tf"], z["bottom"], z["top"], sl, "limit",
                             f"{a['views']['H4']['trend'].upper()} H4 trend; limit at the {z['tf']} {z['kind']} "
                             f"{z['bottom']:.2f}-{z['top']:.2f}", account, risk_pct))

    # 2. Liquidity sweep reversal: M15/M5 sweep then M5 change of character in the same direction
    m5 = frames["M5"].tail(300)
    ev5, _ = smc.structure(m5)
    recent_choch = [e for e in ev5 if e["i"] >= len(m5) - 6 and e["kind"] in ("CHOCH", "BOS")]
    for tf in ("M15", "M5"):
        for s in a["sweeps"].get(tf, []):
            if any(e["dir"] == s["dir"] for e in recent_choch):
                side = "BUY" if s["dir"] == "up" else "SELL"
                wick = frames[tf].Low.iloc[-3:].min() if side == "BUY" else frames[tf].High.iloc[-3:].max()
                sl = wick - 0.25 * atr15 if side == "BUY" else wick + 0.25 * atr15
                lo, hi = (px - 0.2 * atr15, px) if side == "BUY" else (px, px + 0.2 * atr15)
                out.append(_make(a, frames, "Liquidity sweep reversal", side, tf, lo, hi, sl, "market",
                                 f"{tf} swept {'sell' if side == 'BUY' else 'buy'}-side liquidity at {s['level']:.2f}, "
                                 f"then M5 structure turned {s['dir']}", account, risk_pct))
                break

    # 3. Breakout and retest of the H1 range
    h1 = frames["H1"]
    hi20, lo20 = float(h1.High.iloc[-21:-1].max()), float(h1.Low.iloc[-21:-1].min())
    if a["regime"] == "breakout":
        if px > hi20:
            out.append(_make(a, frames, "Breakout retest", "BUY", "H1", hi20 - 0.15 * atr1, hi20 + 0.15 * atr1,
                             hi20 - 0.8 * atr1, "limit", f"H1 broke the 20-hour high {hi20:.2f}; buy the retest", account, risk_pct))
        elif px < lo20:
            out.append(_make(a, frames, "Breakout retest", "SELL", "H1", lo20 - 0.15 * atr1, lo20 + 0.15 * atr1,
                             lo20 + 0.8 * atr1, "limit", f"H1 broke the 20-hour low {lo20:.2f}; sell the retest", account, risk_pct))

    # 4. Range reversion: only in a ranging market, at the edge, with RSI stretched
    if a["regime"] == "ranging":
        r15 = float(rsi(frames["M15"].Close).iloc[-1])
        if px - lo20 < 0.3 * atr1 and r15 < 35:
            out.append(_make(a, frames, "Range reversion", "BUY", "M15", lo20, lo20 + 0.2 * atr1, lo20 - 0.5 * atr1,
                             "limit", f"Ranging H1 market; buying the range low {lo20:.2f}, M15 RSI {r15:.0f}", account, risk_pct))
        if hi20 - px < 0.3 * atr1 and r15 > 65:
            out.append(_make(a, frames, "Range reversion", "SELL", "M15", hi20 - 0.2 * atr1, hi20, hi20 + 0.5 * atr1,
                             "limit", f"Ranging H1 market; selling the range high {hi20:.2f}, M15 RSI {r15:.0f}", account, risk_pct))
    # 5. London breakout: M15 close outside the completed Asian range, 07:00-10:00 UTC
    sess = a.get("sessions", {})
    ah, al = sess.get("asian_high"), sess.get("asian_low")
    hour = int(sess.get("utc_time", "00:00")[:2])
    if ah and al and sess.get("asian_complete") and 7 <= hour < 10 and (ah - al) <= 2.5 * atr1:
        c15 = float(frames["M15"].Close.iloc[-1])
        if c15 > ah:
            sl = max(al, ah - 1.2 * atr1)
            out.append(_make(a, frames, "London breakout", "BUY", "M15", ah, max(ah, c15), sl, "limit",
                             f"M15 closed above the Asian high {ah:.2f} (range {al:.2f}-{ah:.2f}) during London", account, risk_pct))
        elif c15 < al:
            sl = min(ah, al + 1.2 * atr1)
            out.append(_make(a, frames, "London breakout", "SELL", "M15", min(al, c15), al, sl, "limit",
                             f"M15 closed below the Asian low {al:.2f} (range {al:.2f}-{ah:.2f}) during London", account, risk_pct))
    # 6. Strategies approved by the Strategy Lab (tested on real gold data, passed the unseen-data check)
    try:
        from app.lab.live import lab_candidates
        out += lab_candidates(a, frames, _make, account, risk_pct)
    except Exception as e:
        print(f"[lab] live check skipped: {e}")
    return [c for c in out if c]

BLUEPRINTS = {
    "SMC pullback": ["H4/H1 trend and structure agree", "Price pulls back into an untested M15/H1 order block or fair value gap",
                     "Prefer discount for buys, premium for sells", "Stop beyond the zone; TP1/TP2/TP3 at 1R/2R/3R"],
    "Liquidity sweep reversal": ["M15/M5 wick takes a prior swing (or PDH/PDL, Asian range)", "Candle closes back inside",
                                 "M5 structure shifts the same way (CHoCH/BOS)", "Stop beyond the sweep wick"],
    "Breakout retest": ["H1 breaks the 20-hour range with expanding volatility", "Limit order at the broken level",
                        "Stop 0.8 ATR back inside the range", "Skip high-impact news windows"],
    "Range reversion": ["Only when the H1 market is ranging (low ADX)", "Price at the range edge with M15 RSI stretched",
                        "Stop 0.5 ATR outside the range", "Targets toward the other side"],
    "London breakout": ["Asian range = 00:00-07:00 UTC, not wider than 2.5 H1 ATR", "M15 close outside the range between 07:00 and 10:00 UTC",
                        "Stop on the other side of the range (capped at 1.2 H1 ATR)", "No entries 30 min around high-impact news"],
}
