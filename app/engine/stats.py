"""Performance from a list of trade results in R (risk units)."""
import numpy as np

def perf(rs):
    r = np.asarray([x for x in rs if x is not None], dtype=float)
    if len(r) == 0:
        return {"n": 0, "win_rate": None, "profit_factor": None, "expectancy": None, "total_r": 0.0, "max_dd": 0.0}
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    return {"n": int(len(r)), "win_rate": round(float((r > 0).mean() * 100), 1),
            "profit_factor": round(float(gains / losses), 2) if losses > 0 else None,
            "expectancy": round(float(r.mean()), 3), "total_r": round(float(r.sum()), 2), "max_dd": round(dd, 2)}
