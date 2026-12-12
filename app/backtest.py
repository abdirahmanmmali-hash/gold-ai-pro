"""Backtests on YOUR stored candles.
  python -m app.backtest --engine --days 120     replay the live signal engine (recommended)
  python -m app.backtest --tf D1                 classic strategy-library test (666 combinations)
Results are saved for the dashboard, and the learning model is retrained from them."""
import argparse, json
from app import config, db
from app.engine.stats import perf

HOLD = {"D1": 10, "H4": 30, "H1": 48}

def load_frames(sym, days=None):
    import pandas as pd
    fr = {tf: db.candles_df(sym, tf) for tf in ("M1", "M5", "M15", "H1", "H4")}
    if days:
        cut = fr["M5"].index[-1] - pd.Timedelta(days=days + 40)          # +40 days warm-up for H4 averages
        fr = {k: v[v.index >= cut] for k, v in fr.items()}
    return fr

def run_engine(days, min_quality, quiet=False):
    from app.engine.replay import replay
    from app.engine.learn import train, setup_report
    import pandas as pd
    sym = db.q("SELECT symbol FROM candles WHERE tf='M5' ORDER BY ts DESC LIMIT 1")[0]["symbol"]
    fr = load_frames(sym, days)
    mac = {k: db.candles_df(k, "H1") for k in config.MACRO}
    start = fr["M5"].index[-1] - pd.Timedelta(days=days) if days else None
    say = (lambda *a: None) if quiet else print
    say(f"Replaying the signal engine on {sym}: M5 {fr['M5'].index[0]:%Y-%m-%d} to {fr['M5'].index[-1]:%Y-%m-%d}")
    trades = replay(fr, mac, min_quality=min_quality, cost=config.COST, start=start,
                    progress=None if quiet else (lambda k, n: print(f"  {k}/{n} steps")))
    overall = perf([t["r"] for t in trades])
    live = [dict(r, confirmations=json.loads(r["confirmations"])) for r in
            db.q("SELECT setup, side, quality, confirmations, r FROM signals WHERE r IS NOT NULL AND confirmations IS NOT NULL")]
    report = setup_report(live, trades)
    model = train(trades + live)
    from app.engine.validate import validate
    db.set_state("engine_backtest", {"overall": overall, "setups": report, "days": days, "min_quality": min_quality,
                                     "validation": validate([t["r"] for t in trades]),
                                     "by_setup_validation": {s: validate([t["r"] for t in trades if t["setup"] == s])["verdict"]
                                                             for s in report},
                                     "n_trades": len(trades), "by_grade": {g: perf([t["r"] for t in trades if t["grade"] == g])
                                                                          for g in "ABC"}})
    db.set_state("model", model)
    db.set_state("backtest_trades", trades[-2000:])
    say("\nOverall:", overall)
    for s, v in report.items():
        say(f"  {s:26s} backtest {v['backtest']}  live {v['live']}" + ("  -> PAUSED" if v["paused"] else ""))
    say("Model:", {k: v for k, v in model.items() if k != "weights"})
    return overall

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", action="store_true", help="replay the live signal engine")
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--min-quality", type=int, default=config.MIN_QUALITY)
    ap.add_argument("--tf", default="D1", choices=list(HOLD))
    ap.add_argument("--cost", type=float, default=config.COST)
    a = ap.parse_args()
    if a.engine:
        run_engine(a.days, a.min_quality)
    else:
        from app.engine.backtester import run
        sym = db.q("SELECT symbol FROM candles LIMIT 1")[0]["symbol"]
        df = db.candles_df(sym, a.tf)
        df.index = df.index.tz_localize(None)
        run(df[["Open", "High", "Low", "Close"]], a.cost, HOLD[a.tf])
