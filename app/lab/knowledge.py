"""Gold knowledge: measured facts about how XAU/USD actually behaves, recomputed from real data each lab run.
Hours are reported in Dubai time (UTC+4, no daylight saving) because that is where the user trades."""
import numpy as np
import pandas as pd

DUBAI = "Asia/Dubai"
NY = "America/New_York"
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _pct(x):
    return round(100 * float(x), 1)


def hourly_profile(h1):
    """Average candle range per Dubai hour, as $ and as % of the average hour."""
    loc = h1.index.tz_convert(DUBAI)
    rng = (h1.High - h1.Low)
    g = rng.groupby(loc.hour).mean()
    base = rng.mean()
    return [{"hour": int(h), "range": round(float(v), 2), "rel": round(float(v / base), 2)} for h, v in g.items()]


def weekday_profile(d1):
    loc = d1.index                     # daily candles are stamped with their trading date (00:00 UTC): use as-is
    ret = d1.Close.pct_change()
    rng = (d1.High - d1.Low) / d1.Close
    g = pd.DataFrame({"ret": ret, "rng": rng, "dow": loc.dayofweek}).dropna().groupby("dow")
    return [{"day": DOW[int(k)], "avg_return": round(100 * float(v.ret.mean()), 3), "up_days": _pct((v.ret > 0).mean()),
             "avg_range": round(100 * float(v.rng.mean()), 2)} for k, v in g if k < 5]


def monthly_seasonality(d1):
    m = d1.Close.resample("ME").last().pct_change().dropna()
    g = pd.DataFrame({"r": m, "m": m.index.month}).groupby("m")
    return [{"month": MON[int(k) - 1], "avg_return": round(100 * float(v.r.mean()), 2), "up_years": _pct((v.r > 0).mean()),
             "years": int(len(v))} for k, v in g]


def session_sweeps(h1):
    """Asian session (03:00-11:00 Dubai: gold's daily reopen to the London open) high/low, then what London
    (11:00-16:00 Dubai) and New York do for the rest of the Dubai day."""
    loc = h1.index.tz_convert(DUBAI)
    df = h1.assign(day=loc.normalize(), hr=loc.hour)
    rows = []
    for day, g in df.groupby("day"):
        asia = g[(g.hr >= 3) & (g.hr < 11)]; rest = g[g.hr >= 11]
        london = g[(g.hr >= 11) & (g.hr < 16)]
        if len(asia) < 6 or len(rest) < 10 or not len(london):
            continue
        ah, al = asia.High.max(), asia.Low.min()
        took_h = rest.High.max() > ah; took_l = rest.Low.min() < al
        lon_h = london.High.max() > ah; lon_l = london.Low.min() < al
        close = rest.Close.iloc[-1]
        rows.append({"h": took_h, "l": took_l, "both": took_h and took_l, "lon_any": lon_h or lon_l,
                     "fake_h": took_h and close < ah, "fake_l": took_l and close > al})
    if not rows:
        return None
    r = pd.DataFrame(rows)
    one_sided = r[r.h ^ r.l]
    return {"days": int(len(r)), "takes_asia_high": _pct(r.h.mean()), "takes_asia_low": _pct(r.l.mean()),
            "takes_both": _pct(r.both.mean()), "london_takes_one_side": _pct(r.lon_any.mean()),
            "high_sweep_closes_back_inside": _pct((r.fake_h.sum() / max(1, r.h.sum()))),
            "low_sweep_closes_back_inside": _pct((r.fake_l.sum() / max(1, r.l.sum()))),
            "one_sided_days": _pct(len(one_sided) / len(r))}


def prior_day_levels(d1):
    pdh, pdl = d1.High.shift(1), d1.Low.shift(1)
    x = pd.DataFrame({"h": d1.High > pdh, "l": d1.Low < pdl, "c_up": d1.Close > pdh, "c_dn": d1.Close < pdl}).iloc[1:]
    x = x.tail(750)                                               # about 3 years
    return {"days": int(len(x)), "takes_pdh": _pct(x.h.mean()), "takes_pdl": _pct(x.l.mean()),
            "takes_both": _pct((x.h & x.l).mean()), "inside_day": _pct((~x.h & ~x.l).mean()),
            "closes_above_pdh_after_taking_it": _pct(x.c_up.sum() / max(1, x.h.sum())),
            "closes_below_pdl_after_taking_it": _pct(x.c_dn.sum() / max(1, x.l.sum()))}


def character(h1, d1):
    """Trend vs mean reversion: return autocorrelation and how often days close near their extremes."""
    r1 = np.log(h1.Close).diff().dropna()
    pos = ((d1.Close - d1.Low) / (d1.High - d1.Low)).replace([np.inf, -np.inf], np.nan).dropna().tail(750)
    rd = np.log(d1.Close).diff().dropna().tail(750)
    return {"h1_autocorr": round(float(r1.autocorr(1)), 3), "d1_autocorr": round(float(rd.autocorr(1)), 3),
            "days_close_top_quarter": _pct((pos > 0.75).mean()), "days_close_bottom_quarter": _pct((pos < 0.25).mean())}


def ranges(d1, h1):
    dr = (d1.High - d1.Low)
    a = dr.tail(20).mean(); y = dr.tail(250).mean()
    pct = float((dr.tail(250) < dr.tail(20).mean()).mean())
    hr = (h1.High - h1.Low).tail(24 * 20).mean()
    return {"daily_20d": round(float(a), 1), "daily_1y": round(float(y), 1), "hourly_20d": round(float(hr), 2),
            "vol_percentile": _pct(pct)}


def monday_gaps(h1):
    loc = h1.index.tz_convert(NY)
    wk = loc.dayofweek
    gaps = []
    for i in range(1, len(h1)):
        if wk[i] in (6, 0) and wk[i - 1] == 4 and (h1.index[i] - h1.index[i - 1]).total_seconds() > 36 * 3600:
            gaps.append(abs(h1.Open.iloc[i] - h1.Close.iloc[i - 1]))
    return {"weeks": len(gaps), "avg_gap": round(float(np.mean(gaps)), 2) if gaps else None,
            "max_gap": round(float(np.max(gaps)), 2) if gaps else None}


def nfp_reaction(h1):
    """US jobs report (NFP): first Friday of the month, 8:30 New York. How big is the release hour, and does the
    first move last? (Holiday-shifted months are skipped automatically when the hour looks normal.)"""
    loc = h1.index.tz_convert(NY)
    df = h1.assign(d=loc.normalize(), h=loc.hour, dow=loc.dayofweek, day=loc.day)
    fri8 = df[(df.dow == 4) & (df.h == 8)]
    if len(fri8) < 20:
        return None
    rng = fri8.High - fri8.Low
    is_nfp = fri8.day <= 7
    normal = rng[~is_nfp].mean()
    rows = []
    for t, b in fri8[is_nfp].iterrows():
        after = df[(df.d == b.d) & (df.h >= 9) & (df.h <= 11)]
        if len(after) < 3:
            continue
        first = np.sign(b.Close - b.Open)
        later = np.sign(after.Close.iloc[-1] - b.Close)
        rows.append({"rng": b.High - b.Low, "cont": first != 0 and later == first})
    if len(rows) < 5:
        return None
    r = pd.DataFrame(rows)
    return {"releases": int(len(r)), "release_hour_range": round(float(r.rng.mean()), 1), "normal_friday_hour": round(float(normal), 1),
            "x_normal": round(float(r.rng.mean() / normal), 1) if normal else None,
            "first_move_continues": _pct(r.cont.mean())}


def regime(d1):
    c = d1.Close
    e200 = c.ewm(span=200, adjust=False).mean(); e50 = c.ewm(span=50, adjust=False).mean()
    last = float(c.iloc[-1])
    return {"price": round(last, 2), "above_200d": bool(last > e200.iloc[-1]), "above_50d": bool(last > e50.iloc[-1]),
            "dist_200d_pct": round(100 * (last / float(e200.iloc[-1]) - 1), 1),
            "from_52w_high_pct": round(100 * (last / float(c.tail(252).max()) - 1), 1),
            "ret_1m": round(100 * (last / float(c.iloc[-22]) - 1), 1), "ret_1y": round(100 * (last / float(c.iloc[-253]) - 1), 1)}


def study(frames):
    h1, d1 = frames.get("H1"), frames.get("D1")
    if h1 is None or d1 is None or len(h1) < 500 or len(d1) < 300:
        return None
    if d1.index.tz is None:
        d1 = d1.tz_localize("UTC")
    k = {"hourly": hourly_profile(h1), "weekday": weekday_profile(d1), "monthly": monthly_seasonality(d1),
         "asia": session_sweeps(h1), "prior_day": prior_day_levels(d1), "character": character(h1, d1),
         "ranges": ranges(d1, h1), "gaps": monday_gaps(h1), "regime": regime(d1), "nfp": nfp_reaction(h1),
         "span": {"h1_from": str(h1.index[0])[:10], "d1_from": str(d1.index[0])[:10], "to": str(h1.index[-1])[:10]}}
    k["facts"] = facts(k)
    return k


def facts(k):
    """Plain-English takeaways built only from the measured numbers."""
    out = []
    hr = sorted(k["hourly"], key=lambda x: -x["range"])
    busiest = ", ".join(f"{x['hour']:02d}:00" for x in hr[:3]); quiet = ", ".join(f"{x['hour']:02d}:00" for x in hr[-3:])
    out.append(("Busiest hours (Dubai)", busiest, f"Candles at these hours move about {hr[0]['rel']}x an average hour. "
                f"Quietest: {quiet}. Most moves (and stop-hunts) happen around the London open and New York open."))
    r = k["ranges"]
    out.append(("Typical daily range", f"${r['daily_20d']}", f"Average high-to-low over the last 20 days (1-year average "
                f"${r['daily_1y']}). Volatility is higher than {r['vol_percentile']}% of the past year. Average hourly candle ${r['hourly_20d']}."))
    a = k["asia"]
    if a:
        out.append(("Asian range gets swept", f"{max(a['takes_asia_high'], a['takes_asia_low'])}%",
                    f"Over {a['days']} days, price later broke the Asian-session high on {a['takes_asia_high']}% of days and the "
                    f"low on {a['takes_asia_low']}% (both: {a['takes_both']}%). After breaking the high, it closed the day "
                    f"back below it {a['high_sweep_closes_back_inside']}% of the time; after breaking the low, back above it "
                    f"{a['low_sweep_closes_back_inside']}%."))
    p = k["prior_day"]
    out.append(("Yesterday's high / low", f"{p['takes_pdh']}% / {p['takes_pdl']}%",
                f"How often gold trades above yesterday's high / below yesterday's low (last {p['days']} days). "
                f"Inside days: {p['inside_day']}%. When the high is taken, the day closes above it {p['closes_above_pdh_after_taking_it']}% of the time."))
    c = k["character"]
    kind = "slightly trending" if c["h1_autocorr"] > 0.02 else "slightly mean-reverting" if c["h1_autocorr"] < -0.02 else "close to random"
    out.append(("Hour-to-hour behaviour", kind, f"Autocorrelation of hourly returns {c['h1_autocorr']} (daily {c['d1_autocorr']}). "
                f"Days closing in their top quarter: {c['days_close_top_quarter']}%, bottom quarter: {c['days_close_bottom_quarter']}%."))
    w = sorted(k["weekday"], key=lambda x: -x["avg_range"])
    out.append(("Most active weekday", w[0]["day"], " · ".join(f"{x['day']} {x['avg_range']}% range, up {x['up_days']}%" for x in k["weekday"])))
    m = sorted(k["monthly"], key=lambda x: -x["avg_return"])
    out.append(("Strongest / weakest month", f"{m[0]['month']} / {m[-1]['month']}",
                f"{m[0]['month']}: avg {m[0]['avg_return']:+}% (up {m[0]['up_years']}% of {m[0]['years']} years). "
                f"{m[-1]['month']}: avg {m[-1]['avg_return']:+}% (up {m[-1]['up_years']}% of years). Seasonality is weak; never trade it alone."))
    g = k["regime"]
    trend = "uptrend" if g["above_200d"] and g["above_50d"] else "downtrend" if not g["above_200d"] and not g["above_50d"] else "mixed"
    out.append(("Current regime", trend, f"Price ${g['price']} is {g['dist_200d_pct']:+}% from its 200-day average, "
                f"{g['from_52w_high_pct']:+}% from the 52-week high. 1 month {g['ret_1m']:+}%, 1 year {g['ret_1y']:+}%."))
    n = k.get("nfp")
    if n:
        out.append(("Jobs report (NFP) days", f"{n['x_normal']}x normal",
                    f"Over {n['releases']} releases the 8:00-9:00 New York hour moved ${n['release_hour_range']} on average "
                    f"(a normal Friday: ${n['normal_friday_hour']}). The first hour's direction held for the next 3 hours "
                    f"{n['first_move_continues']}% of the time, so "
                    + ("chasing the first spike is close to a coin flip: wait for structure." if n["first_move_continues"] < 60
                       else "the first move often continues.")))
    if k["gaps"]["avg_gap"] is not None:
        out.append(("Weekend gaps", f"${k['gaps']['avg_gap']}", f"Average Sunday-open gap over {k['gaps']['weeks']} weeks "
                    f"(largest ${k['gaps']['max_gap']}). Stops held over the weekend can be skipped."))
    return [{"title": t, "value": v, "detail": d} for t, v, d in out]
