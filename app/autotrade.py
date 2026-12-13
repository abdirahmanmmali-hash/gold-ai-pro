"""Optional automatic trading on a MetaTrader 5 DEMO account (Windows PC with MT5 running). OFF by default.

Safety rules, enforced in code:
  * AUTO_TRADE=1 must be set in .env, and the running program must be using MT5 as its data source
  * the connected MT5 account must be a DEMO account: real-money accounts are refused, every time
  * it only acts on signals the app already published, so the kill switch, daily loss limit, profit target,
    losing-streak and end-of-day rules all apply first
  * each signal becomes three orders (1/3 at TP1, TP2, TP3) with the stop-loss attached; after TP1 the stops
    move to entry; when the app closes or cancels a signal (end of day, expiry) the orders are closed too
This is the ONLY file allowed to send orders (tests/test_core.py checks that)."""
from app import config, db, notify

MAGIC = 735001


def _mt5():
    if not config.AUTO_TRADE or (db.get_state("data_source") or "") != "mt5":
        return None
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return None
    info = mt5.account_info()
    if info is None:
        return None
    if info.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        if not db.get_state("autotrade_refused"):
            db.set_state("autotrade_refused", 1)
            notify.send("Auto-trading refused: the connected MT5 account is NOT a demo account. "
                        "Gold AI Pro only auto-trades demo accounts.", subject="Auto-trading refused")
        return None
    return mt5


def _split(lots, step, vmin):
    third = int(lots / 3 / step + 1e-9) * step
    return [round(max(third, vmin), 2)] * 3


def on_signal(rec):
    mt5 = _mt5()
    if mt5 is None:
        return []
    sym = config.SYMBOL
    si = mt5.symbol_info(sym)
    if si is None:
        return []
    buy = rec["side"] == "BUY"
    lots = _split(rec["lots"] * config.AUTO_LOT_SCALE, si.volume_step or 0.01, si.volume_min or 0.01)
    tick = mt5.symbol_info_tick(sym)
    out = []
    for k, (v, tp) in enumerate(zip(lots, (rec["tp1"], rec["tp2"], rec["tp3"])), 1):
        req = {"symbol": sym, "volume": v, "sl": round(rec["sl"], si.digits), "tp": round(tp, si.digits),
               "magic": MAGIC, "comment": f"{rec['id']}#{k}", "type_filling": mt5.ORDER_FILLING_IOC}
        if rec["order_type"] == "market":
            req.update(action=mt5.TRADE_ACTION_DEAL, type=mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL,
                       price=tick.ask if buy else tick.bid, deviation=30)
        else:
            req.update(action=mt5.TRADE_ACTION_PENDING, price=round(rec["entry"], si.digits),
                       type=mt5.ORDER_TYPE_BUY_LIMIT if buy else mt5.ORDER_TYPE_SELL_LIMIT,
                       type_time=mt5.ORDER_TIME_SPECIFIED, expiration=int(rec["expires_at"]),
                       type_filling=mt5.ORDER_FILLING_RETURN)
        r = mt5.order_send(req)
        out.append(getattr(r, "retcode", None))
    notify.send(f"Demo auto-trade {rec['id']}: {rec['side']} {sum(lots):.2f} lots in 3 parts, results {out}",
                subject="Demo auto-trade placed")
    return out


def sync():
    """Keep MT5 in line with the app: stops to entry after TP1, close/cancel when the app closed the signal."""
    mt5 = _mt5()
    if mt5 is None:
        return
    sigs = {s["id"]: s for s in db.q("SELECT id, status, tp_hit, entry FROM signals WHERE created_at > %s",
                                      (int(__import__("time").time()) - 3 * 86400,))}
    for p in mt5.positions_get() or []:
        if p.magic != MAGIC:
            continue
        s = sigs.get(p.comment.split("#")[0])
        if not s:
            continue
        if s["status"] not in ("pending", "open"):
            tick = mt5.symbol_info_tick(p.symbol)
            buy = p.type == mt5.POSITION_TYPE_BUY
            mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": p.volume, "position": p.ticket,
                            "type": mt5.ORDER_TYPE_SELL if buy else mt5.ORDER_TYPE_BUY,
                            "price": tick.bid if buy else tick.ask, "deviation": 30, "magic": MAGIC,
                            "type_filling": mt5.ORDER_FILLING_IOC})
        elif int(s.get("tp_hit") or 0) >= 1 and abs(p.sl - s["entry"]) > 1e-6:
            mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": p.symbol, "position": p.ticket,
                            "sl": s["entry"], "tp": p.tp, "magic": MAGIC})
    for o in mt5.orders_get() or []:
        if o.magic == MAGIC and (sigs.get(o.comment.split("#")[0]) or {}).get("status") not in ("pending", "open"):
            mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": o.ticket})
