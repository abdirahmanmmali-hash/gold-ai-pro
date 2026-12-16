"""Two-way Telegram: buttons and commands from YOUR chat only (other chats are ignored).
Checked on every run (every 5 minutes on GitHub, every few seconds on a PC), so replies can take a few minutes.

Buttons under each signal:   ✅ I took it   ❌ Skipped
After "I took it", send your fill price (and optionally lots), e.g.  4012.5  or  4012.5 0.3
Commands:
  /status            today's result, open trades, whether new signals are allowed
  /stats             your personal journal: trades you took, win rate, R
  /balance 12500     update the account balance used for lot sizes
  /pause  /resume    kill switch: stop or allow new signals
  /connect           (in a group) post all alerts in that group too
  /help              this list
"""
import re
import time

from app import config, db, notify

HELP = ("Gold AI Pro commands:\n" + __doc__.split("Commands:", 1)[1].strip()
        + "\n\nUnder each signal: tap ✅ I took it or ❌ Skipped, then send your fill price, e.g. 4012.5 0.3")


_CHAT = [None, True]             # [chat the current command came from, sender is the owner]


def _reply(text):
    chat = _CHAT[0] or config.TG_CHAT
    try:
        notify.tg_message(chat, text)
    except Exception as e:
        print(f"[inbox] reply failed: {e}")


def _owner(user_id):
    """Only YOU (the person whose chat id is TELEGRAM_CHAT_ID) can change settings or register groups."""
    return str(user_id) == str(config.TG_CHAT)


def register_group(chat, added_by):
    gs = [g for g in (db.get_state("tg_groups") or []) if str(g["id"]) != str(chat["id"])]
    if not _owner(added_by):
        print(f"[inbox] bot added to group {chat.get('title')} by someone else: ignored")
        return False
    gs.append({"id": chat["id"], "title": chat.get("title", "group")})
    db.set_state("tg_groups", gs)
    welcome_groups()
    return True


def welcome_groups():
    """Send the 'connected' message to groups that haven't had it (retried every run until it gets through)."""
    gs = db.get_state("tg_groups") or []
    for g in gs:
        if g.get("welcomed"):
            continue
        try:
            notify.tg_message(g["id"], "👋 Gold AI Pro is connected. Short gold signals and trade updates will be "
                                       "posted here. Send /status any time.")
            notify.tg_message(config.TG_CHAT, f"✅ Group '{g.get('title')}' connected: alerts now go there too "
                                              "(short version, max 5 lines).")
            g["welcomed"] = True
        except Exception as e:
            print(f"[inbox] welcome to group {g['id']} not sent yet: {e}")
    db.set_state("tg_groups", gs)


def unregister_group(chat_id):
    db.set_state("tg_groups", [g for g in (db.get_state("tg_groups") or []) if str(g["id"]) != str(chat_id)])


def _signal(sid):
    rows = db.q("SELECT * FROM signals WHERE id=%s", (sid,))
    return rows[0] if rows else None


def account():
    return float(db.get_state("account_balance") or config.ACCOUNT)


def journal_stats():
    rows = db.q("SELECT * FROM signals WHERE taken='yes' AND side!='NONE' ORDER BY created_at")
    done = [r for r in rows if r["r"] is not None]
    rs = []
    for r in done:
        x = r["r"]
        if r.get("my_entry") and r.get("entry") and r.get("sl") and r["entry"] != r["sl"]:
            d = 1 if r["side"] == "BUY" else -1
            x += d * (r["entry"] - r["my_entry"]) / abs(r["entry"] - r["sl"])   # your fill vs the signal entry
        rs.append(round(x, 2))
    wins = sum(1 for x in rs if x > 0)
    return {"taken": len(rows), "closed": len(done), "open": len(rows) - len(done),
            "skipped": db.q("SELECT count(*) AS n FROM signals WHERE taken='no'")[0]["n"],
            "win_rate": round(100 * wins / len(rs), 1) if rs else None, "total_r": round(sum(rs), 2),
            "avg_r": round(sum(rs) / len(rs), 3) if rs else None}


def status_text():
    from app.worker import risk_status
    from datetime import datetime
    now = datetime.now().astimezone()
    rs = risk_status(now.strftime("%Y-%m-%d"), now)
    live = db.q("SELECT id, side, entry, sl, tp_hit, status FROM signals WHERE status IN ('pending','open')")
    lines = [f"Today: {rs['day_r']:+}R ({rs['trades_closed']} closed) · new signals: "
             + ("PAUSED, " + rs["why"] if rs["halted"] else "allowed")]
    for x in live:
        lines.append(f"{x['status']} {x['side']} {x['id']} entry {x['entry']:.2f} SL {x['sl']:.2f}"
                     + (f" · TP{x['tp_hit']} hit, stop at entry" if x.get("tp_hit") else ""))
    lines.append(f"Balance used for lot sizes: {account():,.0f}")
    return "\n".join(lines)


def handle_text(text, now_ts):
    t = text.strip()
    low = re.sub(r"@\w+bot\b", "", t.lower(), flags=re.I).strip()       # "/status@GoldAiProBot" in groups
    if low in ("/start", "/help", "help"):
        return _reply(HELP)
    if low.startswith("/status"):
        return _reply(status_text())
    if low.startswith("/stats"):
        j = journal_stats()
        return _reply(f"Your journal: {j['taken']} signals taken ({j['open']} still open), {j['skipped']} skipped.\n"
                      + (f"Closed: {j['closed']} · win rate {j['win_rate']}% · total {j['total_r']:+}R · "
                         f"average {j['avg_r']:+}R per trade" if j["closed"] else "No closed trades yet."))
    if not _CHAT[1] and low.split("@")[0].split()[0] in ("/balance", "/pause", "/resume"):
        return _reply("Only the owner can change settings.")
    m = re.match(r"/balance\s+([\d,\.]+)", low)
    if m:
        bal = float(m.group(1).replace(",", ""))
        if 50 <= bal <= 1e8:
            db.set_state("account_balance", bal)
            return _reply(f"Balance set to {bal:,.0f}. New signals size lots for {config.RISK_PCT}% risk of it.")
        return _reply("That balance looks wrong. Example: /balance 12500")
    if low.startswith("/pause"):
        db.set_state("kill_switch", True)
        return _reply("Kill switch ON: no new signals until you send /resume. Open trades are still tracked.")
    if low.startswith("/resume"):
        db.set_state("kill_switch", False)
        return _reply("Kill switch OFF: new signals allowed again.")
    m = re.fullmatch(r"(\d{3,5}(?:\.\d+)?)(?:\s+(\d+(?:\.\d+)?))?", t)
    sid = db.get_state("journal_await")
    if m and sid:
        px, lots = float(m.group(1)), float(m.group(2)) if m.group(2) else None
        s = _signal(sid)
        if s and abs(px - s["entry"]) < 0.05 * s["entry"]:
            db.q("UPDATE signals SET my_entry=%s, my_lots=%s WHERE id=%s", (px, lots, sid))
            db.set_state("journal_await", None)
            return _reply(f"Logged your fill for {sid}: {px}" + (f", {lots} lots" if lots else "") + ".")
    if t.startswith("/"):
        return _reply("Unknown command.\n" + HELP)


def handle_button(data):
    kind, _, sid = data.partition(":")
    s = _signal(sid)
    if not s:
        return "Signal not found"
    if kind == "took":
        db.q("UPDATE signals SET taken='yes' WHERE id=%s", (sid,))
        db.set_state("journal_await", sid)
        _reply(f"✅ Logged: you took {s['side']} {sid}. Reply with your fill price (optional), e.g. {s['entry']:.2f}")
        return "Logged as taken"
    if kind == "skip":
        db.q("UPDATE signals SET taken='no' WHERE id=%s", (sid,))
        return "Logged as skipped"
    return "?"


def poll():
    """Read new Telegram updates once. Returns the number handled."""
    if not (config.TG_TOKEN and config.TG_CHAT):
        return 0
    offset = int(db.get_state("tg_offset") or 0)
    try:
        res = notify.tg_api("getUpdates", {"offset": offset + 1 if offset else 0, "timeout": 0,
                                           "allowed_updates": ["message", "callback_query", "my_chat_member"]})
    except Exception as e:
        print(f"[inbox] telegram unavailable: {e}")
        return 0
    welcome_groups()
    n = 0
    mine = {str(config.TG_CHAT)} | {str(g["id"]) for g in (db.get_state("tg_groups") or [])}
    for u in res.get("result", []):
        offset = max(offset, u["update_id"])
        try:
            if "my_chat_member" in u:                          # the bot was added to / removed from a group
                mc = u["my_chat_member"]; chat = mc.get("chat", {})
                if chat.get("type") in ("group", "supergroup"):
                    st = mc.get("new_chat_member", {}).get("status")
                    if st in ("member", "administrator"):
                        n += register_group(chat, mc.get("from", {}).get("id"))
                    elif st in ("left", "kicked"):
                        unregister_group(chat["id"]); n += 1
                mine = {str(config.TG_CHAT)} | {str(g["id"]) for g in (db.get_state("tg_groups") or [])}
            elif "callback_query" in u:
                cq = u["callback_query"]
                if not _owner(cq.get("from", {}).get("id")):
                    continue
                note = handle_button(cq.get("data", ""))
                try:
                    notify.tg_api("answerCallbackQuery", {"callback_query_id": cq["id"], "text": note})
                except Exception:
                    pass                                   # button presses older than ~15 min can't be answered
                n += 1
            elif "message" in u:
                msg = u["message"]; chat = msg.get("chat", {})
                if msg.get("migrate_to_chat_id") and str(chat.get("id")) in mine:     # group became a supergroup
                    gs = db.get_state("tg_groups") or []
                    for g in gs:
                        if str(g["id"]) == str(chat["id"]):
                            g["id"] = msg["migrate_to_chat_id"]
                    db.set_state("tg_groups", gs); continue
                if (msg.get("text") or "").lower().startswith("/connect") and chat.get("type") in ("group", "supergroup"):
                    n += register_group(chat, msg.get("from", {}).get("id"))      # bot was added before: /connect
                    mine = {str(config.TG_CHAT)} | {str(g["id"]) for g in (db.get_state("tg_groups") or [])}
                    continue
                if not msg.get("text") or str(chat.get("id")) not in mine:
                    continue
                _CHAT[:] = [chat["id"], _owner(msg.get("from", {}).get("id"))]
                if chat.get("type") != "private" and not msg["text"].startswith("/"):
                    continue                                   # ignore normal group conversation
                handle_text(msg["text"], int(time.time()))
                n += 1
        except Exception as e:
            print(f"[inbox] could not handle update: {e}")
        finally:
            _CHAT[:] = [None, True]
    db.set_state("tg_offset", offset)
    return n
