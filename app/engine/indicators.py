import numpy as np
import pandas as pd

def ema(s, n): return s.ewm(span=n, adjust=False).mean()

def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))

def atr(df, n=14):
    pc = df.Close.shift()
    tr = pd.concat([df.High - df.Low, (df.High - pc).abs(), (df.Low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False).mean()

def macd_hist(s):
    m = ema(s, 12) - ema(s, 26)
    return m - ema(m, 9)

def vwap(df, session_start_hour_utc=0):
    """Session VWAP (resets daily at session_start_hour_utc). Uses tick volume; equal weights if none."""
    tp = (df.High + df.Low + df.Close) / 3
    vol = df["Volume"] if "Volume" in df and float(df["Volume"].sum()) > 0 else pd.Series(1.0, index=df.index)
    vol = vol.replace(0, 1.0)
    day = (df.index - pd.Timedelta(hours=session_start_hour_utc)).floor("D")
    pv = (tp * vol).groupby(day).cumsum()
    vv = vol.groupby(day).cumsum()
    return pv / vv

def adx(df, n=14):
    up, dn = df.High.diff(), -df.Low.diff()
    plus = ((up > dn) & (up > 0)) * up
    minus = ((dn > up) & (dn > 0)) * dn
    a = atr(df, n)
    pdi = 100 * plus.ewm(alpha=1/n, adjust=False).mean() / a
    mdi = 100 * minus.ewm(alpha=1/n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1/n, adjust=False).mean()

def bb_width(s, n=20, k=2.0):
    m, sd = s.rolling(n).mean(), s.rolling(n).std()
    return (2 * k * sd) / m
