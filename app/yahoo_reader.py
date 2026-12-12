"""Fallback data source when MT5 is not available (Mac, no MT5, or MT5 closed).
Yahoo gold futures (GC=F): free, delayed several minutes, no economic calendar."""
from app import config

class YahooReader:
    kind, poll, offset_hours = "yahoo", 60, 0.0

    def __init__(self):
        self.symbol = config.YAHOO_SYMBOL

    def connect(self):
        import yfinance  # noqa: F401  (fail early if missing)
        print(f"[yahoo] using {self.symbol} (delayed data, no news calendar)")

    def close(self):
        pass

    def tick(self):
        return None          # Yahoo has no live tick; the latest 5-minute candle is used instead

    def rates(self, tf, count, symbol=None):
        import yfinance as yf
        small = count <= 300
        interval, period = {"M1": ("1m", "1d" if small else "7d"), "M5": ("5m", "2d" if small else "59d"), "M15": ("15m", "5d" if small else "59d"),
                            "H1": ("1h", "30d" if small else "729d"), "H4": ("1h", "30d" if small else "729d"),
                            "D1": ("1d", "1y" if small else "max")}[tf]
        df = yf.download(symbol or self.symbol, period=period, interval=interval, auto_adjust=True, progress=False)
        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
        df = df.dropna()
        if df.empty:
            raise RuntimeError(f"Yahoo returned no {tf} data")
        df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
        if tf == "H4":
            df = df.resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last",
                                        "Volume": "sum"}).dropna()
        return [(int(t.timestamp()), float(r.Open), float(r.High), float(r.Low), float(r.Close),
                 int(r.Volume) if "Volume" in df else 0) for t, r in df.tail(count).iterrows()]


def macro_rates(symbol, count=300):
    """Hourly candles for a macro symbol (DXY, US10Y) from Yahoo, whatever the main data source is."""
    return YahooReader().rates("H1", count, symbol=symbol)
