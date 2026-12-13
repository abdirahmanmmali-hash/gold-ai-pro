"""Learning from measured results.
1. Setup filter: a setup with negative expectancy over enough trades (live + backtest) is paused.
2. Model: logistic regression on the confirmation checklist -> estimated chance of a positive result.
   Used only when it beats the plain base rate on a later, unseen slice of the data, and always
   shown as an estimate, separate from the quality score."""
import numpy as np
from app.engine.setups import WEIGHTS
from app.engine.stats import perf

FEATURES = list(WEIGHTS) + ["quality"]
SETUPS = ["SMC pullback", "Liquidity sweep reversal", "Breakout retest", "Range reversion", "London breakout"]

def vec(sig):
    conf = {c["name"]: c["ok"] for c in sig.get("confirmations") or []}
    x = [1.0 if conf.get(k) else 0.0 for k in WEIGHTS] + [float(sig.get("quality") or 0) / 100]
    x += [1.0 if sig.get("setup") == s else 0.0 for s in SETUPS] + [1.0 if sig.get("side") == "BUY" else 0.0]
    return np.array(x)

def _fit(X, y, l2=10.0, iters=600, lr=0.3):
    X1 = np.c_[np.ones(len(X)), X]; w = np.zeros(X1.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X1 @ w))
        g = X1.T @ (p - y) / len(y) + l2 * np.r_[0, w[1:]] / len(y)
        w -= lr * g
    return w

def _logloss(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))

def train(trades, min_n=150):
    """trades: dicts with confirmations, quality, setup, side and r, in time order."""
    rows = [t for t in trades if t.get("r") is not None and t.get("confirmations")]
    if len(rows) < min_n:
        return {"status": "not enough data", "n": len(rows), "needed": min_n}
    X = np.array([vec(t) for t in rows]); y = np.array([1.0 if t["r"] > 0 else 0.0 for t in rows])
    cut = int(len(rows) * 0.7)
    w = _fit(X[:cut], y[:cut])
    p_test = 1 / (1 + np.exp(-np.c_[np.ones(len(X) - cut), X[cut:]] @ w))
    base = np.full(len(y) - cut, y[:cut].mean())
    ll_m, ll_b = _logloss(p_test, y[cut:]), _logloss(base, y[cut:])
    if ll_m >= ll_b * 0.985:                                        # must beat the base rate clearly
        return {"status": "no edge over base rate", "n": len(rows), "logloss_model": round(ll_m, 4),
                "logloss_base": round(ll_b, 4)}
    w = _fit(X, y)                                                  # refit on everything for live use
    return {"status": "active", "n": len(rows), "weights": w.tolist(), "logloss_model": round(ll_m, 4),
            "logloss_base": round(ll_b, 4), "base_rate": round(float(y.mean()), 3)}

def predict(model, sig):
    if not model or model.get("status") != "active":
        return None
    w = np.array(model["weights"]); x = np.r_[1.0, vec(sig)]
    if len(x) != len(w):
        return None
    return round(float(1 / (1 + np.exp(-x @ w))), 3)

def setup_report(live, backtest, min_n=30, floor=-0.05, drift_n=15, drift_gap=0.4):
    """Per setup: measured stats and whether it is paused.
    Paused when (a) live + backtest expectancy is negative over enough trades, or (b) the setup is losing LIVE
    and doing clearly worse than its backtest promised (the market changed or the backtest was too kind)."""
    out = {}
    names = list(SETUPS) + sorted({t.get("setup") for t in live if t.get("setup") and t.get("setup") not in SETUPS})
    for s in names:
        lv = [t["r"] for t in live if t.get("setup") == s]
        bt = [t["r"] for t in backtest if t.get("setup") == s]
        both, pl, pb = perf(lv + bt), perf(lv), perf(bt)
        neg = both["n"] >= min_n and (both["expectancy"] or 0) < floor
        drift = (pl["n"] >= drift_n and (pl["expectancy"] or 0) < 0
                 and pb["n"] >= drift_n and (pb["expectancy"] or 0) - (pl["expectancy"] or 0) > drift_gap)
        out[s] = {"live": pl, "backtest": pb, "paused": neg or drift,
                  "why": ("negative expectancy" if neg else "live results far below backtest" if drift else "")}
    return out
