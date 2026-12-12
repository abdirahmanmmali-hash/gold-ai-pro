"""READ-ONLY OANDA v20 REST feed for XAU_USD: live bid/ask/spread and M1-D candles with tick volume.
Works on any server (Linux cloud included). Only GET requests are made: no orders, ever.
Needs a free OANDA practice (demo) account: OANDA_TOKEN and OANDA_ACCOUNT in .env."""
import json, urllib.request, urllib.parse
from datetime import datetime, timezone
from app import config

GRAN = {"M1": "M1", "M5": "M5", "M15": "M15", "H1": "H1", "H4": "H4", "D1": "D"}

def _ts(s):
    s = str(s)
    if s.replace(".", "").isdigit():
        return int(float(s))
    s = s.rstrip("Z")
    if "." in s:
        s = s[:s.index(".")]
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp())

class OandaReader:
    kind, poll, offset_hours = "oanda", None, 0.0

    def __init__(self):
        self.base = config.OANDA_URL or ("https://api-fxtrade.oanda.com" if config.OANDA_ENV == "live"
                                         else "https://api-fxpractice.oanda.com")
        self.symbol = "XAUUSD"
        self.instrument = config.OANDA_INSTRUMENT

    def _get(self, path, params=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {config.OANDA_TOKEN}",
                                                   "Accept-Datetime-Format": "RFC3339"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())

    def connect(self):
        if not (config.OANDA_TOKEN and config.OANDA_ACCOUNT):
            raise RuntimeError("OANDA_TOKEN / OANDA_ACCOUNT not set")
        self.tick()
        print(f"[oanda] connected ({config.OANDA_ENV}) | {self.instrument}")

    def close(self):
        pass

    def tick(self):
        p = self._get(f"/v3/accounts/{config.OANDA_ACCOUNT}/pricing", {"instruments": self.instrument})["prices"][0]
        bid, ask = float(p["bids"][0]["price"]), float(p["asks"][0]["price"])
        return {"bid": bid, "ask": ask, "spread": round(ask - bid, 2), "time": _ts(p["time"]),
                "tradeable": bool(p.get("tradeable", True))}

    def rates(self, tf, count):
        params = {"granularity": GRAN[tf], "count": min(int(count), 5000), "price": "M"}
        if tf in ("H4", "D1"):
            params.update(dailyAlignment=0, alignmentTimezone="UTC")
        out = []
        for c in self._get(f"/v3/instruments/{self.instrument}/candles", params)["candles"]:
            m = c["mid"]
            out.append((_ts(c["time"]), float(m["o"]), float(m["h"]), float(m["l"]), float(m["c"]), int(c.get("volume", 0))))
        return out
