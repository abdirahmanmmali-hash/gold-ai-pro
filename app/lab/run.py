"""Run the whole Strategy Lab on real gold data and save state/lab.json.

    python -m app.lab.run              # downloads data from Yahoo Finance (GC=F gold futures)
    python -m app.lab.run --csv DIR    # uses DIR/M5.csv, DIR/M15.csv ... (columns time,Open,High,Low,Close)
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd

from app.lab.features import F
from app.lab.harness import evaluate, RRS
from app.lab.strategies import LIBRARY

OUT = os.path.join("state", "lab.json")
TFS = ("M5", "M15", "H1", "H4", "D1")


SOURCES = {}


def download(symbol="GC=F", years=2):
    """Intraday: Dukascopy spot XAU/USD (years of 1-minute data, free). Fallback and daily: Yahoo GC=F."""
    frames = {}
    try:
        from app.lab.dukascopy import history, frames_from_m1
        frames = frames_from_m1(history(int(365 * years)))
        SOURCES.update({tf: "Dukascopy XAU/USD spot" for tf in frames})
    except Exception as e:
        print(f"[lab] Dukascopy unavailable ({e}); using Yahoo for intraday data")
    yh = _yahoo(symbol, need=[tf for tf in ("M5", "M15", "H1", "D1") if tf not in frames])
    if "H1" in yh and "H4" not in frames:
        yh["H4"] = yh["H1"].resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    for tf, df in yh.items():
        frames[tf] = df; SOURCES[tf] = "Yahoo GC=F futures"
    return frames


def _yahoo(symbol, need):
    import yfinance as yf
    spec = {k: v for k, v in {"M5": ("5m", "59d"), "M15": ("15m", "59d"), "H1": ("1h", "729d"), "D1": ("1d", "max")}.items()
            if k in need}
    frames = {}
    for tf, (iv, per) in spec.items():
        for attempt in range(3):
            try:
                df = yf.download(symbol, period=per, interval=iv, auto_adjust=True, progress=False)
                df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
                df = df[["Open", "High", "Low", "Close"]].dropna()
                df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
                if len(df):
                    frames[tf] = df
                    break
            except Exception as e:
                print(f"[lab] {tf} download failed ({e}), retrying")
                time.sleep(3)
    if "D1" in frames:
        frames["D1"] = frames["D1"][frames["D1"].index >= "2005-01-01"]
    return frames


def load_csv(d):
    frames = {}
    for tf in TFS:
        p = os.path.join(d, f"{tf}.csv")
        if os.path.exists(p):
            df = pd.read_csv(p, index_col=0, parse_dates=True)
            df.index = pd.to_datetime(df.index, utc=True)
            frames[tf] = df[["Open", "High", "Low", "Close"]]
    return frames


def _curve(trades, points=48):
    if not trades:
        return []
    eq = np.cumsum([t["r"] for t in trades])
    idx = np.unique(np.linspace(0, len(eq) - 1, min(points, len(eq))).astype(int))
    return [round(float(eq[i]), 2) for i in idx]


def run(frames, only=None):
    t0 = time.time(); results = []; combos = 0
    feats = {tf: F(df, tf) for tf, df in frames.items() if len(df) > 300}
    for name, (fn, family, tfs, desc) in LIBRARY.items():
        if only and name not in only:
            continue
        for tf in tfs:
            if tf not in feats:
                continue
            r = evaluate(feats[tf], name, fn)
            combos += len(RRS)
            r.update(family=family, desc=desc)
            tr = r.pop("trades", [])
            r["curve"] = _curve(tr)
            r["recent"] = tr[-8:]
            results.append(r)
            if "error" in r:
                print(f"[lab] {name} {tf}: ERROR {r['error']}")
    order = {"Approved": 0, "Promising": 1, "Weak edge": 2, "Rejected": 3, "Not enough trades": 4}
    results.sort(key=lambda r: (order.get(r.get("verdict"), 4),
                                -((r.get("out_of_sample") or {}).get("exp") or -9)))
    data = {tf: {"bars": len(df), "from": str(df.index[0])[:16], "to": str(df.index[-1])[:16]} for tf, df in frames.items()}
    lab = {"generated": int(time.time()), "seconds": round(time.time() - t0, 1), "source": ", ".join(sorted({f"{v} ({k})" for k, v in SOURCES.items()})) or "test data",
           "strategies": len({r["strategy"] for r in results}), "tests": len(results), "combos": combos,
           "data": data, "results": results,
           "approved": [{"strategy": r["strategy"], "tf": r["tf"], "rr": r["rr"]} for r in results if r.get("verdict") == "Approved"],
           "rules": ("Entry at the next candle's open after the signal; stop-loss and one fixed reward:risk target; "
                     "stop counted first when both are hit in one candle; $0.35/oz costs on every trade; "
                     "reward:risk chosen on the first 70% of data, judged on the last 30% (unseen).")}
    return lab


def report(lab):
    print(f"\nSTRATEGY LAB  {lab['strategies']} strategies, {lab['tests']} strategy/timeframe tests, "
          f"{lab['combos']} variants, {lab['seconds']}s")
    for tf, d in lab["data"].items():
        print(f"  data {tf}: {d['bars']} bars {d['from']} -> {d['to']}")
    print(f"\n{'strategy':28} {'tf':4} {'rr':>4} {'n':>5} {'win%':>6} {'PF':>5} {'exp':>7} {'OOS n':>6} "
          f"{'OOS exp':>8} {'OOS PF':>7} {'folds':>5}  verdict")
    for r in lab["results"]:
        if "error" in r:
            continue
        a, o = r["all"], r["out_of_sample"]
        print(f"{r['strategy'][:28]:28} {r['tf']:4} {r['rr']:>4} {a['n']:>5} {a['win_rate'] or 0:>6} {a['pf'] or 0:>5} "
              f"{a['exp'] or 0:>7} {o['n']:>6} {o['exp'] or 0:>8} {o['pf'] or 0:>7} {r['folds_positive']:>2}/{r['folds']}  {r['verdict']}")
    print(f"\nApproved: {len(lab['approved'])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    frames = load_csv(a.csv) if a.csv else download()
    if not frames:
        raise SystemExit("no data")
    lab = run(frames)
    report(lab)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as fh:
        json.dump(lab, fh, separators=(",", ":"), default=lambda x: x.item() if hasattr(x, "item") else str(x))
    print(f"saved {a.out} ({os.path.getsize(a.out) // 1024} KB)")


if __name__ == "__main__":
    main()
