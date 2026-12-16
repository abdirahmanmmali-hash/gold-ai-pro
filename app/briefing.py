"""Scheduled messages: the morning briefing (before the first signal) and the weekly report card."""
import json
from datetime import datetime, timedelta

from app import config, db, notify


def _t(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%H:%M")


def _hm(s):
    h, m = map(int, s.split(":"))
    return h, m


def _lab():
    try:
        from app.lab.live import LAB_FILE
        return json.loads(LAB_FILE.read_text())
    except Exception:
        return {}


def cot_line():
    c = db.get_state("cot")
    if not c:
        return None
    return (f"Big funds (CFTC, {c['date']}): managed money net {c['net']:+,} contracts "
            f"({c['change']:+,} on the week), {c['pctile']:.0f}th percentile of 3 years"
            + (" · crowded long, upside may be limited" if c["pctile"] >= 90 else
               " · crowded short, squeeze risk" if c["pctile"] <= 10 else ""))


def morning_brief(symbol, now_local):
    """Once per trading day at BRIEF_AT: bias, key levels, today's news, positioning and the plan."""
    from app import worker
    day = now_local.strftime("%Y-%m-%d")
    h, m = _hm(config.BRIEF_AT)
    start = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
    if now_local < start or now_local > start + timedelta(hours=2) or db.get_state(f"brief:{day}"):
        return None
    now_ts = int(now_local.timestamp())
    if not worker.market_open(symbol, now_ts):
        return None
    a, _ = worker.current_analysis(symbol, now_ts)
    if a is None:
        return None
    db.set_state(f"brief:{day}", 1)
    from app.engine.analysis import summary
    v, s = a["views"], a.get("sessions") or {}
    px = a["price"]
    lv = [(n, s.get(k)) for n, k in (("Yesterday high", "pdh"), ("Yesterday low", "pdl"),
                                     ("Asian high", "asian_high"), ("Asian low", "asian_low"))] if s else []
    lv = sorted([(n, float(x)) for n, x in lv if x is not None], key=lambda x: -x[1])
    zones = sorted(a.get("zones") or [], key=lambda z: abs((z["top"] + z["bottom"]) / 2 - px))[:3]
    end = int(now_local.replace(hour=23, minute=59).timestamp())
    news = db.q("SELECT title, ts FROM calendar_events WHERE currency='USD' AND importance>=3 AND ts BETWEEN %s AND %s "
                "ORDER BY ts", (now_ts, end))
    k = (_lab().get("knowledge") or {})
    hot = sorted(k.get("hourly") or [], key=lambda x: -x["range"])[:3]
    bias = ("buyers in control" if v.get("H4", {}).get("trend") == "up" and v.get("H1", {}).get("trend") == "up" else
            "sellers in control" if v.get("H4", {}).get("trend") == "down" and v.get("H1", {}).get("trend") == "down" else
            "mixed: wait for clear setups")
    rs = worker.risk_status(day, now_local)
    lines = [f"☀️ GOLD morning briefing {now_local:%a %d %b}",
             f"Price {px:.2f} · bias: {bias}",
             summary(a),
             "Key levels: " + (" · ".join(f"{n} {x:.2f}" for n, x in lv) or "not available yet")]
    if zones:
        lines.append("Nearest zones: " + " · ".join(f"{z['tf']} {z['kind']} {z['bottom']:.2f}-{z['top']:.2f} ({z['dir']})" for z in zones))
    lines.append("High-impact USD news today: " + (", ".join(f"{_t(e['ts'])} {e['title']}" for e in news) if news else "none"))
    if hot:
        lines.append("Usually busiest (Dubai): " + ", ".join(f"{x['hour']:02d}:00" for x in hot))
    c = cot_line()
    if c:
        lines.append(c)
    lines.append(f"Plan: checks at {', '.join(config.SLOTS)} plus strong opportunities. "
                 + (f"Day trading: target +{config.DAILY_TARGET_R:g}R, stop at -{config.DAILY_LOSS_R:g}R, everything closed by {config.DAY_END}."
                    if config.DAY_TRADING else f"Daily loss limit {config.DAILY_LOSS_R:g}R."))
    if rs["halted"]:
        lines.append("⚠️ New signals paused: " + rs["why"])
    text = "\n".join(lines)
    short = [f"☀️ GOLD {px:.2f} · {bias}",
             "Levels: " + (" · ".join(f"{n.replace('Yesterday ', 'Y-').replace('Asian ', 'Asia ')} {x:.2f}" for n, x in lv) or "n/a"),
             "News: " + (", ".join(f"{_t(e['ts'])} {e['title']}" for e in news) if news else "no big news today"),
             f"Checks at {', '.join(config.SLOTS)} + strong setups."]
    notify.send(text, subject=f"GOLD briefing {now_local:%d %b}: {bias}", group_text="\n".join(short))
    return text


def weekly_report(now_local):
    """Once a week (REPORT_WEEKDAY, from 12:00): results, journal, live vs backtest, paused setups, the week ahead."""
    if now_local.weekday() != config.REPORT_DAY or now_local.hour < 12:
        return None
    wk = now_local.strftime("%G-W%V")
    if db.get_state(f"report:{wk}"):
        return None
    db.set_state(f"report:{wk}", 1)
    from app.engine.learn import setup_report
    from app.engine.stats import perf
    from app.inbox import journal_stats
    since = int((now_local - timedelta(days=7)).timestamp())
    rows = db.q("SELECT * FROM signals WHERE side!='NONE' AND created_at >= %s", (since,))
    closed = [r for r in rows if r["r"] is not None]
    p = perf([r["r"] for r in closed])
    by = {}
    for r in closed:
        by.setdefault(r.get("setup") or r["name"], []).append(r["r"])
    best = max(by.items(), key=lambda x: sum(x[1]), default=None)
    worst = min(by.items(), key=lambda x: sum(x[1]), default=None)
    alltime = db.q("SELECT setup, r FROM signals WHERE r IS NOT NULL AND side!='NONE'")
    rep = setup_report(alltime, db.get_state("backtest_trades", []) or [])
    money = (p["total_r"] or 0) * config.ACCOUNT * config.RISK_PCT / 100
    lines = [f"📊 GOLD weekly report card (week to {now_local:%d %b})",
             f"Signals: {len(rows)} · closed {p['n']} · win rate {p['win_rate'] if p['win_rate'] is not None else '-'}% · "
             f"total {p['total_r']:+}R (about {money:+,.0f} at {config.RISK_PCT}% risk) · average "
             f"{(p['expectancy'] if p['expectancy'] is not None else 0):+}R"]
    if best and worst and best[0] != worst[0]:
        lines.append(f"Best setup: {best[0]} {sum(best[1]):+.2f}R · weakest: {worst[0]} {sum(worst[1]):+.2f}R")
    j = journal_stats()
    if j["taken"]:
        lines.append(f"Your trades: {j['taken']} taken · win rate {j['win_rate'] or '-'}% · {j['total_r']:+}R total")
    lines.append("Live vs backtest (R per trade):")
    for name, x in rep.items():
        if x["live"]["n"] or x["backtest"]["n"]:
            lines.append(f"  {name}: live {x['live']['expectancy'] if x['live']['n'] else '-'} ({x['live']['n']}) · "
                         f"backtest {x['backtest']['expectancy'] if x['backtest']['n'] else '-'} ({x['backtest']['n']})"
                         + (f" · PAUSED: {x['why']}" if x["paused"] else ""))
    lab = _lab()
    if lab:
        lines.append(f"Strategy Lab: {lab.get('combos', 0):,} scenarios tested, {len(lab.get('approved') or [])} approved for live signals.")
    nxt = db.q("SELECT title, ts FROM calendar_events WHERE currency='USD' AND importance>=3 AND ts BETWEEN %s AND %s ORDER BY ts",
               (int(now_local.timestamp()), int((now_local + timedelta(days=7)).timestamp())))
    if nxt:
        lines.append("Big news this week: " + ", ".join(f"{datetime.fromtimestamp(e['ts']).astimezone():%a %H:%M} {e['title']}" for e in nxt[:8]))
    c = cot_line()
    if c:
        lines.append(c)
    lines.append("Reminder: judge the system on 50+ closed signals, not on one week.")
    text = "\n".join(lines)
    notify.send(text, subject=f"GOLD weekly report: {p['total_r']:+}R",
                group_text=f"📊 GOLD week: {p['n']} trades, win rate {p['win_rate'] if p['win_rate'] is not None else '-'}%, "
                           f"{p['total_r']:+}R." + (f"\nBig news this week: " + ", ".join(e['title'] for e in nxt[:3]) if nxt else ""))
    return text
