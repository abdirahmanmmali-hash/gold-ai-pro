"""Shared building blocks for the Strategy Lab. Every value at bar i uses only bars 0..i (no look-ahead)."""
import numpy as np
import pandas as pd

from app.engine.indicators import ema, rsi, atr, adx

NY = "America/New_York"


class F:
    """Lazily computed, cached features for one OHLC frame (UTC DatetimeIndex)."""

    def __init__(self, df, tf):
        self.df, self.tf = df, tf
        self.o, self.h, self.l, self.c = (df[k].values.astype(float) for k in ("Open", "High", "Low", "Close"))
        self.n = len(df)
        self._c = {}

    def get(self, key, fn):
        if key not in self._c:
            self._c[key] = fn()
        return self._c[key]

    # ---- indicators -------------------------------------------------------------------------
    def ema(self, n): return self.get(("ema", n), lambda: ema(self.df.Close, n).values)
    def rsi(self, n=14): return self.get(("rsi", n), lambda: rsi(self.df.Close, n).fillna(50).values)
    def atr(self, n=14): return self.get(("atr", n), lambda: atr(self.df, n).bfill().values)
    def adx(self, n=14): return self.get(("adx", n), lambda: adx(self.df, n).fillna(0).values)
    def sma(self, n): return self.get(("sma", n), lambda: self.df.Close.rolling(n).mean().values)
    def std(self, n): return self.get(("std", n), lambda: self.df.Close.rolling(n).std().values)
    def hh(self, n): return self.get(("hh", n), lambda: self.df.High.rolling(n).max().shift(1).values)   # prior n bars
    def ll(self, n): return self.get(("ll", n), lambda: self.df.Low.rolling(n).min().shift(1).values)

    # ---- time ------------------------------------------------------------------------------------
    @property
    def ny(self):
        return self.get("ny", lambda: self.df.index.tz_convert(NY))

    @property
    def ny_min(self):                       # minutes since NY midnight at bar OPEN
        return self.get("nym", lambda: (self.ny.hour * 60 + self.ny.minute).values)

    @property
    def ny_day(self):
        return self.get("nyd", lambda: self.ny.normalize().values)

    def bar_minutes(self):
        return {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}[self.tf]

    def in_window(self, start_h, end_h):
        """Bar opens inside [start_h, end_h) New York time (handles daylight saving)."""
        m = self.ny_min
        return (m >= start_h * 60) & (m < end_h * 60)

    # ---- swings (fractals) confirmed k bars later -------------------------------------------
    def swing_high(self, k=3):
        def f():
            h = self.df.High
            piv = h == h.rolling(2 * k + 1, center=True).max()
            return h.where(piv).shift(k).ffill().values
        return self.get(("swh", k), f)

    def swing_low(self, k=3):
        def f():
            l = self.df.Low
            piv = l == l.rolling(2 * k + 1, center=True).min()
            return l.where(piv).shift(k).ffill().values
        return self.get(("swl", k), f)

    def bos(self, k=3):
        """+1 at the bar whose close first breaks the last confirmed swing high, -1 for swing low; and
        trend state (+1/-1) after the latest break. Returns (events, trend, choch)."""
        def f():
            sh, sl, c = self.swing_high(k), self.swing_low(k), self.c
            ev = np.zeros(self.n, int); tr = np.zeros(self.n, int); ch = np.zeros(self.n, int)
            used_h = used_l = np.nan; t = 0
            for i in range(1, self.n):
                if not np.isnan(sh[i]) and sh[i] != used_h and c[i] > sh[i]:
                    ev[i] = 1; ch[i] = 1 if t == -1 else 0; t = 1; used_h = sh[i]
                elif not np.isnan(sl[i]) and sl[i] != used_l and c[i] < sl[i]:
                    ev[i] = -1; ch[i] = -1 if t == 1 else 0; t = -1; used_l = sl[i]
                tr[i] = t
            return ev, tr, ch
        return self.get(("bos", k), f)

    # ---- sessions / daily levels -------------------------------------------------------------
    def range_levels(self, start_h, end_h):
        """High/low of today's [start_h, end_h) NY window, known only once the window has closed.
        Windows that start before midnight (e.g. Asia 19-24 -> use start_h<0) are supported via an offset."""
        def f():
            off = pd.Timedelta(hours=-start_h if start_h < 0 else 0)
            ny = self.ny + off
            m = (ny.hour * 60 + ny.minute).values
            s, e = (start_h + (-start_h if start_h < 0 else 0)) * 60, (end_h + (-start_h if start_h < 0 else 0)) * 60
            day = ny.normalize()
            inside = (m >= s) & (m < e)
            g = pd.DataFrame({"h": np.where(inside, self.h, np.nan), "l": np.where(inside, self.l, np.nan), "d": day})
            hi = g.groupby("d")["h"].transform("max").values
            lo = g.groupby("d")["l"].transform("min").values
            done = m >= e                                     # window finished for this session day
            return np.where(done, hi, np.nan), np.where(done, lo, np.nan)
        return self.get(("rng", start_h, end_h), f)

    def prev_day(self):
        """Previous NY trading day's high/low/close (day rolls at 17:00 NY, the gold daily close)."""
        def f():
            day = (self.ny + pd.Timedelta(hours=7)).normalize()
            g = pd.DataFrame({"h": self.h, "l": self.l, "c": self.c, "d": day})
            d = g.groupby("d").agg(h=("h", "max"), l=("l", "min"), c=("c", "last")).shift(1)
            j = d.reindex(day)
            return j.h.values, j.l.values, j.c.values
        return self.get("pd", f)

    def midnight_open(self):
        def f():
            day = self.ny.normalize()
            m = self.ny_min
            s = pd.Series(np.where(m == 0, self.o, np.nan)).groupby(day).transform("first")
            return s.values
        return self.get("mo", f)

    def day_extremes_so_far(self):
        """Lowest low / highest high of the NY day up to and including bar i."""
        def f():
            day = self.ny.normalize()
            g = pd.DataFrame({"h": self.h, "l": self.l, "d": day})
            return g.groupby("d")["h"].cummax().values, g.groupby("d")["l"].cummin().values
        return self.get("dx", f)

    # ---- fair value gaps ---------------------------------------------------------------------
    def fvg(self):
        """Bullish FVG formed at bar i: low[i] > high[i-2] (zone high[i-2]..low[i]).
        Bearish: high[i] < low[i-2] (zone high[i]..low[i-2]). Returns (bull, bear, top, bottom)."""
        def f():
            h, l = self.h, self.l
            bull = np.zeros(self.n, bool); bear = np.zeros(self.n, bool)
            top = np.full(self.n, np.nan); bot = np.full(self.n, np.nan)
            a = self.atr()
            for i in range(2, self.n):
                if l[i] - h[i - 2] > 0.1 * a[i]:
                    bull[i] = True; top[i], bot[i] = l[i], h[i - 2]
                elif l[i - 2] - h[i] > 0.1 * a[i]:
                    bear[i] = True; top[i], bot[i] = l[i - 2], h[i]
            return bull, bear, top, bot
        return self.get("fvg", f)

    def htf_trend(self, rule="4h", n=50):
        """Higher-timeframe bias: +1 if the last COMPLETED higher-timeframe close is above its EMA(n)."""
        def f():
            r = self.df.Close.resample(rule, label="right", closed="right").last().dropna()
            e = ema(r, n)
            b = np.sign(r - e).shift(0)
            return b.reindex(self.df.index, method="ffill").shift(1).fillna(0).values
        return self.get(("htf", rule, n), f)


def zone_retest(f, start, direction, top, bot, window, stop):
    """After a zone appears at bar `start`, signal on the first later bar (within `window`) that trades into
    the zone and closes on the right side of it. Returns (bar, stop) or None."""
    end = min(f.n, start + 1 + window)
    for k in range(start + 1, end):
        if direction == 1:
            if f.c[k] < bot:                 # zone broken: idea is dead
                return None
            if f.l[k] <= top and f.c[k] > bot:
                return k, stop
        else:
            if f.c[k] > top:
                return None
            if f.h[k] >= bot and f.c[k] < top:
                return k, stop
    return None
