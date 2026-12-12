"""Strategy library. Each strategy takes features `f` and returns signals [(bar, direction, stop)]:
the signal is known at the CLOSE of `bar`, the trade enters at the next bar's open, `stop` is the stop-loss price.

Families
  ICT / smart money (the concepts taught in TJR's bootcamp and ICT material, from public descriptions):
    sessions, liquidity sweeps, BOS/CHoCH, fair value gaps, order blocks, OTE, Silver Bullet, Judas swing.
  Classic: moving averages, RSI, MACD, Bollinger, Donchian/Turtle, Supertrend, Ichimoku, Keltner, VWAP, patterns.
"""
import numpy as np

from app.lab.features import zone_retest

INTRADAY = ("M5", "M15")
ALL_TF = ("M5", "M15", "H1", "H4", "D1")
SWING_TF = ("M15", "H1", "H4", "D1")


def _atr_stop(f, i, d, mult=1.5):
    return f.c[i] - d * mult * f.atr()[i]


def _cross_up(a, b, i):
    return a[i] > b[i] and a[i - 1] <= b[i - 1]


def _cross_dn(a, b, i):
    return a[i] < b[i] and a[i - 1] >= b[i - 1]


def _once_per_day(f, sigs):
    """Keep only the first signal of each NY day (session strategies take one trade a day)."""
    seen, out = set(), []
    for s in sigs:
        d = f.ny_day[s[0]]
        if d not in seen:
            seen.add(d); out.append(s)
    return out


# ============================== ICT / SMART MONEY ==============================================

def asia_sweep_reversal(f):
    """London killzone (02-05 NY) sweeps the Asian range (20-00 NY) and closes back inside: fade the sweep."""
    ah, al = f.range_levels(-4, 0)
    kz = f.in_window(2, 5); a = f.atr(); out = []
    for i in range(1, f.n):
        if not kz[i] or np.isnan(ah[i]):
            continue
        if f.l[i] < al[i] and f.c[i] > al[i]:
            out.append((i, 1, f.l[i] - 0.1 * a[i]))
        elif f.h[i] > ah[i] and f.c[i] < ah[i]:
            out.append((i, -1, f.h[i] + 0.1 * a[i]))
    return _once_per_day(f, out)


def london_breakout(f):
    """First close outside the Asian range during London (02-05 NY); stop at the middle of the range."""
    ah, al = f.range_levels(-4, 0)
    kz = f.in_window(2, 5); out = []
    for i in range(1, f.n):
        if not kz[i] or np.isnan(ah[i]):
            continue
        mid = (ah[i] + al[i]) / 2
        if f.c[i] > ah[i] and f.c[i - 1] <= ah[i]:
            out.append((i, 1, mid))
        elif f.c[i] < al[i] and f.c[i - 1] >= al[i]:
            out.append((i, -1, mid))
    return _once_per_day(f, out)


def ny_sweep_london(f):
    """New York killzone (07-10 NY) sweeps the London high/low (02-05 NY) and closes back inside: reversal."""
    lh, ll = f.range_levels(2, 5)
    kz = f.in_window(7, 10); a = f.atr(); out = []
    for i in range(1, f.n):
        if not kz[i] or np.isnan(lh[i]):
            continue
        if f.l[i] < ll[i] and f.c[i] > ll[i]:
            out.append((i, 1, f.l[i] - 0.1 * a[i]))
        elif f.h[i] > lh[i] and f.c[i] < lh[i]:
            out.append((i, -1, f.h[i] + 0.1 * a[i]))
    return _once_per_day(f, out)


def pdh_pdl_sweep(f):
    """Wick through the previous day's high/low and close back inside: liquidity-grab reversal."""
    ph, pl, _ = f.prev_day(); a = f.atr(); out = []
    for i in range(1, f.n):
        if np.isnan(ph[i]):
            continue
        if f.l[i] < pl[i] and f.c[i] > pl[i]:
            out.append((i, 1, f.l[i] - 0.1 * a[i]))
        elif f.h[i] > ph[i] and f.c[i] < ph[i]:
            out.append((i, -1, f.h[i] + 0.1 * a[i]))
    return _once_per_day(f, out)


def turtle_soup(f):
    """ICT Turtle Soup: false break of the 20-bar high/low that closes back inside."""
    hh, ll = f.hh(20), f.ll(20); a = f.atr(); out = []
    for i in range(21, f.n):
        if f.l[i] < ll[i] and f.c[i] > ll[i]:
            out.append((i, 1, f.l[i] - 0.1 * a[i]))
        elif f.h[i] > hh[i] and f.c[i] < hh[i]:
            out.append((i, -1, f.h[i] + 0.1 * a[i]))
    return out


def _fvg_entries(f, allowed, direction_filter=None, window=6, stop_pad=0.1):
    bull, bear, top, bot = f.fvg(); a = f.atr(); out = []; last = -1
    for j in range(2, f.n):
        if not allowed[j] or not (bull[j] or bear[j]):
            continue
        d = 1 if bull[j] else -1
        if direction_filter is not None and direction_filter[j] != d:
            continue
        stop = (min(f.l[j - 2], f.l[j - 1]) - stop_pad * a[j]) if d == 1 else (max(f.h[j - 2], f.h[j - 1]) + stop_pad * a[j])
        r = zone_retest(f, j, d, top[j], bot[j], window, stop)
        if r and r[0] > last:
            out.append((r[0], d, r[1])); last = r[0]
    return out


def silver_bullet(f):
    """ICT Silver Bullet: an FVG that forms 10-11 NY (or 03-04 NY London) and is retested in that hour."""
    allowed = f.in_window(10, 11) | f.in_window(3, 4)
    return _fvg_entries(f, allowed, window=max(2, 60 // f.bar_minutes()))


def judas_swing(f):
    """Judas swing / Power of 3: early move below (above) the NY midnight open, then a close back above
    (below) it during the killzones. Stop beyond the day's extreme."""
    mo = f.midnight_open(); dh, dl = f.day_extremes_so_far(); a = f.atr()
    kz = f.in_window(2, 5) | f.in_window(7, 10); out = []
    for i in range(1, f.n):
        if not kz[i] or np.isnan(mo[i]):
            continue
        if dl[i] < mo[i] - 0.5 * a[i] and f.c[i] > mo[i] and f.c[i - 1] <= mo[i]:
            out.append((i, 1, dl[i] - 0.1 * a[i]))
        elif dh[i] > mo[i] + 0.5 * a[i] and f.c[i] < mo[i] and f.c[i - 1] >= mo[i]:
            out.append((i, -1, dh[i] + 0.1 * a[i]))
    return _once_per_day(f, out)


def bos_fvg_continuation(f):
    """TJR-style continuation: break of structure, then enter on the retest of the FVG left by the impulse.
    Stop below the swing low that started the impulse."""
    ev, _, _ = f.bos(3); bull, bear, top, bot = f.fvg(); sl_, sh_ = f.swing_low(3), f.swing_high(3)
    a = f.atr(); out = []; last = -1
    for b in range(5, f.n):
        if ev[b] == 0:
            continue
        d = ev[b]
        js = [j for j in range(b, max(1, b - 6), -1) if (bull[j] if d == 1 else bear[j])]
        if not js:
            continue
        j = js[0]
        stop = (sl_[b] - 0.1 * a[b]) if d == 1 else (sh_[b] + 0.1 * a[b])
        if np.isnan(stop):
            continue
        r = zone_retest(f, b, d, top[j], bot[j], 20, stop)
        if r and r[0] > last:
            out.append((r[0], d, r[1])); last = r[0]
    return out


def choch_order_block(f):
    """Change of character (first break against the trend), then enter on the retest of the order block:
    the last opposite candle before the breaking move."""
    ev, _, ch = f.bos(3); a = f.atr(); out = []; last = -1
    for b in range(10, f.n):
        if ch[b] == 0:
            continue
        d = ch[b]
        ob = next((j for j in range(b - 1, b - 11, -1) if (f.c[j] < f.o[j] if d == 1 else f.c[j] > f.o[j])), None)
        if ob is None:
            continue
        top, bot = f.h[ob], f.l[ob]
        stop = (bot - 0.1 * a[b]) if d == 1 else (top + 0.1 * a[b])
        r = zone_retest(f, b, d, top, bot, 20, stop)
        if r and r[0] > last:
            out.append((r[0], d, r[1])); last = r[0]
    return out


def ote_retracement(f):
    """Optimal Trade Entry: after a break of structure, buy the 62-79% retracement of the impulse leg."""
    ev, _, _ = f.bos(3); sl_, sh_ = f.swing_low(3), f.swing_high(3); a = f.atr(); out = []; last = -1
    for b in range(5, f.n):
        if ev[b] == 0:
            continue
        d = ev[b]
        start = sl_[b] if d == 1 else sh_[b]
        if np.isnan(start):
            continue
        ext = f.h[b] if d == 1 else f.l[b]
        for k in range(b + 1, min(f.n, b + 31)):
            if d == 1:
                ext = max(ext, f.h[k - 1])
                lo79, hi62 = ext - 0.79 * (ext - start), ext - 0.62 * (ext - start)
                if f.l[k] < start:
                    break
                if f.l[k] <= hi62 and f.c[k] > lo79 and k > last:
                    out.append((k, 1, start - 0.1 * a[k])); last = k; break
            else:
                ext = min(ext, f.l[k - 1])
                hi79, lo62 = ext + 0.79 * (start - ext), ext + 0.62 * (start - ext)
                if f.h[k] > start:
                    break
                if f.h[k] >= lo62 and f.c[k] < hi79 and k > last:
                    out.append((k, -1, start + 0.1 * a[k])); last = k; break
    return out


def inverse_fvg(f):
    """Inversion FVG: an FVG that price closes through flips role; enter on its retest from the other side."""
    bull, bear, top, bot = f.fvg(); a = f.atr(); out = []; last = -1
    for j in range(2, f.n):
        if not (bull[j] or bear[j]):
            continue
        for c in range(j + 1, min(f.n, j + 30)):
            if bear[j] and f.c[c] > top[j]:
                d = 1
            elif bull[j] and f.c[c] < bot[j]:
                d = -1
            else:
                continue
            stop = (bot[j] - 0.2 * a[c]) if d == 1 else (top[j] + 0.2 * a[c])
            r = zone_retest(f, c, d, top[j], bot[j], 15, stop)
            if r and r[0] > last:
                out.append((r[0], d, r[1])); last = r[0]
            break
    return out


def htf_bias_fvg_killzone(f):
    """Top-down model: 4-hour trend bias, then an FVG entry in the London or New York killzone."""
    bias = f.htf_trend("4h", 50)
    allowed = f.in_window(2, 5) | f.in_window(7, 10)
    return _fvg_entries(f, allowed, direction_filter=bias, window=12)


def ny_opening_range(f):
    """New York opening range breakout: 09:30-10:00 range, first close outside it before noon."""
    m = f.ny_min
    rh, rl = f.range_levels(9.5, 10)
    out = []
    for i in range(1, f.n):
        if not (600 <= m[i] < 720) or np.isnan(rh[i]):
            continue
        mid = (rh[i] + rl[i]) / 2
        if f.c[i] > rh[i]:
            out.append((i, 1, mid))
        elif f.c[i] < rl[i]:
            out.append((i, -1, mid))
    return _once_per_day(f, out)


# ============================== CLASSIC =========================================================

def ema_cross_9_21(f):
    e9, e21 = f.ema(9), f.ema(21)
    return [(i, 1 if _cross_up(e9, e21, i) else -1, _atr_stop(f, i, 1 if _cross_up(e9, e21, i) else -1))
            for i in range(22, f.n) if _cross_up(e9, e21, i) or _cross_dn(e9, e21, i)]


def ema_trend_pullback(f):
    """EMA 50 above 200 (uptrend): buy when price dips to the 50 EMA and closes back above it."""
    e50, e200 = f.ema(50), f.ema(200); out = []
    for i in range(201, f.n):
        if e50[i] > e200[i] and f.l[i] <= e50[i] < f.c[i]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif e50[i] < e200[i] and f.h[i] >= e50[i] > f.c[i]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def golden_cross(f):
    e50, e200 = f.ema(50), f.ema(200)
    return [(i, 1 if _cross_up(e50, e200, i) else -1, _atr_stop(f, i, 1 if _cross_up(e50, e200, i) else -1, 2.5))
            for i in range(201, f.n) if _cross_up(e50, e200, i) or _cross_dn(e50, e200, i)]


def rsi_reversion(f):
    r = f.rsi(14); out = []
    for i in range(15, f.n):
        if r[i] > 30 >= r[i - 1]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif r[i] < 70 <= r[i - 1]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def rsi2_connors(f):
    """Connors RSI(2): in an uptrend (above EMA 200) buy deep short-term dips (RSI2 < 10), and vice versa."""
    r, e200 = f.rsi(2), f.ema(200); out = []
    for i in range(201, f.n):
        if f.c[i] > e200[i] and r[i] < 10:
            out.append((i, 1, _atr_stop(f, i, 1, 2.0)))
        elif f.c[i] < e200[i] and r[i] > 90:
            out.append((i, -1, _atr_stop(f, i, -1, 2.0)))
    return out


def macd_trend(f):
    """MACD crosses its signal line in the direction of the 200 EMA."""
    e12, e26 = f.ema(12), f.ema(26)
    m = e12 - e26
    s = f.get("macd_sig", lambda: __import__("pandas").Series(m).ewm(span=9, adjust=False).mean().values)
    e200 = f.ema(200); out = []
    for i in range(201, f.n):
        if _cross_up(m, s, i) and f.c[i] > e200[i]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif _cross_dn(m, s, i) and f.c[i] < e200[i]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def bollinger_reversion(f):
    """Close back inside the Bollinger Band after closing outside it."""
    m, sd = f.sma(20), f.std(20); up, lo = m + 2 * sd, m - 2 * sd; out = []
    for i in range(21, f.n):
        if f.c[i - 1] < lo[i - 1] and f.c[i] > lo[i]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif f.c[i - 1] > up[i - 1] and f.c[i] < up[i]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def bollinger_squeeze(f):
    """Volatility squeeze (narrowest band width in 120 bars) followed by a close outside the band."""
    m, sd = f.sma(20), f.std(20); w = 4 * sd / m
    import pandas as pd
    wmin = pd.Series(w).rolling(120).min().values; out = []; armed = -999
    for i in range(121, f.n):
        if w[i - 1] <= wmin[i - 1] * 1.05:
            armed = i
        if i - armed <= 10:
            if f.c[i] > m[i] + 2 * sd[i]:
                out.append((i, 1, m[i])); armed = -999
            elif f.c[i] < m[i] - 2 * sd[i]:
                out.append((i, -1, m[i])); armed = -999
    return out


def donchian_breakout(f):
    """Turtle-style: close above the prior 20-bar high / below the 20-bar low."""
    hh, ll = f.hh(20), f.ll(20); out = []
    for i in range(21, f.n):
        if f.c[i] > hh[i] and f.c[i - 1] <= hh[i - 1]:
            out.append((i, 1, _atr_stop(f, i, 1, 2.0)))
        elif f.c[i] < ll[i] and f.c[i - 1] >= ll[i - 1]:
            out.append((i, -1, _atr_stop(f, i, -1, 2.0)))
    return out


def supertrend(f, n=10, mult=3.0):
    a = f.atr(n); hl2 = (f.h + f.l) / 2
    up, dn = hl2 - mult * a, hl2 + mult * a
    fu, fd = up.copy(), dn.copy(); t = np.ones(f.n, int); out = []
    for i in range(1, f.n):
        fu[i] = max(up[i], fu[i - 1]) if f.c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if f.c[i - 1] < fd[i - 1] else dn[i]
        t[i] = 1 if f.c[i] > fd[i - 1] else -1 if f.c[i] < fu[i - 1] else t[i - 1]
        if i > n and t[i] != t[i - 1]:
            out.append((i, t[i], fu[i] if t[i] == 1 else fd[i]))
    return out


def keltner_breakout(f):
    e20, a = f.ema(20), f.atr(); out = []
    for i in range(21, f.n):
        up, lo = e20[i] + 2 * a[i], e20[i] - 2 * a[i]
        if f.c[i] > up and f.c[i - 1] <= e20[i - 1] + 2 * a[i - 1]:
            out.append((i, 1, e20[i]))
        elif f.c[i] < lo and f.c[i - 1] >= e20[i - 1] - 2 * a[i - 1]:
            out.append((i, -1, e20[i]))
    return out


def ichimoku_tk(f):
    """Tenkan/Kijun cross on the right side of the cloud."""
    import pandas as pd
    H, L = pd.Series(f.h), pd.Series(f.l)
    tk = ((H.rolling(9).max() + L.rolling(9).min()) / 2).values
    kj = ((H.rolling(26).max() + L.rolling(26).min()) / 2).values
    sa = pd.Series((tk + kj) / 2).shift(26).values
    sb = ((H.rolling(52).max() + L.rolling(52).min()) / 2).shift(26).values
    out = []
    for i in range(80, f.n):
        top, bot = max(sa[i], sb[i]), min(sa[i], sb[i])
        if _cross_up(tk, kj, i) and f.c[i] > top:
            out.append((i, 1, min(kj[i], f.c[i] - f.atr()[i])))
        elif _cross_dn(tk, kj, i) and f.c[i] < bot:
            out.append((i, -1, max(kj[i], f.c[i] + f.atr()[i])))
    return out


def stochastic_cross(f):
    import pandas as pd
    H, L, C = pd.Series(f.h), pd.Series(f.l), pd.Series(f.c)
    k = (100 * (C - L.rolling(14).min()) / (H.rolling(14).max() - L.rolling(14).min())).rolling(3).mean().values
    d = pd.Series(k).rolling(3).mean().values; out = []
    for i in range(20, f.n):
        if _cross_up(k, d, i) and k[i] < 20:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif _cross_dn(k, d, i) and k[i] > 80:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def heikin_ashi_trend(f):
    """Heikin-Ashi candle flips colour in the direction of the 50 EMA."""
    hc = (f.o + f.h + f.l + f.c) / 4; ho = np.empty(f.n); ho[0] = (f.o[0] + f.c[0]) / 2
    for i in range(1, f.n):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    up = hc > ho; e50 = f.ema(50); out = []
    for i in range(51, f.n):
        if up[i] and not up[i - 1] and f.c[i] > e50[i]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif not up[i] and up[i - 1] and f.c[i] < e50[i]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def adx_di_trend(f):
    """Strong trend (ADX > 25) with price crossing the 20 EMA in the trend direction (50 EMA slope)."""
    ax, e20, e50 = f.adx(), f.ema(20), f.ema(50); out = []
    for i in range(60, f.n):
        if ax[i] < 25:
            continue
        if e50[i] > e50[i - 5] and f.c[i] > e20[i] and f.c[i - 1] <= e20[i - 1]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif e50[i] < e50[i - 5] and f.c[i] < e20[i] and f.c[i - 1] >= e20[i - 1]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def vwap_trend(f):
    """Price reclaims the session VWAP with the 50 EMA rising (and the reverse)."""
    from app.engine.indicators import vwap
    v = f.get("vwap", lambda: vwap(f.df, 22).values); e50 = f.ema(50); out = []
    for i in range(51, f.n):
        if f.c[i] > v[i] and f.c[i - 1] <= v[i - 1] and e50[i] > e50[i - 3]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif f.c[i] < v[i] and f.c[i - 1] >= v[i - 1] and e50[i] < e50[i - 3]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


def inside_bar_breakout(f):
    """Inside bar (range inside the previous bar), then a close beyond the mother bar, with the 50 EMA."""
    e50 = f.ema(50); out = []
    for i in range(52, f.n):
        mh, ml = f.h[i - 2], f.l[i - 2]
        if not (f.h[i - 1] <= mh and f.l[i - 1] >= ml):
            continue
        if f.c[i] > mh and f.c[i] > e50[i]:
            out.append((i, 1, ml))
        elif f.c[i] < ml and f.c[i] < e50[i]:
            out.append((i, -1, mh))
    return out


def engulfing_at_level(f):
    """Bullish/bearish engulfing candle that also swept the prior 10-bar low/high."""
    ll, hh = f.ll(10), f.hh(10); a = f.atr(); out = []
    for i in range(12, f.n):
        bull = f.c[i] > f.o[i] and f.c[i - 1] < f.o[i - 1] and f.c[i] >= f.o[i - 1] and f.o[i] <= f.c[i - 1]
        bear = f.c[i] < f.o[i] and f.c[i - 1] > f.o[i - 1] and f.c[i] <= f.o[i - 1] and f.o[i] >= f.c[i - 1]
        if bull and min(f.l[i], f.l[i - 1]) < ll[i - 1]:
            out.append((i, 1, min(f.l[i], f.l[i - 1]) - 0.1 * a[i]))
        elif bear and max(f.h[i], f.h[i - 1]) > hh[i - 1]:
            out.append((i, -1, max(f.h[i], f.h[i - 1]) + 0.1 * a[i]))
    return out


def pivot_bounce(f):
    """Classic daily pivots: bounce off S1 in an uptrend day (above P), rejection at R1 in a downtrend."""
    ph, pl, pc = f.prev_day(); a = f.atr(); out = []
    for i in range(1, f.n):
        if np.isnan(ph[i]):
            continue
        p = (ph[i] + pl[i] + pc[i]) / 3; s1, r1 = 2 * p - ph[i], 2 * p - pl[i]
        if f.l[i] <= s1 < f.c[i]:
            out.append((i, 1, f.l[i] - 0.3 * a[i]))
        elif f.h[i] >= r1 > f.c[i]:
            out.append((i, -1, f.h[i] + 0.3 * a[i]))
    return _once_per_day(f, out)


def three_bar_momentum(f):
    """Three closes in a row in the trend direction (above the 200 EMA) after a pullback to the 20 EMA."""
    e20, e200 = f.ema(20), f.ema(200); out = []
    for i in range(205, f.n):
        up3 = f.c[i] > f.c[i - 1] > f.c[i - 2] > f.c[i - 3]
        dn3 = f.c[i] < f.c[i - 1] < f.c[i - 2] < f.c[i - 3]
        if up3 and f.c[i] > e200[i] and min(f.l[i - 5:i]) <= e20[i - 3]:
            out.append((i, 1, _atr_stop(f, i, 1)))
        elif dn3 and f.c[i] < e200[i] and max(f.h[i - 5:i]) >= e20[i - 3]:
            out.append((i, -1, _atr_stop(f, i, -1)))
    return out


# name -> (function, family, timeframes it makes sense on, short description)
LIBRARY = {
    "Asia sweep reversal":       (asia_sweep_reversal, "ICT", INTRADAY, "London sweeps the Asian high/low, then reverses"),
    "London breakout":           (london_breakout, "ICT", INTRADAY, "First close outside the Asian range in London"),
    "NY sweep of London":        (ny_sweep_london, "ICT", INTRADAY, "New York sweeps the London high/low, then reverses"),
    "Previous-day sweep":        (pdh_pdl_sweep, "ICT", ("M5", "M15", "H1"), "Wick through yesterday's high/low and close back in"),
    "Turtle soup":               (turtle_soup, "ICT", ALL_TF, "False break of the 20-bar high/low"),
    "Silver Bullet":             (silver_bullet, "ICT", INTRADAY, "FVG entry 10-11 am / 3-4 am New York"),
    "Judas swing":               (judas_swing, "ICT", INTRADAY, "Fake move past the midnight open, then reversal"),
    "BOS + FVG continuation":    (bos_fvg_continuation, "ICT", SWING_TF, "Break of structure, enter on the FVG retest"),
    "CHoCH + order block":       (choch_order_block, "ICT", SWING_TF, "Change of character, enter at the order block"),
    "OTE retracement":           (ote_retracement, "ICT", SWING_TF, "62-79% retracement after a break of structure"),
    "Inverse FVG":               (inverse_fvg, "ICT", SWING_TF, "Broken FVG flips to support/resistance"),
    "4H bias + killzone FVG":    (htf_bias_fvg_killzone, "ICT", INTRADAY, "Top-down: 4H trend, FVG entry in killzones"),
    "NY opening range breakout": (ny_opening_range, "Session", INTRADAY, "Break of the 9:30-10:00 New York range"),
    "EMA 9/21 cross":            (ema_cross_9_21, "Trend", ALL_TF, "Fast EMA crosses slow EMA"),
    "EMA 50/200 pullback":       (ema_trend_pullback, "Trend", ALL_TF, "Buy dips to the 50 EMA in a 50>200 trend"),
    "Golden / death cross":      (golden_cross, "Trend", SWING_TF, "50 EMA crosses the 200 EMA"),
    "MACD + 200 EMA":            (macd_trend, "Trend", ALL_TF, "MACD signal cross with the 200 EMA trend"),
    "Supertrend":                (supertrend, "Trend", ALL_TF, "Supertrend (10, 3) direction flip"),
    "Ichimoku TK cross":         (ichimoku_tk, "Trend", ALL_TF, "Tenkan/Kijun cross outside the cloud"),
    "ADX trend + 20 EMA":        (adx_di_trend, "Trend", ALL_TF, "Strong trend, re-entry over the 20 EMA"),
    "Heikin-Ashi trend":         (heikin_ashi_trend, "Trend", ALL_TF, "Heikin-Ashi colour flip with the 50 EMA"),
    "VWAP reclaim":              (vwap_trend, "Trend", INTRADAY, "Price reclaims session VWAP with trend"),
    "3-bar momentum":            (three_bar_momentum, "Trend", ALL_TF, "Three closes in a row after a pullback"),
    "Donchian / Turtle 20":      (donchian_breakout, "Breakout", ALL_TF, "Close beyond the 20-bar channel"),
    "Bollinger squeeze":         (bollinger_squeeze, "Breakout", ALL_TF, "Breakout after the tightest bands"),
    "Keltner breakout":          (keltner_breakout, "Breakout", ALL_TF, "Close beyond 2 ATR Keltner channel"),
    "Inside bar breakout":       (inside_bar_breakout, "Breakout", ALL_TF, "Break of the mother bar with trend"),
    "RSI 30/70 reversion":       (rsi_reversion, "Reversion", ALL_TF, "RSI back above 30 / below 70"),
    "RSI(2) Connors":            (rsi2_connors, "Reversion", ALL_TF, "Deep RSI(2) dips in the 200 EMA trend"),
    "Bollinger reversion":       (bollinger_reversion, "Reversion", ALL_TF, "Close back inside the bands"),
    "Stochastic 20/80":          (stochastic_cross, "Reversion", ALL_TF, "Stochastic cross in oversold/overbought"),
    "Engulfing at sweep":        (engulfing_at_level, "Pattern", ALL_TF, "Engulfing candle that swept a 10-bar level"),
    "Daily pivot bounce":        (pivot_bounce, "Pattern", ("M5", "M15", "H1"), "Bounce at S1 / rejection at R1"),
}
