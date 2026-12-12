"""
Gold strategy tester: 666 strategy/exit combos, walk-forward validated.
Run via: python -m app.backtest --tf D1
Outputs: results_all.csv (every config), robust.csv (configs that held up out-of-sample)
"""
import sys, itertools, argparse
import numpy as np
import pandas as pd
from app.engine.indicators import ema, rsi, atr, macd_hist


# ---------- strategy library (each returns +1 / -1 / 0 entry events) ----------
def ev(long_c, short_c, long_only=False):
    l = long_c & ~long_c.shift(1, fill_value=False)
    s = short_c & ~short_c.shift(1, fill_value=False)
    out = l.astype(int) - (0 if long_only else 1) * s.astype(int)
    return out.values

def build_signals(df):
    c, h, l = df.Close, df.High, df.Low
    e200 = ema(c, 200)
    S = {}
    for lo_only in (False, True):
        tag = "L" if lo_only else "LS"
        for f, s in [(5, 20), (10, 30), (12, 26), (20, 50), (50, 200)]:
            S[f"ema_cross_{f}_{s}_{tag}"] = ev(ema(c, f) > ema(c, s), ema(c, f) < ema(c, s), lo_only)
        for p, lo in itertools.product((7, 14), (20, 25, 30, 35)):
            r = rsi(c, p)
            S[f"rsi_rev_{p}_{lo}_{tag}"] = ev(r < lo, r > 100 - lo, lo_only)
        for n in (10, 20, 40, 55):
            up, dn = h.shift(1).rolling(n).max(), l.shift(1).rolling(n).min()
            S[f"donchian_{n}_{tag}"] = ev(c > up, c < dn, lo_only)
            S[f"donchian_{n}_trend_{tag}"] = ev((c > up) & (c > e200), (c < dn) & (c < e200), lo_only)
        for n, k in itertools.product((20, 50), (2.0, 2.5)):
            m, sd = c.rolling(n).mean(), c.rolling(n).std()
            S[f"boll_rev_{n}_{k}_{tag}"] = ev(c < m - k * sd, c > m + k * sd, lo_only)
            S[f"boll_brk_{n}_{k}_{tag}"] = ev(c > m + k * sd, c < m - k * sd, lo_only)
        mh = macd_hist(c)
        S[f"macd_{tag}"] = ev(mh > 0, mh < 0, lo_only)
        S[f"macd_trend_{tag}"] = ev((mh > 0) & (c > e200), (mh < 0) & (c < e200), lo_only)
        for n in (10, 20, 60):
            roc = c.pct_change(n)
            S[f"roc_{n}_{tag}"] = ev(roc > 0, roc < 0, lo_only)
        for t in (30, 40, 45):
            r = rsi(c, 14)
            S[f"pullback_{t}_{tag}"] = ev((c > e200) & (r < t), (c < e200) & (r > 100 - t), lo_only)
    return S


# ---------- simulator (entry next open, SL checked before TP = conservative) ----------
def simulate(o, h, l, c, a, sig, sl_m, rr, max_hold, cost):
    n, i, out = len(c), 0, []
    while i < n - 2:
        s = sig[i]
        if s == 0 or np.isnan(a[i]) or a[i] == 0:
            i += 1
            continue
        entry, risk = o[i + 1], sl_m * a[i]
        sl, tp = entry - s * risk, entry + s * risk * rr
        end, px = min(i + max_hold, n - 1), None
        for j in range(i + 1, end + 1):
            if s == 1:
                if l[j] <= sl: px = min(sl, o[j]); break
                if h[j] >= tp: px = tp; break
            else:
                if h[j] >= sl: px = max(sl, o[j]); break
                if l[j] <= tp: px = tp; break
        else:
            j, px = end, c[end]
        out.append((i + 1, (s * (px - entry) - cost) / risk))
        i = j + 1
    return out


def stats(r):
    r = np.asarray(r)
    if len(r) == 0:
        return dict(n=0, win=0, avgR=0, pf=0, totR=0, maxDD=0)
    w, ls = r[r > 0].sum(), -r[r < 0].sum()
    eq = np.cumsum(r)
    return dict(n=len(r), win=round((r > 0).mean() * 100, 1), avgR=round(r.mean(), 3),
                pf=round(w / ls, 2) if ls > 0 else 9.99, totR=round(r.sum(), 1),
                maxDD=round((np.maximum.accumulate(eq) - eq).max(), 1))


# ---------- main ----------
def run(df, cost, max_hold, train_y=3, test_y=1, min_trades=25):
    o, h, l, c = (df[k].values for k in ("Open", "High", "Low", "Close"))
    a = atr(df).values
    dates = df.index
    sigs = build_signals(df)
    SL, RR = (1.0, 1.5, 2.0), (1.5, 2.0, 3.0)

    trades, rows = {}, []
    for (name, sg), sl_m, rr in itertools.product(sigs.items(), SL, RR):
        t = simulate(o, h, l, c, a, sg, sl_m, rr, max_hold, cost)
        key = (name, sl_m, rr)
        trades[key] = (np.array([dates[i] for i, _ in t], dtype="datetime64[ns]"), np.array([x for _, x in t], dtype=float))
        rows.append(dict(strategy=name, sl_atr=sl_m, rr=rr, **stats(trades[key][1])))
    allres = pd.DataFrame(rows)
    print(f"Tested {len(allres)} strategy/exit combinations on {len(df)} bars "
          f"({dates[0].date()} to {dates[-1].date()})")
    print(f"Average expectancy across ALL combos: {allres.avgR.mean():.3f}R "
          f"| profitable in-sample: {(allres.avgR > 0).mean() * 100:.0f}% (luck inflates this)")

    # walk-forward: pick best on train window, trade it blind on the next window
    start, end = dates[0], dates[-1]
    oos_r, oos_log, wins = [], [], {}
    t0 = start
    while True:
        t1 = t0 + pd.DateOffset(years=train_y)
        t2 = t1 + pd.DateOffset(years=test_y)
        if t1 >= end: break
        best, best_score = None, -1e9
        for key, (d, r) in trades.items():
            m = (d >= np.datetime64(t0)) & (d < np.datetime64(t1))
            if m.sum() < min_trades: continue
            st = stats(r[m])
            score = st["avgR"] * np.sqrt(st["n"])        # rewards edge AND sample size
            if score > best_score: best, best_score = key, score
        if best:
            d, r = trades[best]
            m = (d >= np.datetime64(t1)) & (d < np.datetime64(t2))
            oos_r += list(r[m])
            oos_log.append(dict(test_window=f"{t1.date()} to {min(t2, end).date()}",
                                chosen=f"{best[0]} sl{best[1]} rr{best[2]}", **stats(r[m])))
            for key, (dd, rr_) in trades.items():
                mm = (dd >= np.datetime64(t1)) & (dd < np.datetime64(t2))
                wins.setdefault(key, []).append(rr_[mm].sum() if mm.any() else 0.0)
        t0 = t0 + pd.DateOffset(years=test_y)

    print("\n=== WALK-FORWARD (out-of-sample only: this is the honest number) ===")
    print(pd.DataFrame(oos_log).to_string(index=False))
    print("\nCombined OOS:", stats(oos_r))

    # robust: positive in most test windows AND in the full sample
    rob = []
    for key, v in wins.items():
        pos = np.mean(np.array(v) > 0)
        full = stats(trades[key][1])
        r_all = trades[key][1]
        tstat = r_all.mean() / (r_all.std() / np.sqrt(len(r_all))) if len(r_all) > 2 and r_all.std() > 0 else 0
        # t>=3 guards against picking lucky winners out of hundreds of tries
        if pos >= 0.7 and full["avgR"] > 0.05 and full["n"] >= 100 and full["pf"] >= 1.2 and tstat >= 3:
            rob.append(dict(strategy=key[0], sl_atr=key[1], rr=key[2],
                            pct_windows_positive=round(pos * 100), t_stat=round(tstat, 1), **full))
    rob = pd.DataFrame(rob)
    if len(rob):
        rob = rob.sort_values(["pct_windows_positive", "avgR"], ascending=False)
        print(f"\n=== ROBUST CANDIDATES ({len(rob)}) ===")
        print(rob.head(15).to_string(index=False))
    else:
        print("\nNo robust candidates: no tested rule held up out-of-sample. "
              "Do NOT trade these as-is.")
    allres.sort_values("avgR", ascending=False).to_csv("results_all.csv", index=False)
    rob.to_csv("robust.csv", index=False)


