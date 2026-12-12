"""SQLite by default (zero install); PostgreSQL if DATABASE_URL is set.
All timestamps are stored as UTC epoch seconds so the same SQL works on both."""
import json, os, pathlib, sqlite3, time
from datetime import datetime, timezone
import pandas as pd
from app import config

USE_PG = bool(config.DB_URL)

def ts(dt):
    return int(pd.Timestamp(dt).timestamp())

def from_ts(x):
    return datetime.fromtimestamp(int(x), tz=timezone.utc)

def _sqlite():
    pathlib.Path(config.SQLITE_PATH).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.SQLITE_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c

def _pg():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(config.DB_URL, row_factory=dict_row, autocommit=True)

def q(sql, params=()):
    if USE_PG:
        with _pg() as c:
            cur = c.execute(sql, params)
            return cur.fetchall() if cur.description else []
    c = _sqlite()
    try:
        cur = c.execute(sql.replace("%s", "?"), params)
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        c.commit()
        return rows
    finally:
        c.close()

def many(sql, rows):
    if not rows:
        return
    if USE_PG:
        with _pg() as c, c.cursor() as cur:
            cur.executemany(sql, rows)
        return
    c = _sqlite()
    try:
        c.executemany(sql.replace("%s", "?"), rows)
        c.commit()
    finally:
        c.close()

def script(sql):
    if USE_PG:
        with _pg() as c:
            c.execute(sql)
        return
    c = _sqlite()
    try:
        c.executescript(sql)
    finally:
        c.close()

def upsert_candles(symbol, tf, rows):
    """rows: (epoch_seconds_utc, open, high, low, close, tick_volume)"""
    many("""INSERT INTO candles (symbol, tf, ts, open, high, low, close, tick_volume)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (symbol, tf, ts) DO UPDATE SET
              open=EXCLUDED.open, high=EXCLUDED.high, low=EXCLUDED.low,
              close=EXCLUDED.close, tick_volume=EXCLUDED.tick_volume""",
         [(symbol, tf, *r) for r in rows])

def candle_count(symbol, tf):
    return q("SELECT count(*) AS n FROM candles WHERE symbol=%s AND tf=%s", (symbol, tf))[0]["n"]

def candles_df(symbol, tf, limit=None, since=None):
    sql, p = "SELECT ts, open, high, low, close, tick_volume FROM candles WHERE symbol=%s AND tf=%s", [symbol, tf]
    if since is not None:
        sql += " AND ts >= %s"; p.append(ts(since))
    sql += " ORDER BY ts DESC" + (f" LIMIT {int(limit)}" if limit else "")
    rows = q(sql, p)[::-1]
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "tick_volume"])
    if df.empty:
        e = pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"], dtype=float)
        e.index = pd.DatetimeIndex([], tz="UTC", name="ts")
        return e
    df["ts"] = pd.to_datetime(df.ts, unit="s", utc=True)
    df = df.rename(columns={"tick_volume": "volume"})
    df["volume"] = df["volume"].fillna(0).astype(float)
    return df.set_index("ts").rename(columns=str.capitalize)

def get_state(key, default=None):
    r = q("SELECT value FROM app_state WHERE key=%s", (key,))
    return json.loads(r[0]["value"]) if r else default

def set_state(key, value):
    q("""INSERT INTO app_state (key, value, updated_at) VALUES (%s,%s,%s)
         ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=EXCLUDED.updated_at""",
      (key, json.dumps(value), int(time.time())))


def fresh_limit_s():
    """How old the newest M5 candle may be while the market still counts as open.
    Yahoo is delayed ~10-15 min and labels candles by their open time, so it gets more slack."""
    return 45 * 60 if get_state("data_source", "") == "yahoo" else 20 * 60
