"""Backtest harness for the Strategy Lab.

Rules (kept deliberately conservative):
  * signal at the close of bar i, entry at the OPEN of bar i+1 (no look-ahead)
  * one trade at a time per strategy; stop-loss and a fixed reward:risk target
  * if the stop and the target are both inside the same candle, the trade counts as a LOSS
  * a trade still open after `max_hold` bars is closed at that bar's close
  * every trade pays costs (spread + slippage, default $0.35 per ounce), measured in R
  * every strategy is run through dozens of scenarios (reward:risk, trend/session/volatility filters,
    stop floors, breakeven exits); the scenario is chosen on the FIRST 70% of the data only and the last 30%
    (never used for choosing) decides whether a strategy is approved
"""
import numpy as np

MAX_HOLD = {"M1": 120, "M5": 72, "M15": 48, "H1": 48, "H4": 30, "D1": 20}
RRS = (1.0, 1.5, 2.0, 3.0)
FILTERS = ("none", "trend", "session", "volatility")   # extra conditions a signal must meet
FLOORS = (0.5, 1.0)                                    # minimum stop distance in ATR
EXITS = ("fixed", "breakeven")                         # breakeven: stop moves to entry once +1R is reached
COST = 0.35
IS_SHARE = 0.7


def variants_for(tf):
    """Every scenario tested for one strategy on one timeframe (sessions filter only applies intraday)."""
    out = []
    for flt in FILTERS:
        if flt == "session" and tf in ("H4", "D1"):
            continue
        for fl in FLOORS:
            for ex in EXITS:
                for rr in RRS:
                    if ex == "breakeven" and rr <= 1.0:
                        continue                               # identical to the fixed 1R exit
                    out.append({"rr": rr, "filter": flt, "floor": fl, "exit": ex})
    return out


def apply_filter(f, sigs, flt):
    if flt == "none":
        return sigs
    if flt == "trend":                                         # trade only with the higher-timeframe trend
        if f.tf in ("H4", "D1"):
            e = f.ema(200); ok = lambda i, d: (f.c[i] - e[i]) * d > 0
        else:
            b = f.htf_trend("4h", 50); ok = lambda i, d: b[i] == d
    elif flt == "session":                                     # London + New York morning only (02-12 NY)
        w = f.in_window(2, 12); ok = lambda i, d: bool(w[i])
    elif flt == "volatility":                                  # only when volatility is above its recent normal
        a, a100 = f.atr(14), f.get("atr_med", lambda: __import__("pandas").Series(f.atr(14)).rolling(100).median().values)
        ok = lambda i, d: np.isfinite(a100[i]) and a[i] > a100[i]
    else:
        raise ValueError(flt)
    return [s for s in sigs if ok(s[0], s[1])]


def simulate(f, signals, rr, cost=COST, max_hold=None, floor=0.5, exit="fixed"):
    max_hold = max_hold or MAX_HOLD.get(f.tf, 48)
    a = f.atr(); out = []; busy_until = -1
    for i, d, stop in sorted(signals, key=lambda s: s[0]):
        if i <= busy_until or i + 1 >= f.n or not np.isfinite(stop):
            continue
        e = f.o[i + 1]
        risk = (e - stop) * d
        if risk <= 0 or risk > 8 * a[i]:
            continue                                           # gapped through the stop / absurd stop
        if risk < floor * a[i]:
            risk = floor * a[i]; stop = e - d * risk           # keep stops outside normal noise
        tp = e + d * rr * risk
        end = min(f.n, i + 1 + max_hold)
        hi, lo = f.h[i + 1:end], f.l[i + 1:end]
        hit_sl = np.nonzero(lo <= stop if d == 1 else hi >= stop)[0]
        hit_tp = np.nonzero(hi >= tp if d == 1 else lo <= tp)[0]
        NO = 10 ** 9
        ks = hit_sl[0] if len(hit_sl) else NO
        kt = hit_tp[0] if len(hit_tp) else NO
        stop_r = -1.0
        if exit == "breakeven" and rr > 1:
            one = e + d * risk
            h1 = np.nonzero(hi >= one if d == 1 else lo <= one)[0]
            k1 = h1[0] if len(h1) else NO
            if k1 < ks and k1 < kt:                            # +1R reached first: stop to entry from the next candle
                be = np.nonzero(lo[k1 + 1:] <= e if d == 1 else hi[k1 + 1:] >= e)[0]
                ks = k1 + 1 + be[0] if len(be) else NO
                stop_r = 0.0
        if ks == kt == NO:
            k = end - 1 - (i + 1); r = (f.c[end - 1] - e) * d / risk; why = "time"
        elif ks <= kt:
            k = ks; r = stop_r; why = "stop" if stop_r < 0 else "breakeven"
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


def evaluate(f, name, fn, scenarios=None):
    """Run one strategy on one timeframe across every scenario. The scenario is chosen on the first 70% of the
    data only (in-sample); the last 30% (out-of-sample, never used for choosing) decides the verdict."""
    try:
        base = fn(f)
    except Exception as e:                                     # a broken strategy must not stop the lab
        return {"strategy": name, "tf": f.tf, "error": f"{type(e).__name__}: {e}"}
    scenarios = scenarios or variants_for(f.tf)
    split_i = int(f.n * IS_SHARE)
    split_t = int(f.df.index[min(split_i, f.n - 1)].timestamp())
    filt = {}
    best = None; table = []
    for sc in scenarios:
        sigs = filt.setdefault(sc["filter"], apply_filter(f, base, sc["filter"]))
        tr = simulate(f, sigs, sc["rr"], floor=sc["floor"], exit=sc["exit"])
        ins = np.asarray([t["r"] for t in tr if t["i"] < split_i], float)
        score = ins.mean() if len(ins) >= 15 else -9.0
        table.append(round(float(score), 3) if score > -9 else None)
        if best is None or score > best[0]:
            best = (score, sc, tr)
    _, sc, tr = best
    rs = [t["r"] for t in tr]
    m_is = metrics([t["r"] for t in tr if t["i"] < split_i]); m_oos = metrics([t["r"] for t in tr if t["i"] >= split_i])
    folds = np.array_split(np.asarray(rs, float), 5) if len(rs) >= 10 else []
    pos_folds = int(sum(1 for x in folds if len(x) and x.mean() > 0))
    longs = [t["r"] for t in tr if t["dir"] == 1]; shorts = [t["r"] for t in tr if t["dir"] == -1]
    tested = [x for x in table if x is not None]
    res = {"strategy": name, "tf": f.tf, "rr": sc["rr"], "scenario": sc, "scenarios": len(scenarios),
           "scenarios_profitable_is": int(sum(1 for x in tested if x > 0)), "signals": len(base), "all": metrics(rs),
           "in_sample": m_is, "out_of_sample": m_oos, "folds_positive": pos_folds, "folds": len(folds),
           "mc_dd95": monte_carlo_dd(rs), "long": metrics(longs), "short": metrics(shorts), "split_t": split_t,
           "first": tr[0]["t"] if tr else None, "last": tr[-1]["t"] if tr else None,
           "regimes": regimes(f, tr)}
    res["verdict"], res["why"] = verdict(res)
    res["trades"] = tr
    return res


def regimes(f, tr):
    """How the chosen scenario did in trending vs ranging and calm vs volatile markets."""
    if not tr:
        return {}
    adx = f.adx(); a = f.atr(14)
    import pandas as pd
    med = pd.Series(a).rolling(100).median().values
    out = {}
    for key, test in (("trending", lambda i: adx[i] >= 25), ("ranging", lambda i: adx[i] < 20),
                      ("volatile", lambda i: np.isfinite(med[i]) and a[i] > med[i] * 1.2),
                      ("calm", lambda i: np.isfinite(med[i]) and a[i] < med[i] * 0.8)):
        rs = [t["r"] for t in tr if test(t["i"])]
        out[key] = {"n": len(rs), "exp": round(float(np.mean(rs)), 3) if rs else None}
    return out


def verdict(r):
    """Judged on the OUT-OF-SAMPLE trades: the scenario was picked from dozens on the first 70% of the data, so
    in-sample numbers are flattering by design. Thresholds were calibrated on random price data (no real edge)
    so that a full lab run approves essentially nothing there, while a genuine edge still passes."""
    a, i, o = r["all"], r["in_sample"], r["out_of_sample"]
    if a["n"] < 20 or o["n"] < 8:
        return "Not enough trades", f"only {a['n']} trades ({o['n']} on unseen data)"
    if not (i["exp"] or 0) > 0:
        return "Rejected", f"no scenario made money even on the data it was tuned on"
    if not (o["exp"] or 0) > 0:
        return "Rejected", f"best scenario made {i['exp']}R per trade in-sample but {o['exp']}R on unseen data"
    if (o["n"] >= 30 and (o["t"] or 0) >= 1.9 and (o["exp"] or 0) >= 0.08 and (o["pf"] or 0) >= 1.2
            and (i["t"] or 0) >= 2.5 and r["folds_positive"] >= 4):
        return "Approved", (f"profitable on unseen data ({o['exp']}R per trade, PF {o['pf']}, t-stat {o['t']} over "
                            f"{o['n']} trades) and {r['folds_positive']}/{r['folds']} periods positive")
    if (o["t"] or 0) >= 1.5:
        return "Promising", f"positive on unseen data (t-stat {o['t']}), not yet strong enough to rule out luck"
    return "Weak edge", f"slightly positive on unseen data (t-stat {o['t']}); could easily be luck"
