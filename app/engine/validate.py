"""Robustness checks on a time-ordered list of trade results (R): in-sample vs out-of-sample,
walk-forward windows, Monte Carlo resampling of the trade order, and a pass/fail verdict."""
import numpy as np
from app.engine.stats import perf

RULES = {"is_pf": 1.20, "oos_pf": 1.10, "wf_windows": 6, "mc95_dd_r": 20.0, "min_trades": 60}

def _pf(r):
    g, l = r[r > 0].sum(), -r[r < 0].sum()
    return float(g / l) if l > 0 else (None if g == 0 else 99.0)

def validate(rs, windows=10, paths=500, seed=7):
    r = np.asarray([x for x in rs if x is not None], dtype=float)
    out = {"n": int(len(r)), "rules": RULES}
    if len(r) < 20:
        out["verdict"] = "not enough trades"
        return out
    cut = int(len(r) * 0.7)
    out["in_sample"], out["out_of_sample"] = perf(r[:cut].tolist()), perf(r[cut:].tolist())
    out["is_pf"], out["oos_pf"] = _pf(r[:cut]), _pf(r[cut:])
    chunks = np.array_split(r, windows)
    out["wf_positive"] = int(sum(c.sum() > 0 for c in chunks)); out["wf_total"] = windows
    rng = np.random.default_rng(seed)
    sims = rng.choice(r, size=(paths, len(r)), replace=True).cumsum(axis=1)
    dd = (np.maximum.accumulate(np.c_[np.zeros(paths), sims], axis=1) - np.c_[np.zeros(paths), sims]).max(axis=1)
    out["mc95_dd"] = round(float(np.percentile(dd, 95)), 2)
    step = max(1, len(r) // 60)
    idx = list(range(0, len(r), step)) + [len(r) - 1]
    out["fan"] = {"p5": [round(float(x), 2) for x in np.percentile(sims, 5, axis=0)[idx]],
                  "p50": [round(float(x), 2) for x in np.percentile(sims, 50, axis=0)[idx]],
                  "p95": [round(float(x), 2) for x in np.percentile(sims, 95, axis=0)[idx]],
                  "actual": [round(float(x), 2) for x in r.cumsum()[idx]],
                  "paths": [[round(float(x), 2) for x in sims[i][idx]] for i in range(0, min(paths, 40))],
                  "split": int(cut // step)}
    checks = {"in-sample PF >= 1.20": (out["is_pf"] or 0) >= RULES["is_pf"],
              "out-of-sample PF >= 1.10": (out["oos_pf"] or 0) >= RULES["oos_pf"],
              f"walk-forward >= {RULES['wf_windows']}/{windows} windows": out["wf_positive"] >= RULES["wf_windows"],
              "Monte Carlo 95% drawdown <= 20R": out["mc95_dd"] <= RULES["mc95_dd_r"],
              f"at least {RULES['min_trades']} trades": len(r) >= RULES["min_trades"]}
    out["checks"] = [{"rule": k, "ok": bool(v)} for k, v in checks.items()]
    out["verdict"] = "passes rules: paper trade next" if all(checks.values()) else "does not pass yet"
    return out
