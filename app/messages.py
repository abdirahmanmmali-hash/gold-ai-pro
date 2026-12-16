"""Telegram / email wording. Every message says, in plain words, exactly what to do now."""
import json
from datetime import datetime, timezone

from app import config


def _acct():
    from app.inbox import account
    return account()


def _local(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).astimezone().strftime("%a %H:%M")


def _money(r):
    """R -> money at the configured risk per trade."""
    return r * _acct() * config.RISK_PCT / 100


def _usd(x):
    return f"{'+' if x > 0 else '-' if x < 0 else ''}${abs(x):,.0f}"


def signal_text(r, label):
    conf = r["confirmations"] if isinstance(r["confirmations"], list) else json.loads(r["confirmations"] or "[]")
    ok = [c["detail"] for c in sorted(conf, key=lambda c: -c.get("weight", 0)) if c["ok"]][:5]
    no = [c["detail"] for c in sorted(conf, key=lambda c: -c.get("weight", 0)) if not c["ok"]][:3]
    buy = r["side"] == "BUY"
    d = 1 if buy else -1
    lots, oz = r["lots"], config.CONTRACT_OZ
    third = lots / 3
    risk_usd = lots * oz * abs(r["entry"] - r["sl"])
    gain = lambda tp: third * oz * abs(tp - r["entry"])
    verb, verb_ing = ("BUY", "buying") if buy else ("SELL", "selling")
    if r["order_type"] == "market":
        entry = (f"1️⃣ ENTER NOW: {verb} at the current price (about {r['entry']:.2f}).\n"
                 f"   Fine to enter anywhere between {r['entry_low']:.2f} and {r['entry_high']:.2f}. "
                 f"If price is already past {r['tp1']:.2f}, skip this trade.")
    else:
        entry = (f"1️⃣ ENTRY: place a {verb} LIMIT order at {r['entry']:.2f}\n"
                 f"   (price must come {'down' if buy else 'up'} to it; you are not in the trade until it fills).\n"
                 f"   Cancel the order if it hasn't filled by {_local(r['expires_at'])}.")
    red = label == "red alert"
    lines = ([f"🚨🚨🚨 RED ALERT 🚨🚨🚨",
              f"EXCEPTIONAL SETUP (quality {r['quality']}/100, grade {r['grade']}). Today's {config.MAX_PER_DAY} normal signals "
              f"are used up, but this one is strong enough to send. Same rules: stop loss always, risk {config.RISK_PCT:g}%.", ""]
             if red else []) + [
        f"{'🟢' if buy else '🔴'} {verb} GOLD (XAUUSD): {r['setup']} on {r['timeframe']}",
        "",
        entry,
        f"2️⃣ STOP LOSS: {r['sl']:.2f}\n"
        f"   If price reaches it, the idea was wrong and the trade closes. Loss about {_usd(-risk_usd)} (1R). Never move it further away.",
        f"3️⃣ TAKE PROFIT in 3 parts ({'sell' if buy else 'buy back'} 1/3 at each):\n"
        f"   • TP1 {r['tp1']:.2f}: close 1/3 ({_usd(gain(r['tp1']))}), then move the stop to {r['entry']:.2f} (entry): no more risk\n"
        f"   • TP2 {r['tp2']:.2f}: close another 1/3 ({_usd(gain(r['tp2']))})\n"
        f"   • TP3 {r['tp3']:.2f}: close the last 1/3 ({_usd(gain(r['tp3']))})",
        f"4️⃣ SIZE: {lots} lots = {config.RISK_PCT:g}% of {_acct():,.0f}. Smaller account? Use fewer lots so the loss at the stop stays about {config.RISK_PCT:g}%.",
        f"5️⃣ DON'T ENTER if: {r['invalidation']}"
        + (f" Day trade: close anything still open by {config.DAY_END}." if config.DAY_TRADING else ""),
        "",
        f"WHY {verb_ing.upper()}: {r['why']}",
        "✅ For: " + "; ".join(ok),
        "⚠️ Against: " + ("; ".join(no) or "nothing major"),
        f"Market: {r['trend']}",
        f"Quality {r['quality']}/100 (grade {r['grade']}): how many checks agree, not a win chance. "
        f"Measured so far: {r['measured']}",
        "",
        f"Updates follow at every step: when the order fills, at each target, if the stop is hit, before news and at the end of the day. ({label})",
    ]
    return "\n".join(lines)


def update_text(s, event, k=0, exit_px=None):
    """One trade event -> (subject, text) with the action to take."""
    buy = s["side"] == "BUY"
    head = f"GOLD {s['side']} ({s['id']})"
    tp = lambda i: s.get(f"tp{i}")
    r = s.get("r")
    if event == "filled":
        return (f"{head}: order filled",
                f"✅ {head}: your {s['side']} order at {s['entry']:.2f} has FILLED. You are in the trade.\n"
                f"Stop loss {s['sl']:.2f} · TP1 {tp(1):.2f} · TP2 {tp(2):.2f} · TP3 {tp(3):.2f}\n"
                "Nothing to do now: I'll tell you when a target or the stop is reached.")
    if event == "tp":
        nxt = {1: f"ACTION: close 1/3 of the trade now AND move your stop loss to {s['entry']:.2f} (your entry). "
                  f"From now on this trade cannot lose. Next target TP2 {tp(2):.2f}.",
               2: f"ACTION: close another 1/3 now. Keep the stop at {s['entry']:.2f}. Last target TP3 {tp(3):.2f}.",
               3: "ACTION: close the last 1/3. Trade complete. 🏆"}[k]
        return (f"{head}: TP{k} hit {tp(k):.2f}", f"🎯 {head}: TP{k} reached at {tp(k):.2f}.\n{nxt}")
    if event == "won":
        return (f"{head}: all targets hit {r:+}R",
                f"🏆 {head}: all 3 targets hit. Trade finished: {r:+}R (about {_usd(_money(r))}).")
    if event == "lost":
        return (f"{head}: stop loss hit {r:+}R",
                f"🛑 {head}: stop loss hit at {s['sl']:.2f}. The trade is closed: {r:+}R (about {_usd(_money(r))}).\n"
                "If it is still open at your broker, close it now. Losses like this are part of the plan; no revenge trades.")
    if event == "stopped":
        return (f"{head}: closed at entry {r:+}R",
                f"🔒 {head}: price came back to your entry {s['entry']:.2f} after TP{s.get('tp_hit')}. "
                f"The rest closed at breakeven. Result {r:+}R (about {_usd(_money(r))}): profit kept.")
    if event == "timeout":
        return (f"{head}: closed on time {r:+}R",
                f"⏱ {head}: time limit reached. ACTION: close whatever is left at the market price"
                + (f" (about {exit_px:.2f})" if exit_px else "") + f". Result {r:+}R (about {_usd(_money(r))}).")
    if event == "expired":
        return (f"{head}: cancel the order",
                f"⌛ {head}: the entry price {s['entry']:.2f} was never reached in time. "
                "ACTION: delete the pending order at your broker. No trade, no loss.")
    if event == "invalidated":
        return (f"{head}: cancel the order",
                f"❌ {head}: the setup is no longer valid (price moved away without filling the order). "
                "ACTION: delete the pending order. No trade, no loss.")
    return (head, f"{head}: {event}")


def group_signal_text(r, label):
    """Group chat version: 5 short lines, straight to the point."""
    buy = r["side"] == "BUY"
    head = "🚨🚨🚨 RED ALERT: " if label == "red alert" else ""
    if r["order_type"] == "market":
        first = f"{head}{'🟢 BUY' if buy else '🔴 SELL'} GOLD now at {r['entry']:.2f}"
    else:
        first = f"{head}{'🟢 BUY' if buy else '🔴 SELL'} LIMIT GOLD at {r['entry']:.2f} (cancel if not filled by {_local(r['expires_at'])})"
    return "\n".join([first,
                      f"🛑 Stop loss: {r['sl']:.2f}",
                      f"🎯 TP1 {r['tp1']:.2f} · TP2 {r['tp2']:.2f} · TP3 {r['tp3']:.2f}",
                      f"After TP1, move the stop to entry {r['entry']:.2f}.",
                      f"Risk max {config.RISK_PCT:g}% · quality {r['quality']}/100."])


def group_update_text(s, event, k=0, exit_px=None):
    g, r = f"GOLD {s['side']}", s.get("r")
    tp = lambda i: s.get(f"tp{i}")
    return {
        "filled": f"✅ {g} filled at {s['entry']:.2f}. Stop {s['sl']:.2f}, TP1 {tp(1):.2f}.",
        "tp": {1: f"🎯 {g} TP1 hit ({tp(1):.2f}): close 1/3 and move the stop to entry {s['entry']:.2f}.",
               2: f"🎯 {g} TP2 hit ({tp(2):.2f}): close another 1/3.",
               3: f"🏆 {g} TP3 hit ({tp(3):.2f}): close the rest."}.get(k, ""),
        "won": f"🏆 {g}: all targets hit, trade closed {r:+}R." if r is not None else "",
        "lost": f"🛑 {g}: stop loss hit at {s['sl']:.2f}, trade closed {r:+}R." if r is not None else "",
        "stopped": f"🔒 {g}: back at entry, rest closed at breakeven ({r:+}R)." if r is not None else "",
        "timeout": f"⏱ {g}: time limit, close the rest at market ({r:+}R)." if r is not None else "",
        "expired": f"❌ {g} limit {s['entry']:.2f} cancelled: delete the order, no trade.",
        "invalidated": f"❌ {g} limit {s['entry']:.2f} cancelled: setup no longer valid, delete the order.",
    }.get(event, "")


def send_update(s, event, k=0, exit_px=None):
    from app import notify
    subject, text = update_text(s, event, k, exit_px)
    notify.send(text, subject, group_text=group_update_text(s, event, k, exit_px) or None)
