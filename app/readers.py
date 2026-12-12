from app import config

def make_reader():
    """DATA_SOURCE=auto: OANDA broker API if configured (works in the cloud), else MT5 (Windows), else Yahoo."""
    src = config.DATA_SOURCE
    if src == "yahoo":
        from app.yahoo_reader import YahooReader
        r = YahooReader(); r.connect(); return r
    if src == "oanda" or (src == "auto" and config.OANDA_TOKEN):
        try:
            from app.oanda_reader import OandaReader
            r = OandaReader(); r.connect(); return r
        except Exception as e:
            if src == "oanda":
                raise
            print(f"[data] OANDA unavailable ({e}). Trying MT5.")
    if src in ("auto", "mt5"):
        try:
            from app.mt5_connector import MT5Reader
            r = MT5Reader(); r.connect(); return r
        except Exception as e:
            if src == "mt5":
                raise
            print(f"[data] MT5 unavailable ({e}). Falling back to Yahoo (delayed).")
    from app.yahoo_reader import YahooReader
    r = YahooReader(); r.connect(); return r
