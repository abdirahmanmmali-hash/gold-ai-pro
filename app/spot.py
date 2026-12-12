"""Live XAU/USD spot price from Swissquote's public quote feed (free, no account, real time).

Yahoo's gold candles are COMEX futures (GC=F): a few minutes delayed and usually $10-40 above spot because of
carry. Brokers and TradingView's XAUUSD show spot. We measure the gap (the "basis") and shift the futures candles
onto spot, so every price, signal and chart in the app matches what your broker shows."""
import json
import statistics
import subprocess
import time
import urllib.request

URL = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _fetch(url=URL):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        return urllib.request.urlopen(req, timeout=10).read().decode()
    except Exception:
        r = subprocess.run(["curl", "-sS", "-f", "--max-time", "10", "-A", UA, url], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "curl failed")
        return r.stdout


def parse(text, profile="prime"):
    """-> {"bid", "ask", "spread", "time"} using the median across Swissquote servers of one spread profile."""
    rows = json.loads(text)
    bids, asks, ts = [], [], []
    for srv in rows if isinstance(rows, list) else []:
        prices = srv.get("spreadProfilePrices") or []
        p = next((x for x in prices if x.get("spreadProfile") == profile), prices[0] if prices else None)
        if p and p.get("bid") and p.get("ask"):
            bids.append(float(p["bid"])); asks.append(float(p["ask"]))
            if srv.get("ts"):
                ts.append(int(srv["ts"]) // 1000)
    if not bids:
        raise RuntimeError("no Swissquote prices")
    bid, ask = statistics.median(bids), statistics.median(asks)
    return {"bid": round(bid, 2), "ask": round(ask, 2), "spread": round(ask - bid, 2),
            "time": max(ts) if ts else int(time.time()), "source": "Swissquote"}


def quote():
    return parse(_fetch())
