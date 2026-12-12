"""Default data source: Yahoo gold futures (GC=F) candles, shifted onto live XAU/USD spot measured from
Swissquote's free real-time quote feed, so prices match brokers and TradingView. No account needed."""
import statistics
import time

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
        """Live spot bid/ask from Swissquote (real time). None if unavailable."""
        try:
            from app import spot
            return spot.quote()
        except Exception as e:
            print(f"[spot] live price unavailable: {e}")
            return None

    def basis(self):
        """Futures minus spot, median of recent measurements (saved between runs). 0 if switched off."""
        if not config.SPOT_ADJUST:
            return 0.0
        if getattr(self, "_basis_at", 0) > time.time() - 240:
            return self._basis
        from app import db
        try:
            hist = list(db.get_state("spot_basis_hist") or [])
        except Exception:
            hist = []
        try:
            import yfinance as yf
            tk = self.tick()
            df = yf.download(self.symbol, period="1d", interval="1m", auto_adjust=True, progress=False)
            df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
            last_t = df.index[-1].timestamp() if len(df) else 0
            if tk and len(df) and time.time() - tk["time"] < 300 and abs(tk["time"] - last_t) < 1200:
                b = float(df.Close.iloc[-1]) - (tk["bid"] + tk["ask"]) / 2
                if abs(b) < 150:
                    hist = (hist + [round(b, 2)])[-12:]
                    try: db.set_state("spot_basis_hist", hist)
                    except Exception: pass
        except Exception as e:
            print(f"[spot] basis not updated: {e}")
        self._basis = round(statistics.median(hist), 2) if hist else 0.0
        self._basis_at = time.time()
        try: db.set_state("spot_basis", self._basis)
        except Exception: pass
        return self._basis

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
        b = 0.0 if symbol else self.basis()                   # macro symbols (DXY, yields) are not shifted
        return [(int(t.timestamp()), float(r.Open) - b, float(r.High) - b, float(r.Low) - b, float(r.Close) - b,
                 int(r.Volume) if "Volume" in df else 0) for t, r in df.tail(count).iterrows()]


def macro_rates(symbol, count=300):
    """Hourly candles for a macro symbol (DXY, US10Y) from Yahoo, whatever the main data source is."""
    return YahooReader().rates("H1", count, symbol=symbol)
