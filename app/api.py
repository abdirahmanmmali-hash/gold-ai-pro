"""JSON data functions for the website (no web framework needed)."""
import time
from app import config, db, notify
from app.engine.signals import daily_bias

def symbol():
    r = db.q("SELECT symbol FROM candles WHERE tf='M5' ORDER BY ts DESC LIMIT 1")
    return r[0]["symbol"] if r else config.SYMBOL

def health():
    now = int(time.time())
    last = {r["tf"]: r["ts"] for r in db.q("SELECT tf, max(ts) AS ts FROM candles GROUP BY tf")}
    hb = db.get_state("worker_heartbeat")
    cal = db.q("SELECT count(*) AS n, max(imported_at) AS imp FROM calendar_events")[0]
    m5 = last.get("M5")
    return {"now": now, "last_candle": last, "worker_alive": bool(hb) and now - hb < 180,
            "market_open": bool(m5) and now - m5 < db.fresh_limit_s(), "data_source": db.get_state("data_source", "none"),
            "last_error": db.get_state("last_error", ""),
            "calendar_events": cal["n"], "calendar_imported_at": cal["imp"],
            "channels": notify.configured(), "slots": config.SLOTS, "max_per_day": config.MAX_PER_DAY}

def price():
    m5 = db.candles_df(symbol(), "M5", 2)
    if m5.empty:
        return {"price": None}
    d1 = db.candles_df(symbol(), "D1", 400)
    tk = db.get_state("live_tick")
    live = bool(tk) and time.time() - tk["time"] < 120
    spread = tk.get("spread") if live else None
    px = tk["bid"] if live else float(m5.Close.iloc[-1])
    prev = float(d1.Close.iloc[-2]) if len(d1) > 1 else None
    return {"price": px, "time": tk["time"] if live else int(m5.index[-1].timestamp()), "live": live, "spread": spread,
            "ask": tk["ask"] if live else None, "change": (px - prev) if prev else None,
            "bias": daily_bias(d1) if len(d1) > 210 else "unknown"}

def candles(tf="M15", limit=300):
    tf = tf if tf in config.TIMEFRAMES else "M15"
    df = db.candles_df(symbol(), tf, min(int(limit), 3000))
    return [[int(t.timestamp()), o, h, l, c] for t, (o, h, l, c) in
            zip(df.index, df[["Open", "High", "Low", "Close"]].values.tolist())]

def signals(limit=60):
    rows = db.q("SELECT * FROM signals ORDER BY created_at DESC, id LIMIT %s", (min(int(limit), 300),))
    import json as _j
    for r in rows:
        try: r["confirmations"] = _j.loads(r.get("confirmations") or "[]")
        except ValueError: r["confirmations"] = []
    return rows

def stats():
    from app.engine.stats import perf
    rows = db.q("SELECT r FROM signals WHERE r IS NOT NULL ORDER BY closed_at")
    p = perf([x["r"] for x in rows])
    o = db.q("""SELECT coalesce(sum(CASE WHEN status='open' THEN 1 ELSE 0 END),0) AS open,
                coalesce(sum(CASE WHEN status='pending' THEN 1 ELSE 0 END),0) AS pending FROM signals""")[0]
    return {"closed": p["n"], "win": p["win_rate"] or 0, "tot_r": p["total_r"], "avg_r": p["expectancy"] or 0,
            "profit_factor": p["profit_factor"], "max_dd": p["max_dd"], **o}

def analysis():
    return db.get_state("analysis") or {}

def performance():
    import json as _j
    from app.engine.stats import perf
    rows = db.q("SELECT setup, grade, r FROM signals WHERE r IS NOT NULL AND setup IS NOT NULL")
    live = {"overall": perf([x["r"] for x in rows]),
            "by_setup": {s: perf([x["r"] for x in rows if x["setup"] == s]) for s in sorted({x["setup"] for x in rows})},
            "by_grade": {g: perf([x["r"] for x in rows if x["grade"] == g]) for g in "ABC"}}
    model = db.get_state("model") or {}
    return {"live": live, "backtest": db.get_state("engine_backtest") or {},
            "model": {k: v for k, v in model.items() if k != "weights"}}

def events(hours=24):
    now = int(time.time())
    return db.q("""SELECT ts, currency, importance, title, actual, forecast, previous FROM calendar_events
                   WHERE ts BETWEEN %s AND %s AND importance>=2 AND currency='USD' ORDER BY ts""",
                (now - 3 * 3600, now + int(hours) * 3600))

def test_alert():
    res = notify.send("Gold AI Pro test: alerts are working.", "Gold AI Pro test alert")
    return {"channels": res or "none configured"}

def dashboard_bundle(tf="M15"):
    """Everything the page needs in a single request."""
    return {"health": health(), "price": price(), "candles": candles(tf, 300), "signals": signals(),
            "stats": stats(), "events": events(168), "analysis": analysis(), "performance": performance(),
            "mtf": mtf_candles(), "risk": risk(), "strategies": strategies(), "agents": agents(), "lab": lab()}


def lab():
    """Strategy Lab summary for the dashboard (state/lab.json, written by python -m app.lab.run)."""
    import json
    from app.lab.live import LAB_FILE
    try:
        L = json.loads(LAB_FILE.read_text())
    except Exception:
        return None
    keep = ("strategy", "tf", "family", "desc", "rr", "verdict", "why", "folds_positive", "folds", "mc_dd95", "curve", "signals",
            "scenario", "scenarios", "scenarios_profitable_is", "regimes")
    res = []
    for r in L.get("results", []):
        if "error" in r:
            continue
        x = {k: r.get(k) for k in keep}
        x["all"] = r.get("all"); x["oos"] = r.get("out_of_sample")
        x["long"] = {k: (r.get("long") or {}).get(k) for k in ("n", "exp")}
        x["short"] = {k: (r.get("short") or {}).get(k) for k in ("n", "exp")}
        res.append(x)
    return {k: L.get(k) for k in ("generated", "source", "strategies", "tests", "combos", "data", "approved", "rules", "knowledge")} | {"results": res}


def mtf_candles():
    out = {}
    for tf, n in (("H4", 70), ("H1", 80), ("M15", 120), ("M5", 100)):
        out[tf] = candles(tf, n)
    return out

def risk():
    from datetime import datetime
    from app.worker import risk_status
    return risk_status(datetime.now().astimezone().strftime("%Y-%m-%d"))

def set_kill_switch(on):
    db.set_state("kill_switch", bool(on))
    return risk()

def strategies():
    from app.engine.setups import BLUEPRINTS
    bt = (db.get_state("engine_backtest") or {})
    rep, ver = bt.get("setups", {}), bt.get("by_setup_validation", {})
    return [{"name": k, "rules": v, "backtest": (rep.get(k) or {}).get("backtest"), "live": (rep.get(k) or {}).get("live"),
             "paused": bool((rep.get(k) or {}).get("paused")), "verdict": ver.get(k)} for k, v in BLUEPRINTS.items()]

def agents():
    """The trading desk: each engine component as an agent with its latest finding."""
    a = analysis() or {}
    h = health(); bt = db.get_state("engine_backtest") or {}; rk = risk()
    cand = a.get("candidate") or {}
    tf = a.get("timeframes") or {}
    news = a.get("news") or {}
    up = [t for t, v in tf.items() if v.get("trend") == "up"]; dn = [t for t, v in tf.items() if v.get("trend") == "down"]
    ev = (a.get("events_m15") or [])[-1:] or [None]
    sw = [s for k in ("M5", "M15") for s in (a.get("sweeps") or {}).get(k, [])]
    mac = a.get("macro") or {}
    live = db.q("SELECT count(*) AS n FROM signals WHERE status IN ('pending','open')")[0]["n"]
    val = (bt.get("validation") or {})
    return [
        {"id": "scanner", "name": "Scanner", "role": "Scans XAUUSD every 5 minutes", "ok": h["worker_alive"],
         "says": f"{a.get('regime', 'waiting')} market" + (f" · {a.get('vol_state')} volatility" if a.get("vol_state") else "")},
        {"id": "analyst", "name": "Analyst", "role": "Multi-timeframe trend M1 to H4", "ok": bool(tf),
         "says": (f"up on {', '.join(up)}" if up else "") + (" · " if up and dn else "") + (f"down on {', '.join(dn)}" if dn else "") or "waiting"},
        {"id": "structure", "name": "Structure", "role": "Swings, BOS and CHoCH", "ok": ev[0] is not None,
         "says": f"M15 {ev[0]['kind']} {ev[0]['dir']} at {ev[0]['level']:.2f}" if ev[0] else "no break yet"},
        {"id": "liquidity", "name": "Liquidity", "role": "Pools, PDH/PDL, Asian range, sweeps", "ok": True,
         "says": (f"sweep {sw[-1]['dir']} at {sw[-1]['level']:.2f}" if sw else f"{len(a.get('pools') or [])} levels mapped")},
        {"id": "macro", "name": "Macro", "role": "Dollar index and US yields", "ok": "DXY" in mac,
         "says": f"{mac.get('gold_bias', 'neutral')} for gold" if mac else "waiting for data"},
        {"id": "news", "name": "News", "role": "CPI, NFP, FOMC and the calendar", "ok": True,
         "says": ("PAUSE: " + ", ".join(news.get("near") or [])) if news.get("blocked") else
                 (f"next: {news['upcoming'][0]['title']}" if news.get("upcoming") else "no high-impact event soon")},
        {"id": "entry", "name": "Entry", "role": "Builds and scores setups", "ok": True,
         "says": f"{cand['setup']} {cand['side']} · quality {cand['quality']}" if cand else "no setup right now"},
        {"id": "exit", "name": "Exit", "role": "Tracks TP1-TP3 and stops", "ok": True, "says": f"{live} signal(s) being tracked"},
        {"id": "risk", "name": "Risk", "role": "Daily loss limit, exposure, kill switch", "ok": not rk["halted"],
         "says": rk["why"] or f"clear · today {rk['day_r']:+.2f}R"},
        {"id": "budget", "name": "Budget", "role": "Position sizing", "ok": True,
         "says": f"{rk['risk_pct']}% of {rk['account']:,.0f} per trade"},
        {"id": "timemachine", "name": "Time Machine", "role": "Backtest, walk-forward, Monte Carlo", "ok": bool(val.get("n")),
         "says": (f"{val.get('verdict')} · {val.get('n')} trades" if val.get("n") else "runs daily on your data")},
        {"id": "alerts", "name": "Alerts", "role": "Telegram, email, phone", "ok": bool(h["channels"]),
         "says": ", ".join(h["channels"]) or "no channel set"},
        {"id": "broker", "name": "Data desk", "role": "Market data feed (read-only)", "ok": h["market_open"],
         "says": f"{h['data_source']} · {'market open' if h['market_open'] else 'market closed'}"},
    ]
