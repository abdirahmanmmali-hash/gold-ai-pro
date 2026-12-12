"""Backtest harness for the Strategy Lab.

Rules (kept deliberately conservative):
  * signal at the close of bar i, entry at the OPEN of bar i+1 (no look-ahead)
  * one trade at a time per strategy; stop-loss and a fixed reward:risk target
  * if the stop and the target are both inside the same candle, the trade counts as a LOSS
  * a trade still open after `max_hold` bars is closed at that bar's close
  * every trade pays costs (spread + slippage, default $0.35 per ounce), measured in R
  * the reward:risk variant is chosen on the FIRST 70% of the data only; the last 30% is the
    out-of-sample test that decides whether a strategy is approved
"""
import numpy as np

MAX_HOLD = {"M1": 120, "M5": 72, "M15": 48, "H1": 48, "H4": 30, "D1": 20}
RRS = (1.0, 1.5, 2.0, 3.0)
COST = 0.35
IS_SHARE = 0.7


def simulate(f, signals, rr, cost=COST, max_hold=None):
    max_hold = max_hold or MAX_HOLD.get(f.tf, 48)
    a = f.atr(); out = []; busy_until = -1
    for i, d, stop in sorted(signals, key=lambda s: s[0]):
        if i <= busy_until or i + 1 >= f.n or not np.isfinite(stop):
            continue
        e = f.o[i + 1]
        risk = (e - stop) * d
        if risk <= 0 or risk > 8 * a[i]:
            continue                                           # gapped through the stop / absurd stop
        if risk < 0.5 * a[i]:
            risk = 0.5 * a[i]; stop = e - d * risk             # keep stops outside normal noise
        tp = e + d * rr * risk
        end = min(f.n, i + 1 + max_hold)
        hi, lo = f.h[i + 1:end], f.l[i + 1:end]
        hit_sl = np.nonzero(lo <= stop if d == 1 else hi >= stop)[0]
        hit_tp = np.nonzero(hi >= tp if d == 1 else lo <= tp)[0]
        ks = hit_sl[0] if len(hit_sl) else 10 ** 9
        kt = hit_tp[0] if len(hit_tp) else 10 ** 9
        if ks == kt == 10 ** 9:
            k = end - 1 - (i + 1); r = (f.c[end - 1] - e) * d / risk; why = "time"
        elif ks <= kt:
            k = ks; r = -1.0; why = "stop"
        else:
            k = kt; r = rr; why = "target"
        r -= cost / risk
        busy_until = i + 1 + k
        out.append({"i": int(i), "t": int(f.df.index[i + 1].timestamp()), "dir": int(d), "r": round(float(r), 3),
                    "exit": why, "bars": int(k + 1)})
    return out


def metrics(rs):
    rs = np.asarray(rs, float)
    n = len(rs)
    if n == 0:
        return {"n": 0, "win_rate": None, "pf": None, "exp": None, "total": 0.0, "max_dd": 0.0}
    w, l = rs[rs > 0], rs[rs <= 0]
    eq = np.cumsum(rs); dd = float(np.max(np.maximum.accumulate(np.concatenate([[0], eq]))[1:] - eq)) if n else 0.0
    return {"n": int(n), "win_rate": round(100 * len(w) / n, 1),
            "pf": round(float(w.sum() / -l.sum()), 2) if l.sum() < 0 else (99.0 if len(w) else None),
            "exp": round(float(rs.mean()), 3), "total": round(float(rs.sum()), 1), "max_dd": round(dd, 1),
            "t": round(float(rs.mean() / rs.std(ddof=1) * np.sqrt(n)), 2) if n > 2 and rs.std() > 0 else 0.0}


def monte_carlo_dd(rs, paths=500, seed=7):
    rs = np.asarray(rs, float)
    if len(rs) < 10:
        return None
    rng = np.random.default_rng(seed)
    s = rng.choice(rs, size=(paths, len(rs)), replace=True).cumsum(axis=1)
    peak = np.maximum.accumulate(np.concatenate([np.zeros((paths, 1)), s], axis=1), axis=1)[:, 1:]
    return round(float(np.percentile((peak - s).max(axis=1), 95)), 1)


def evaluate(f, name, fn, rrs=RRS):
    """Run one strategy on one timeframe. Returns a result dict (best reward:risk chosen in-sample)."""
    try:
        sigs = fn(f)
    except Exception as e:                                     # a broken strategy must not stop the lab
        return {"strategy": name, "tf": f.tf, "error": f"{type(e).__name__}: {e}"}
    split_i = int(f.n * IS_SHARE)
    split_t = int(f.df.index[min(split_i, f.n - 1)].timestamp())
    variants = []
    for rr in rrs:
        tr = simulate(f, sigs, rr)
        ins = [t["r"] for t in tr if t["i"] < split_i]
        oos = [t["r"] for t in tr if t["i"] >= split_i]
        variants.append((rr, tr, metrics(ins), metrics(oos)))
    ok = [v for v in variants if v[2]["n"] >= 10]
    rr, tr, m_is, m_oos = max(ok or variants, key=lambda v: (v[2]["exp"] if v[2]["exp"] is not None else -9))
    rs = [t["r"] for t in tr]
    folds = np.array_split(np.asarray(rs, float), 5) if len(rs) >= 10 else []
    pos_folds = int(sum(1 for x in folds if len(x) and x.mean() > 0))
    longs = [t["r"] for t in tr if t["dir"] == 1]; shorts = [t["r"] for t in tr if t["dir"] == -1]
    res = {"strategy": name, "tf": f.tf, "rr": rr, "signals": len(sigs), "all": metrics(rs),
           "in_sample": m_is, "out_of_sample": m_oos, "folds_positive": pos_folds, "folds": len(folds),
           "mc_dd95": monte_carlo_dd(rs), "long": metrics(longs), "short": metrics(shorts), "split_t": split_t,
           "first": tr[0]["t"] if tr else None, "last": tr[-1]["t"] if tr else None,
           "rr_table": [{"rr": v[0], "is_exp": v[2]["exp"], "oos_exp": v[3]["exp"], "n": v[2]["n"] + v[3]["n"]}
                        for v in variants]}
    res["verdict"], res["why"] = verdict(res)
    res["trades"] = tr
    return res


def verdict(r):
    a, i, o = r["all"], r["in_sample"], r["out_of_sample"]
    if a["n"] < 20:
        return "Not enough trades", f"only {a['n']} trades in the test period"
    if not (i["exp"] or 0) > 0:
        return "Rejected", f"loses money even on the data it was tuned on ({i['exp']}R per trade)"
    if not (o["exp"] or 0) > 0:
        return "Rejected", f"made {i['exp']}R per trade in-sample but {o['exp']}R on unseen data"
    # The lab runs ~150 tests, so a few will look good by pure luck. Approval needs a t-statistic of 3.3+ on all
    # trades (roughly a 1-in-2000 fluke), a clear profit on the unseen data, and most periods positive.
    if (a["n"] >= 60 and o["n"] >= 20 and (a["t"] or 0) >= 3.3 and (o["exp"] or 0) >= 0.05 and (o["pf"] or 0) >= 1.1
            and r["folds_positive"] >= 4):
        return "Approved", (f"profitable in-sample ({i['exp']}R) and on unseen data ({o['exp']}R, PF {o['pf']}), "
                            f"t-stat {a['t']}, {r['folds_positive']}/{r['folds']} periods positive")
    if (a["t"] or 0) >= 2.0:
        return "Promising", f"positive in and out of sample (t-stat {a['t']}), not yet strong enough to rule out luck"
    return "Weak edge", f"slightly positive (t-stat {a['t']}); could easily be luck"
