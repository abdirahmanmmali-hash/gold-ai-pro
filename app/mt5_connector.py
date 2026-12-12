"""READ-ONLY MetaTrader 5 connector (Windows + desktop MT5 terminal). Market data only;
there is no order, position or trade call anywhere in this project (tests enforce it)."""
import time
import MetaTrader5 as mt5
from app import config

_TF = {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15, "H1": mt5.TIMEFRAME_H1,
       "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1}

class MT5Reader:
    kind, poll = "mt5", None

    def __init__(self):
        self.symbol, self.offset_hours = None, 0

    def connect(self):
        ok = mt5.initialize(config.MT5_PATH) if config.MT5_PATH else mt5.initialize()
        if not ok:
            raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}. "
                               "Open the MT5 terminal and log into your demo account first.")
        self.symbol = self._resolve_symbol()
        mt5.symbol_select(self.symbol, True)
        self.offset_hours = self._offset()
        info = mt5.account_info()
        print(f"[mt5] connected | {self.symbol} | server UTC offset {self.offset_hours}h"
              + (f" | account {info.login} ({'demo' if info.trade_mode == 0 else 'NOT DEMO'})" if info else ""))

    def close(self):
        mt5.shutdown()

    def _resolve_symbol(self):
        want = config.SYMBOL.upper()
        names = [s.name for s in (mt5.symbols_get() or [])]
        for n in names:
            if n.upper() == want: return n
        for n in names:
            if n.upper().startswith(want) or ("XAU" in n.upper() and "USD" in n.upper()): return n
        raise RuntimeError(f"No gold symbol matching '{config.SYMBOL}'. "
                           "Set SYMBOL in .env to the exact name in MT5 Market Watch.")

    def _offset(self):
        if config.OFFSET_SETTING.lower() != "auto":
            return float(config.OFFSET_SETTING)
        tick = mt5.symbol_info_tick(self.symbol)
        if tick:
            diff = tick.time - time.time()
            off = round(diff / 3600)
            if abs(diff - off * 3600) < 300 and abs(off) <= 14:
                return float(off)
        print("[mt5] market closed: could not auto-detect broker time offset; using the saved value.")
        try:
            from app.db import get_state
            return float(get_state("broker_offset", 0))
        except Exception:
            return 0.0

    def tick(self):
        """Live bid/ask right now, or None."""
        t = mt5.symbol_info_tick(self.symbol)
        if not t or not t.bid:
            return None
        return {"bid": float(t.bid), "ask": float(t.ask), "spread": round(float(t.ask) - float(t.bid), 2),
                "time": int(t.time - self.offset_hours * 3600)}

    def rates(self, tf, count):
        """[(utc_epoch_seconds, o, h, l, c, tick_volume), ...] oldest first."""
        arr = mt5.copy_rates_from_pos(self.symbol, _TF[tf], 0, count)
        if arr is None:
            raise RuntimeError(f"copy_rates failed for {tf}: {mt5.last_error()}")
        return [(int(r["time"]) - int(self.offset_hours * 3600), float(r["open"]), float(r["high"]),
                 float(r["low"]), float(r["close"]), int(r["tick_volume"])) for r in arr]
