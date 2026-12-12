"""Live use of the Strategy Lab: strategies the lab APPROVED on real data can trigger live signals.
Only fully closed candles are used, exactly like in the backtest."""
import json
from pathlib import Path

from app.lab.features import F
from app.lab.strategies import LIBRARY

LAB_FILE = Path(__file__).resolve().parents[2] / "state" / "lab.json"
TF_SEC = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}


def approved(path=LAB_FILE):
    try:
        lab = json.loads(Path(path).read_text())
    except Exception:
        return []
    return [x for x in lab.get("approved", []) if x.get("strategy") in LIBRARY]


def closed(df, tf, now_ts):
    """Drop the candle that is still forming."""
    keep = [int(t.timestamp()) + TF_SEC[tf] <= now_ts + 1 for t in df.index]
    return df[keep]


def fired(name, tf, df, now_ts):
    """(direction, stop, bar_time) if strategy `name` signalled on the last closed `tf` candle, else None."""
    fn = LIBRARY[name][0]
    df = closed(df, tf, now_ts)
    if len(df) < 210:
        return None
    f = F(df, tf)
    sigs = [s for s in fn(f) if s[0] == f.n - 1]
    if not sigs:
        return None
    i, d, stop = sigs[-1]
    return d, float(stop), int(df.index[-1].timestamp())


def lab_candidates(a, frames, make, account, risk_pct, path=LAB_FILE):
    out = []
    for ap in approved(path):
        name, tf = ap["strategy"], ap["tf"]
        if tf not in frames or frames[tf] is None or len(frames[tf]) < 210:
            continue
        try:
            hit = fired(name, tf, frames[tf], a["now"])
        except Exception as e:
            print(f"[lab] {name} {tf} failed live: {e}")
            continue
        if not hit:
            continue
        d, stop, _ = hit
        side = "BUY" if d == 1 else "SELL"
        px = a["price"]
        if (stop >= px) if d == 1 else (stop <= px):
            continue
        desc = LIBRARY[name][3]
        out.append(make(a, frames, f"Lab: {name}", side, tf, px, px, stop, "market",
                        f"Strategy Lab approved: {name} on {tf} ({desc}). Passed the out-of-sample test on real gold data.",
                        account, risk_pct))
    return out
