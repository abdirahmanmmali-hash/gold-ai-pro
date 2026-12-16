"""Background loop: collect market data, analyse M1-H4 + SMC + macro + news, create filtered signals
(3 scheduled checks + intraday opportunities, max per day), track them on real candles, alert, and learn
from measured results."""
import json, threading, time, traceback
from datetime import datetime, timezone
import pandas as pd
from app import config, db, notify
from app.calendar_import import import_calendar
from app import news_feed
from app.collector import collect_once, collect_macro
from app.engine.analysis import analyze, summary
from app.engine.setups import candidates as make_candidates
from app.engine.learn import predict, setup_report
from app.engine.stats import perf
from app.engine.tracker import track, _result
from app.readers import make_reader

COLS = ["id", "day", "created_at", "name", "setup", "side", "order_type", "source", "timeframe",
        "entry", "entry_low", "entry_high", "sl", "tp", "tp1", "tp2", "tp3", "rr", "lots", "confidence",
        "quality", "grade", "confirmations", "regime", "why", "trend", "invalidation", "invalid_level",
        "expires_at", "measured", "model_prob", "status", "tp_hit", "filled_at", "closed_at", "r", "notified"]
TS_COLS = ("created_at", "filled_at", "closed_at")
LIVE = ("pending", "open")
KEEP = {"M1": 300, "M5": 600, "M15": 600, "H1": 600, "H4": 400, "D1": 300}

def save(s):
    row = dict(s)
    if isinstance(row.get("confirmations"), (list, dict)):
        row["confirmations"] = json.dumps(row["confirmations"])
    ph = ",".join(["%s"] * len(COLS))
    upd = ",".join(f"{c}=EXCLUDED.{c}" for c in COLS[1:])
    db.q(f"INSERT INTO signals ({','.join(COLS)}) VALUES ({ph}) ON CONFLICT (id) DO UPDATE SET {upd}",
         [row.get(c) for c in COLS])

def thaw(s):
    for k in TS_COLS:
        s[k] = pd.Timestamp(s[k], unit="s", tz="UTC") if s[k] else None
    return s

def freeze(s):
    for k in TS_COLS:
        if s[k] is not None:
            s[k] = int(pd.Timestamp(s[k]).timestamp())
    return s

# ---------- market state ----------
def market_open(symbol, now_ts):
    r = db.q("SELECT max(ts) AS t FROM candles WHERE symbol=%s AND tf='M5'", (symbol,))
    return bool(r and r[0]["t"]) and now_ts - r[0]["t"] < db.fresh_limit_s()

def load_frames(symbol):
    fr = {tf: db.candles_df(symbol, tf, n) for tf, n in KEEP.items()}
    if any(len(fr[tf]) < 210 for tf in ("M5", "M15", "H1", "H4")):
        print("[signals] not enough history yet (need about 210 candles on M5, M15, H1 and H4)")
        return None
    return fr

def load_events(now_ts):
    return db.q("""SELECT ts, title, currency, importance, actual, forecast FROM calendar_events
                   WHERE ts BETWEEN %s AND %s""", (now_ts - 6 * 3600, now_ts + 24 * 3600))

def current_analysis(symbol, now_ts):
    fr = load_frames(symbol)
    if fr is None:
        return None, None
    macro = {k: db.candles_df(k, "H1", 200) for k in config.MACRO}
    tick = db.get_state("live_tick")
    tick = tick if tick and now_ts - tick.get("time", 0) < 120 else None
    a = analyze(fr, macro=macro, events=load_events(now_ts), now_ts=now_ts, tick=tick,
                max_spread=config.MAX_SPREAD, block_min=config.NEWS_BLOCK_MIN)
    if a is not None:
        a["cot"] = db.get_state("cot")
    return a, fr

def publish_analysis(a, candidate=None):
    """Compact snapshot for the dashboard."""
    v = a["views"]
    db.set_state("analysis", {
        "sessions": a.get("sessions"), "location": a.get("location"), "displacement": a.get("displacement"),
        "swings_m15": a.get("swings_m15"), "events_m15": a.get("events_m15"), "price": a["price"],
        "candidate": ({k: candidate[k] for k in ("setup", "side", "quality", "grade", "confirmations", "entry_low", "entry_high",
                                                 "sl", "tp1", "tp2", "tp3", "timeframe", "why")} if candidate else None),
        "time": a["now"], "regime": a["regime"], "regime_why": a["regime_why"], "summary": summary(a),
        "timeframes": {tf: {k: (round(x, 2) if isinstance(x, float) else x) for k, x in d.items()} for tf, d in v.items()},
        "mtf_up": round(a["mtf_up"], 2), "mtf_down": round(a["mtf_down"], 2), "vwap": round(a["vwap"], 2),
        "atr_pct": round(a["atr_pct"]), "vol_state": a["vol_state"], "spread": a["spread"],
        "zones": sorted(a["zones"], key=lambda z: abs((z["top"] + z["bottom"]) / 2 - a["price"]))[:8],
        "pools": a["pools"][:6], "sweeps": a["sweeps"], "macro": a["macro"], "news": a["news"],
        "poor_conditions": a["poor_conditions"]})

# ---------- learning state ----------
def live_trades():
    rows = db.q("SELECT setup, side, quality, confirmations, r FROM signals WHERE r IS NOT NULL AND setup IS NOT NULL")
    for r in rows:
        try: r["confirmations"] = json.loads(r["confirmations"] or "[]")
        except ValueError: r["confirmations"] = []
    return rows

def measured_text(setup, report):
    rep = (report or {}).get(setup) or {}
    parts = []
    for label in ("live", "backtest"):
        p = rep.get(label) or {}
        if p.get("n"):
            parts.append(f"{label}: {p['win_rate']:.0f}% wins, {p['expectancy']:+.2f}R avg over {p['n']}")
    return "; ".join(parts) if parts else "not enough measured trades yet"

# ---------- creating signals ----------
def today_count(day):
    return db.q("SELECT count(*) AS n FROM signals WHERE day=%s AND side!='NONE'", (day,))[0]["n"]

def is_duplicate(s, day, tol):
    ex = db.q("""SELECT side, entry FROM signals WHERE side!='NONE'
                 AND (day=%s OR status IN ('pending','open'))""", (day,))
    return any(e["side"] == s["side"] and abs(e["entry"] - s["entry"]) <= tol for e in ex)

def slot_status(now_local, slot, wait_min=None):
    wait_min = config.SLOT_WAIT_MIN if wait_min is None else wait_min
    h, m = map(int, slot.split(":"))
    start = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
    if now_local < start: return "future"
    return "expired" if (now_local - start).total_seconds() > wait_min * 60 else "due"

def day_end(now_local):
    h, m = map(int, config.DAY_END.split(":"))
    return now_local.replace(hour=h, minute=m, second=0, microsecond=0)


def risk_status(day, now_local=None):
    """Account protection. Day-trading rules: daily loss limit, daily profit target, losing streak,
    give-back protection after a good start, and no new trades close to the end of the day."""
    closed = db.q("SELECT r, closed_at, created_at FROM signals WHERE day=%s AND r IS NOT NULL", (day,))
    closed = sorted(closed, key=lambda x: x.get("closed_at") or x.get("created_at") or 0)
    day_r = round(sum(x["r"] for x in closed), 2)
    eq, peak, streak = 0.0, 0.0, 0
    for x in closed:
        eq += x["r"]; peak = max(peak, eq)
        streak = streak + 1 if x["r"] < 0 else 0
    live = db.q("SELECT count(*) AS n FROM signals WHERE status IN ('pending','open')")[0]["n"]
    kill = bool(db.get_state("kill_switch", False))
    late = False
    if config.DAY_TRADING and now_local is not None:
        late = (day_end(now_local) - now_local).total_seconds() < config.NO_NEW_MIN * 60
    checks = [
        (kill, "kill switch on"),
        (day_r <= -config.DAILY_LOSS_R, f"daily loss limit reached ({day_r:+}R): protecting the account, back tomorrow"),
        (config.DAY_TRADING and day_r >= config.DAILY_TARGET_R, f"daily profit target reached ({day_r:+}R): done for the day"),
        (config.DAY_TRADING and streak >= config.MAX_CONSEC_LOSSES, f"{streak} losses in a row: stopping for the day"),
        (config.DAY_TRADING and peak >= 2 and peak - day_r >= config.GIVEBACK_R,
         f"gave back {peak - day_r:.1f}R from today's best ({peak:+.1f}R): locking in the rest"),
        (late, f"too close to the end of the trading day ({config.DAY_END})"),
        (live >= config.MAX_OPEN, f"{live} signals already open or waiting (max {config.MAX_OPEN})"),
    ]
    why = next((w for c, w in checks if c), "")
    return {"kill_switch": kill, "day_r": day_r, "daily_limit_r": -config.DAILY_LOSS_R, "open": live,
            "max_open": config.MAX_OPEN, "halted": bool(why), "why": why, "account": config.ACCOUNT,
            "risk_pct": config.RISK_PCT, "day_trading": config.DAY_TRADING, "target_r": config.DAILY_TARGET_R,
            "day_end": config.DAY_END, "peak_r": round(peak, 2), "loss_streak": streak, "trades_closed": len(closed)}

def best_signal(symbol, now_local, min_quality):
    """Returns (signal or None, reason_text)."""
    now_ts, day = int(now_local.timestamp()), now_local.strftime("%Y-%m-%d")
    a, fr = current_analysis(symbol, now_ts)
    if a is None:
        return None, "not enough history yet"
    from app.inbox import account
    cands_all = make_candidates(a, fr, account(), config.RISK_PCT)
    publish_analysis(a, max(cands_all, key=lambda c: c["quality"]) if cands_all else None)
    rs = risk_status(day, now_local)
    if rs["halted"]:
        return None, "risk control: " + rs["why"]
    if a["poor_conditions"]:
        return None, "poor conditions: " + "; ".join(a["poor_conditions"])
    report = setup_report(live_trades(), db.get_state("backtest_trades", []) or [])
    model = db.get_state("model")
    tol = 0.5 * a["views"]["H1"]["atr"]
    cands = []
    for c in cands_all:
        if report.get(c["setup"], {}).get("paused"):
            continue                                               # measured negative: learning filter
        if c["quality"] < min_quality or is_duplicate(c, day, tol):
            continue
        c["measured"] = measured_text(c["setup"], report)
        c["model_prob"] = predict(model, c)
        c["trend"] = summary(a)
        cands.append(c)
    if not cands:
        return None, f"no setup scored {min_quality}+ ({a['regime']} market)"
    return max(cands, key=lambda c: c["quality"]), ""

def _acct():
    from app.inbox import account
    return account()


def fmt_alert(r, label):
    from app.messages import signal_text
    return signal_text(r, label)

def publish(s, source, now_local):
    day, now_ts = now_local.strftime("%Y-%m-%d"), int(now_local.timestamp())
    o = s["order_type"]
    rec = dict(s, id=f"{day}-{today_count(day) + 1}", day=day, created_at=now_ts, source=source,
               status="open" if o == "market" else "pending", filled_at=now_ts if o == "market" else None,
               closed_at=None, r=None, tp_hit=0, expires_at=now_ts + int(s["expires_h"] * 3600))
    if config.DAY_TRADING:
        rec["expires_at"] = min(rec["expires_at"], int(day_end(now_local).timestamp()))
    rec["notified"] = f"{rec['status']}:0"
    save(rec)
    label = ("scheduled check" if source.startswith("slot") else "red alert" if source == "red alert"
             else "intraday opportunity")
    from app.messages import group_signal_text
    notify.send(fmt_alert(rec, label), group_text=group_signal_text(rec, label),
                subject=("🚨🚨🚨 RED ALERT " if source == "red alert" else "")
                + f"GOLD {rec['side']} {rec['entry']:.2f} | SL {rec['sl']:.2f} | quality {rec['quality']} ({rec['grade']})",
                buttons=[[("✅ I took it", f"took:{rec['id']}"), ("❌ Skipped", f"skip:{rec['id']}")]])
    try:
        from app import autotrade
        autotrade.on_signal(rec)
    except Exception as e:
        print(f"[autotrade] {e}")
    return rec

def run_slots(symbol, now_local):
    day, now_ts = now_local.strftime("%Y-%m-%d"), int(now_local.timestamp())
    for slot in config.SLOTS:
        key = f"slot:{day}:{slot}"
        if db.get_state(key):
            continue
        st = slot_status(now_local, slot)
        if st == "expired":
            db.set_state(key, "missed"); continue
        if st != "due" or not market_open(symbol, now_ts):
            continue
        if today_count(day) >= config.MAX_PER_DAY:
            db.set_state(key, "cap"); continue
        sig, why = best_signal(symbol, now_local, config.MIN_QUALITY)
        if sig is None and why.startswith("poor conditions: high-impact"):
            print(f"[slot {slot}] waiting: {why}"); continue          # retry until the news window passes
        if sig:
            publish(sig, f"slot {slot}", now_local)
        else:
            db.q("""INSERT INTO signals (id, day, created_at, name, side, order_type, source, status, why, notified)
                    VALUES (%s,%s,%s,'No setup','NONE','none',%s,'skipped',%s,'skipped')
                    ON CONFLICT (id) DO NOTHING""", (f"{day}-none-{slot}", day, now_ts, f"slot {slot}", why))
            notify.send(f"GOLD {slot} check: no trade. {why}. Waiting is a valid trade.",
                        group_text=f"⏸ GOLD {slot}: no trade, conditions not good enough.",
                        subject=f"GOLD {slot} check: no trade")
        db.set_state(key, "done")

def scan_opportunity(symbol, now_local):
    day, now_ts = now_local.strftime("%Y-%m-%d"), int(now_local.timestamp())
    if not market_open(symbol, now_ts):
        return
    last = db.q("SELECT max(created_at) AS t FROM signals WHERE side!='NONE'")[0]["t"]
    too_soon = bool(last and now_ts - last < config.MIN_GAP_MIN * 60)
    if today_count(day) >= config.MAX_PER_DAY:
        # daily cap reached: only an exceptional setup gets through, as a red alert (all risk rules still apply)
        extra = db.q("SELECT count(*) AS n FROM signals WHERE day=%s AND source='red alert'", (day,))[0]["n"]
        if extra >= config.RED_ALERT_MAX or too_soon:
            a, _ = current_analysis(symbol, now_ts)                  # keep the dashboard analysis fresh
            if a: publish_analysis(a, None)
            return
        sig, _ = best_signal(symbol, now_local, config.RED_ALERT_Q)
        if sig and sig["grade"] == "A":
            publish(sig, "red alert", now_local)
        return
    sig, _ = best_signal(symbol, now_local, config.MIN_QUALITY + 15)
    if sig and not too_soon:
        publish(sig, "opportunity", now_local)

def news_heads_up(now_ts):
    """One alert ~30 min before each high-impact USD event."""
    for e in db.q("""SELECT value_id, title, ts FROM calendar_events WHERE currency='USD' AND importance>=3
                     AND ts BETWEEN %s AND %s""", (now_ts, now_ts + 35 * 60)):
        key = f"newsalert:{e['value_id']}"
        if not db.get_state(key):
            db.set_state(key, 1)
            mins = max(1, round((e["ts"] - now_ts) / 60))
            opened = db.q("SELECT side, name, entry, tp_hit FROM signals WHERE status='open'")
            act = "".join(f"\nOpen {o['side']} from {o['entry']:.2f}: "
                          + ("stop is already at entry, you can hold or bank more profit."
                             if int(o.get("tp_hit") or 0) else "consider taking profit now or moving the stop to entry.")
                          for o in opened)
            notify.send(f"GOLD news in {mins} min: {e['title']} (high impact, USD).\n"
                        f"Expect fast moves and wider spreads. New signals pause until {config.NEWS_BLOCK_MIN} min after it."
                        + act, subject=f"News in {mins} min: {e['title']}",
                        group_text=f"📰 {e['title']} in {mins} min: expect fast moves, no new trades until "
                                   f"{config.NEWS_BLOCK_MIN} min after." + (" Open trade: take profit or move the stop to entry." if opened else ""))

# ---------- day trading ----------
def last_price(symbol):
    tk = db.get_state("live_tick")
    if tk and time.time() - tk.get("time", 0) < 300:
        return tk
    m5 = db.candles_df(symbol, "M5", 1)
    if m5.empty:
        return None
    c = float(m5.Close.iloc[-1])
    return {"bid": c, "ask": c}


def day_summary(day):
    rows = db.q("SELECT side, name, r, status FROM signals WHERE day=%s AND side!='NONE'", (day,))
    done = [x for x in rows if x["r"] is not None]
    r = round(sum(x["r"] for x in done), 2)
    wins = sum(1 for x in done if x["r"] > 0); losses = sum(1 for x in done if x["r"] < 0)
    money = r * config.ACCOUNT * config.RISK_PCT / 100
    lines = [f"{'🟢' if x['r'] > 0 else '🔴' if x['r'] < 0 else '⚪'} {x['side']} {x['name']}: {x['r']:+}R" for x in done]
    verdict = ("Green day. Well done, profit banked." if r > 0 else "Flat day: capital protected." if r == 0
               else "Red day, kept small by the daily limit. Tomorrow is a new day.")
    return (f"GOLD day summary {day}\n{len(done)} trades: {wins} won, {losses} lost\n"
            f"Result: {r:+}R (about {money:+,.0f} at {config.RISK_PCT}% risk per trade)\n"
            + ("\n".join(lines) + "\n" if lines else "No trades today: no good setup is also a result.\n") + verdict), r


def manage_day(symbol, now_local):
    """Day-trading duties: warn 30 min before the day ends, then close everything still open at market,
    cancel orders that never filled, and send the day summary. Also announces when trading stops for the day."""
    if not config.DAY_TRADING:
        return
    day, now_ts = now_local.strftime("%Y-%m-%d"), int(now_local.timestamp())
    end = day_end(now_local)
    left = (end - now_local).total_seconds()
    rs = risk_status(day, now_local)
    if rs["halted"] and not rs["kill_switch"] and "too close" not in rs["why"] and "already open" not in rs["why"]:
        key = f"dayhalt:{day}"
        if not db.get_state(key):
            db.set_state(key, rs["why"])
            notify.send(f"GOLD: no more new signals today. {rs['why'][0].upper() + rs['why'][1:]}.\n"
                        f"Today so far: {rs['day_r']:+}R. Open trades are still managed.",
                        group_text=f"✋ GOLD: no more trades today ({rs['day_r']:+}R).",
                        subject=f"GOLD: done for today ({rs['day_r']:+}R)")
    live = db.q("SELECT * FROM signals WHERE status IN ('pending','open')")
    if 0 < left <= 30 * 60 and live and not db.get_state(f"daywarn:{day}"):
        db.set_state(f"daywarn:{day}", 1)
        notify.send(f"GOLD: the trading day ends at {config.DAY_END} ({round(left / 60)} min). "
                    f"{sum(1 for x in live if x['status'] == 'open')} open trade(s), "
                    f"{sum(1 for x in live if x['status'] == 'pending')} waiting order(s). "
                    "Plan to close them; anything left will be closed at market at the end of the day.",
                    subject="GOLD: day ends in 30 min",
                    group_text=f"⏰ Trading day ends at {config.DAY_END}: close open GOLD trades.")
    if left > 0 or db.get_state(f"dayend:{day}"):
        return
    px = last_price(symbol)
    now_t = pd.Timestamp(now_ts, unit="s", tz="UTC")
    for s in live:
        thaw(s)
        if s["status"] == "pending":
            s["status"], s["closed_at"] = "expired", now_t
            notify.send(f"🌙 GOLD {s['side']} ({s['id']}): end of the trading day and the order never filled. "
                        "ACTION: delete the pending order at your broker.", subject="GOLD: delete the pending order",
                        group_text=f"🌙 Day over: delete the GOLD {s['side']} limit order, it never filled.")
        elif px:
            exit_px = px["bid"] if s["side"] == "BUY" else px["ask"]
            s["r"] = _result(s, int(s.get("tp_hit") or 0), exit_px, config.COST)
            s["status"], s["closed_at"] = "timeout", now_t
            notify.send(f"🌙 GOLD {s['side']} ({s['id']}): the trading day is over. ACTION: close what is left of this trade "
                        f"now at the market price (about {exit_px:.2f}). Result {s['r']:+}R.",
                        subject=f"GOLD closed at end of day: {s['r']:+}R",
                        group_text=f"🌙 Day over: close GOLD {s['side']} at market (~{exit_px:.2f}), {s['r']:+}R.")
        s["notified"] = f"{s['status']}:{s.get('tp_hit') or 0}"
        save(freeze(s))
    if db.q("SELECT count(*) AS n FROM signals WHERE day=%s", (day,))[0]["n"]:      # skip market-closed days
        text, r = day_summary(day)
        n = db.q("SELECT count(*) AS n FROM signals WHERE day=%s AND r IS NOT NULL AND side!='NONE'", (day,))[0]["n"]
        notify.send(text, subject=f"GOLD day summary: {r:+}R",
                    group_text=f"📊 GOLD today: {n} trade(s), {r:+}R. " + ("Green day ✅" if r > 0 else "Flat day" if r == 0 else "Small red day, risk kept low."))
    db.set_state(f"dayend:{day}", 1)


# ---------- tracking ----------
def track_all(symbol):
    for s in db.q("SELECT * FROM signals WHERE status IN ('pending','open')"):
        bars = db.candles_df(symbol, "M5", since=s["created_at"] - 300)
        if bars.empty:
            continue
        if s.get("tp1") is None:                     # signals saved before TP1-3 existed
            s["tp3"] = s["tp"]; risk = abs(s["entry"] - s["sl"]); d = 1 if s["side"] == "BUY" else -1
            s["tp1"], s["tp2"] = s["entry"] + d * risk, s["entry"] + 2 * d * risk
        thaw(s)
        before = int(s.get("tp_hit") or 0)
        track(s, bars, config.PENDING_HRS, config.MAX_HOLD_HRS, config.COST)
        key = f"{s['status']}:{s['tp_hit']}"
        if key != s.get("notified"):
            from app.messages import send_update
            if s["status"] in ("open", "won", "stopped", "timeout", "lost") and before == 0 and \
                    not str(s.get("notified", "")).startswith("open") and s.get("order_type") != "market":
                send_update(s, "filled")                                 # a limit order filled
            for k in range(before + 1, s["tp_hit"] + 1):
                if k < 3 or s["status"] != "won":
                    send_update(s, "tp", k)
            if s["status"] in ("won", "lost", "stopped", "timeout", "expired", "invalidated"):
                send_update(s, s["status"])
            s["notified"] = key
        save(freeze(s))

# ---------- daily learning ----------
def maybe_retrain():
    """Once a day: replay the engine on recent history, refresh measured stats and the model."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if db.get_state("retrained_on") == day:
        return
    db.set_state("retrained_on", day)
    def job():
        try:
            from app.backtest import run_engine
            run_engine(days=90, min_quality=config.MIN_QUALITY, quiet=True)
            print("[learn] daily engine backtest and model refresh done")
        except Exception as e:
            print("[learn] retrain skipped:", e)
    threading.Thread(target=job, daemon=True, name="retrain").start()

# ---------- main loop ----------
def main():
    reader, last_cal, last_scan, last_full, last_feed, last_macro = None, 0.0, 0.0, 0.0, 0.0, 0.0
    last_fast, last_sync = 0.0, 0.0
    from app import live_candles, sync
    if sync.enabled():
        sync.pull()                                   # continue from what the GitHub backup did while the PC was off
    print("[worker] started. Notification channels:", notify.configured() or "none (set them in .env)")
    while True:
        try:
            if reader is None:
                reader = make_reader()
                db.set_state("data_source", reader.kind)
                last_full = 0.0
            tk = reader.tick()
            if tk:
                db.set_state("live_tick", tk)
                if reader.kind == "yahoo":
                    live_candles.update(reader.symbol, tk)    # real-time candles from the live spot price
            if time.time() - last_fast >= config.FAST_SECONDS and last_full:
                last_fast = time.time()                       # stops/targets and end-of-day on live prices
                track_all(reader.symbol)
                manage_day(reader.symbol, datetime.now().astimezone())
            if sync.enabled() and time.time() - last_sync >= 300:
                last_sync = time.time(); sync.push()
            poll = 30 if (reader.kind == "yahoo" and live_candles.active()) else (reader.poll or config.LOOP_SECONDS)
            if time.time() - last_full >= poll:
                collect_once(reader); last_full = time.time()
                if reader.kind == "mt5" and time.time() - last_cal > 300:
                    n = import_calendar(config.CALENDAR_CSV, reader.offset_hours)
                    last_cal = time.time()
                    if n: print(f"[calendar] {n} MT5 events")
                if time.time() - last_macro > 900:
                    last_macro = time.time(); collect_macro()
                if time.time() - last_feed > 1800:
                    last_feed = time.time()
                    try: print(f"[news] {news_feed.import_feed()} events from the economic calendar feed")
                    except Exception as e: print("[news] feed unavailable:", e)
                now_local = datetime.now().astimezone()
                run_slots(reader.symbol, now_local)
                if time.time() - last_scan >= config.SCAN_SECONDS:
                    scan_opportunity(reader.symbol, now_local); last_scan = time.time()
                track_all(reader.symbol)
                manage_day(reader.symbol, now_local)
                try:
                    from app import inbox, cot, briefing
                    inbox.poll(); cot.refresh(); briefing.morning_brief(reader.symbol, now_local); briefing.weekly_report(now_local)
                    from app import autotrade
                    autotrade.sync()
                except Exception as e:
                    print("[extras]", e)
                news_heads_up(int(time.time()))
                maybe_retrain()
                db.set_state("last_error", "")
            db.set_state("worker_heartbeat", int(time.time()))
            time.sleep(config.TICK_SECONDS)
        except Exception as e:
            traceback.print_exc()
            try: db.set_state("last_error", f"{type(e).__name__}: {e}"[:300])
            except Exception: pass
            try: reader and reader.close()
            except Exception: pass
            reader = None
            time.sleep(30)

if __name__ == "__main__":
    from app import migrate
    migrate.main()
    main()
