"""Signals + small state as one JSON document: used by the GitHub runs (state/state.json in the repository)
and by the PC engine to hand over to / take over from the GitHub backup."""
import json
import time
from datetime import datetime, timezone

from app import db

SKIP_STATE = {"analysis", "live_tick", "worker_heartbeat", "sessions", "last_error", "spot_basis", "live_candles_at"}
LEARN_KEYS = {"backtest_trades", "engine_backtest", "model"}
DATED = ("slot", "dayend", "daywarn", "dayhalt", "brief")


def dump():
    now = int(time.time())
    old_day = datetime.fromtimestamp(now - 3 * 86400, timezone.utc).strftime("%Y-%m-%d")
    state = {}
    for r in db.q("SELECT key, value FROM app_state"):
        k = r["key"]
        if k in SKIP_STATE or k in LEARN_KEYS or (k.split(":")[0] in DATED and k.split(":")[1][:10] < old_day):
            continue
        state[k] = json.loads(r["value"])
    return {"signals": db.q("SELECT * FROM signals ORDER BY created_at DESC LIMIT 400"),
            "state": state,
            "calendar": [{k: v for k, v in e.items() if k != "imported_at"}
                         for e in db.q("SELECT * FROM calendar_events WHERE ts >= %s ORDER BY value_id", (now - 2 * 86400,))]}


def load(s, overwrite=False):
    """overwrite=True: the document is newer than the local database (PC taking over from GitHub)."""
    for row in s.get("signals", []):
        cols = list(row)
        conflict = ("DO UPDATE SET " + ",".join(f"{c}=EXCLUDED.{c}" for c in cols if c != "id")) if overwrite else "DO NOTHING"
        db.q(f"INSERT INTO signals ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) ON CONFLICT (id) {conflict}",
             [row[c] for c in cols])
    for k, v in s.get("state", {}).items():
        if overwrite and k in ("pc_engine",):
            continue
        db.set_state(k, v)
    for e in s.get("calendar", []):
        cols = list(e)
        db.q(f"INSERT INTO calendar_events ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) ON CONFLICT (value_id) DO NOTHING",
             [e[c] for c in cols])
    return len(s.get("signals", []))
