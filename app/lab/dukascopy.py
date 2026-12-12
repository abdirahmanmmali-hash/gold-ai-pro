"""Free historical XAU/USD spot data from Dukascopy Bank's public datafeed (no account needed).
One compressed file per day of 1-minute candles; files are cached on disk so later runs only fetch new days."""
import lzma
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

URL = "https://datafeed.dukascopy.com/datafeed/{sym}/{y:04d}/{m:02d}/{d:02d}/BID_candles_min_1.bi5"   # month is 0-based
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DIV = {"XAUUSD": 1000.0}
REC = np.dtype([("t", ">i4"), ("o", ">i4"), ("c", ">i4"), ("l", ">i4"), ("h", ">i4"), ("v", ">f4")])
AGG = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}


def _get(url, path):
    for attempt in range(4):
        r = subprocess.run(["curl", "-sS", "-f", "-L", "--max-time", "40", "-A", UA, "-o", path, url],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return "ok"
        if "404" in r.stderr:
            return "none"
        time.sleep(2 + 3 * attempt)
    return "failed"


def _parse(raw, day, div):
    if not raw:
        return None
    data = lzma.decompress(raw)
    n = len(data) // 24
    if not n:
        return None
    rec = np.frombuffer(data[:n * 24], dtype=REC)               # time, open, close, low, high, volume
    t0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
    idx = pd.to_datetime(t0 + rec["t"].astype(float), unit="s", utc=True)
    df = pd.DataFrame({"Open": rec["o"] / div, "Close": rec["c"] / div, "Low": rec["l"] / div,
                       "High": rec["h"] / div, "Volume": rec["v"].astype(float)}, index=idx)
    return df[df.Volume > 0][["Open", "High", "Low", "Close", "Volume"]]   # zero-volume rows = market closed


def day_m1(day, sym="XAUUSD", cache="lab_data/dukascopy"):
    os.makedirs(cache, exist_ok=True)
    p = os.path.join(cache, f"{sym}_{day:%Y%m%d}.bi5")
    recent = day >= date.today() - timedelta(days=2)            # today/yesterday may still change: never cache
    if not os.path.exists(p) or recent:
        url = URL.format(sym=sym, y=day.year, m=day.month - 1, d=day.day)
        got = _get(url, p)
        if got == "none":
            open(p, "wb").close()                               # remember "no data" (weekend/holiday)
        elif got == "failed":
            if os.path.exists(p):
                os.remove(p)
            return None                                         # network problem: try again next run
    raw = open(p, "rb").read()
    try:
        return _parse(raw, day, DIV.get(sym, 1000.0))
    except Exception:
        os.remove(p)                                            # corrupted download: retry next time
        return None


def history(days=730, sym="XAUUSD", workers=6):
    end = date.today() - timedelta(days=1)
    days_list = [end - timedelta(days=i) for i in range(days)]
    days_list = [d for d in days_list if d.weekday() != 5]      # gold is shut all Saturday
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(lambda d: day_m1(d, sym), days_list) if p is not None and len(p)]
    if not parts:
        raise RuntimeError("Dukascopy returned no data")
    m1 = pd.concat(parts).sort_index()
    m1 = m1[~m1.index.duplicated()]
    print(f"[dukascopy] {len(parts)} days, {len(m1)} one-minute candles in {time.time() - t0:.0f}s "
          f"({m1.index[0]:%Y-%m-%d} -> {m1.index[-1]:%Y-%m-%d})")
    return m1


def frames_from_m1(m1):
    out = {}
    for tf, rule in (("M5", "5min"), ("M15", "15min"), ("H1", "1h"), ("H4", "4h")):
        out[tf] = m1.resample(rule).agg(AGG).dropna()
    return out
