CREATE TABLE IF NOT EXISTS candles (
  symbol text NOT NULL, tf text NOT NULL, ts bigint NOT NULL,
  open double precision NOT NULL, high double precision NOT NULL,
  low double precision NOT NULL, close double precision NOT NULL,
  tick_volume bigint DEFAULT 0,
  PRIMARY KEY (symbol, tf, ts)
);
CREATE TABLE IF NOT EXISTS calendar_events (
  value_id bigint PRIMARY KEY, ts bigint NOT NULL, country text, currency text,
  importance smallint NOT NULL DEFAULT 0, title text,
  actual double precision, forecast double precision, previous double precision,
  imported_at bigint
);
CREATE INDEX IF NOT EXISTS calendar_ts_idx ON calendar_events (ts);
CREATE TABLE IF NOT EXISTS signals (
  id text PRIMARY KEY, day text NOT NULL, created_at bigint NOT NULL,
  name text NOT NULL, side text NOT NULL, order_type text NOT NULL, source text,
  entry double precision, sl double precision, tp double precision, rr double precision,
  lots double precision, confidence smallint, why text, status text NOT NULL,
  filled_at bigint, closed_at bigint, r double precision, notified text
);
CREATE INDEX IF NOT EXISTS signals_day_idx ON signals (day);
CREATE TABLE IF NOT EXISTS app_state (key text PRIMARY KEY, value text NOT NULL, updated_at bigint);
