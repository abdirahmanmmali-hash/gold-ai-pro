"""Run: python tests/test_core.py   (no MT5 or database needed)"""
import os, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import numpy as np, pandas as pd
from datetime import timezone, datetime
from app.calendar_import import parse_ts
from app.engine.signals import generate
from app.engine.tracker import track

AGG={"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}
def synth_frames(seed=1, days=70, start=3700.0, drift=0.0, end=None, wave=0.25):
    rng=np.random.default_rng(seed); n=days*288
    end=end or pd.Timestamp("2026-12-11 20:00",tz="UTC")
    idx=pd.date_range(end=end,periods=n,freq="5min")
    r=rng.normal(drift,1.1,n)+np.sin(np.arange(n)/400)*wave
    c=start+np.cumsum(r); o=np.r_[c[0],c[:-1]]
    h=np.maximum(o,c)+rng.random(n)*1.2; l=np.minimum(o,c)-rng.random(n)*1.2
    m5=pd.DataFrame({"Open":o,"High":h,"Low":l,"Close":c,"Volume":rng.integers(50,500,n).astype(float)},index=idx)
    fr={"M5":m5}
    for tf,rule in (("M15","15min"),("H1","1h"),("H4","4h"),("D1","1D")):
        fr[tf]=m5.resample(rule).agg(AGG).dropna()
    # M1: last 2000 minutes, interpolated from M5 closes with noise
    m1i=pd.date_range(end=end,periods=2000,freq="1min")
    base=m5.Close.reindex(m1i,method="ffill").values+rng.normal(0,.3,2000)
    o1=np.r_[base[0],base[:-1]]
    fr["M1"]=pd.DataFrame({"Open":o1,"High":np.maximum(o1,base)+.2,"Low":np.minimum(o1,base)-.2,"Close":base,"Volume":50.0},index=m1i)
    return fr


def test_timestamps():
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    assert parse_ts("1797085800", 0) == utc(2026, 12, 12, 14, 30)           # server epoch
    assert parse_ts("1797085800", 2) == utc(2026, 12, 12, 12, 30)           # minus broker offset
    assert parse_ts("1797085800000", 0) == utc(2026, 12, 12, 14, 30)        # milliseconds
    assert parse_ts("2026.12.12 14:30", 2) == utc(2026, 12, 12, 12, 30)     # MT5 text style
    assert parse_ts("2026.12.12 14:30:15", 0) == utc(2026, 12, 12, 14, 30, 15)
    assert parse_ts("2026-12-12T14:30:00Z", 3) == utc(2026, 12, 12, 14, 30) # explicit UTC wins
    assert parse_ts("2026-12-12 14:30:00+02:00", 5) == utc(2026, 12, 12, 12, 30)
    assert parse_ts("2026-12-12 14:30", 3) == utc(2026, 12, 12, 11, 30)
    for bad in ("", "soon", "12/12/26"):
        try: parse_ts(bad); raise SystemExit(f"should reject {bad!r}")
        except ValueError: pass

def fake(n=2000, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    c = 2000 + np.cumsum(rng.normal(0, 2, n))
    h1 = pd.DataFrame({"Open": c, "High": c + 3, "Low": c - 3, "Close": c}, index=idx)
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    return h1, h1.resample("4h").agg(agg).dropna(), h1.resample("1D").agg(agg).dropna()

def test_signals():
    h1, h4, d1 = fake(5000)
    bias, px, sigs = generate(h1, h4, d1)
    assert bias in ("bull", "bear", "neutral") and len(sigs) >= 2
    for s in sigs:
        assert 1 <= s["confidence"] <= 5 and s["lots"] > 0 and s["rr"] > 0
        buy = s["side"] == "BUY"
        assert (s["sl"] < s["entry"]) == buy
        assert ((s["tp1"] < s["tp2"] < s["tp3"]) if buy else (s["tp1"] > s["tp2"] > s["tp3"]))
        assert ((s["tp1"] > s["entry"]) == buy) and s["rr"] == 3.0
        assert "Daily:" in s["trend"] and "H4:" in s["trend"] and "RSI" in s["trend"]

def bars(rows, start="2026-06-01 10:00"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz="UTC")
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)

def sig(side="BUY", order="limit", entry=2000, sl=1990):
    d = 1 if side == "BUY" else -1
    return dict(side=side, order_type=order, entry=entry, sl=sl, tp1=entry + 10 * d, tp2=entry + 20 * d,
                tp3=entry + 30 * d, tp=entry + 30 * d, status="pending", tp_hit=0,
                created_at=pd.Timestamp("2026-06-01 09:55", tz="UTC"), filled_at=None, closed_at=None, r=None)

def test_tracker():
    # all three targets: thirds at +1R, +2R, +3R -> +2R
    s = track(sig(), bars([(2005, 2006, 2001, 2003), (2002, 2003, 1999, 2001), (2001, 2031, 2000, 2030)]), cost=0)
    assert s["status"] == "won" and s["tp_hit"] == 3 and s["r"] == 2.0, s
    # stop before TP1 -> -1R
    s = track(sig(), bars([(2002, 2003, 1999, 2000), (2000, 2001, 1989, 1990)]), cost=0)
    assert s["status"] == "lost" and s["r"] == -1.0, s
    # TP1 then back to entry: stop moved to breakeven -> (1+0+0)/3
    s = track(sig(), bars([(2002, 2003, 1999, 2000), (2000, 2011, 2001, 2010), (2010, 2010, 1999, 2000)]), cost=0)
    assert s["status"] == "stopped" and s["tp_hit"] == 1 and s["r"] == 0.33, s
    # TP2 then breakeven -> (1+2+0)/3 = 1.0
    s = track(sig(), bars([(2002, 2003, 1999, 2000), (2000, 2021, 2001, 2020), (2020, 2020, 1999, 2000)]), cost=0)
    assert s["status"] == "stopped" and s["tp_hit"] == 2 and s["r"] == 1.0, s
    # still open after TP1
    s = track(sig(), bars([(2002, 2003, 1999, 2000), (2000, 2012, 2001, 2011)]), cost=0)
    assert s["status"] == "open" and s["tp_hit"] == 1
    # never fills / expires
    s = track(sig(), bars([(2005, 2006, 2002, 2003)] * 5), cost=0)
    assert s["status"] == "pending"
    s = track(sig(), bars([(2005, 2006, 2002, 2003)] * 3, "2026-06-03 10:00"), cost=0)
    assert s["status"] == "expired"
    # SELL stop order through all targets
    s = track(sig("SELL", "stop", 2000, 2010), bars([(2003, 2004, 1999, 2000), (2000, 2001, 1969, 1970)]), cost=0)
    assert s["status"] == "won" and s["r"] == 2.0, s
    # stop and target in the same candle: stop first
    s = track(sig(), bars([(2002, 2003, 1999, 2000), (2000, 2035, 1985, 2000)]), cost=0)
    assert s["status"] == "lost"

def test_read_only():
    root = pathlib.Path(__file__).resolve().parent.parent
    banned = ("order_send", "order_check", "positions_get", "Buy(", "Sell(", "OrderSend", "CTrade")
    for f in list(root.glob("app/**/*.py")) + list(root.glob("mql5/*.mq5")):
        txt = f.read_text()
        if f.name == "autotrade.py":                  # the one opt-in module: must refuse non-demo accounts
            assert "ACCOUNT_TRADE_MODE_DEMO" in txt and "config.AUTO_TRADE" in txt
            continue
        for b in banned:
            assert b not in txt, f"{f.name} contains trading call {b}"

def test_slots_and_gap():
    from app import worker
    from datetime import datetime
    tz = timezone.utc
    n = lambda h, m=0: datetime(2026, 12, 14, h, m, tzinfo=tz)
    assert worker.slot_status(n(7, 59), "08:00") == "future"
    assert worker.slot_status(n(8, 1), "08:00") == "due"
    assert worker.slot_status(n(10, 30), "08:00") == "expired"

def test_end_to_end_simulated_day():
    """Synthetic market + real DB + real worker: slots fire once, cap respected, every field present,
    alerts carry all required parts, tracking updates."""
    import tempfile, time as _t
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/t.db", DATABASE_URL="", SIGNAL_SLOTS="08:00,14:00,21:00",
                      MAX_SIGNALS_PER_DAY="5", MIN_GAP_MINUTES="0", MIN_QUALITY="40", DASH_PASSWORD="")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.db as db, app.migrate as migrate, app.worker as worker
    migrate.main()
    sent = []
    worker.notify.send = lambda text, subject=None, **kw: sent.append(text) or {"test": "ok"}
    found = None
    for seed in range(1, 12):                                    # find a synthetic day that produces a setup
        fr = synth_frames(seed, days=60)
        for tf, df in fr.items():
            db.q("DELETE FROM candles WHERE tf=%s", (tf,))
            db.upsert_candles("XAUUSD", tf, [(int(t.timestamp()), r.Open, r.High, r.Low, r.Close, int(r.Volume))
                                             for t, r in df.iterrows()])
        now = fr["M5"].index[-1].to_pydatetime().astimezone()
        real = _t.time; _t.time = lambda: float(fr["M5"].index[-1].timestamp()) + 60
        try:
            sig, why = worker.best_signal("XAUUSD", now, 40)
        finally:
            _t.time = real
        if sig:
            found = (fr, now); break
    assert found, "no synthetic market produced a setup"
    fr, now = found
    real = _t.time; _t.time = lambda: float(fr["M5"].index[-1].timestamp()) + 60
    try:
        slot = now.replace(minute=(now.minute // 5) * 5)
        worker.config.SLOTS = [slot.strftime("%H:%M")]
        worker.run_slots("XAUUSD", now)
        worker.run_slots("XAUUSD", now)                           # never fires twice
        assert len(sent) == 1, sent
        rows = db.q("SELECT * FROM signals WHERE side!='NONE'")
        assert len(rows) == 1
        r = rows[0]
        for k in ("side", "entry_low", "entry_high", "sl", "tp1", "tp2", "tp3", "quality", "grade", "rr",
                  "timeframe", "trend", "why", "expires_at", "invalidation", "confirmations", "lots"):
            assert r.get(k) not in (None, ""), f"missing {k}"
        msg = sent[0]
        for part in ("XAUUSD", "ENTER NOW" if r["order_type"] == "market" else "LIMIT order", "STOP LOSS", "TP1", "TP2", "TP3",
                     "close 1/3", "move the stop", "SIZE", "Quality", "not a win chance", "Market:", "WHY", "DON'T ENTER"):
            assert part in msg, f"alert lacks {part}"
        assert db.get_state("analysis")["timeframes"]
        for _ in range(5):
            worker.scan_opportunity("XAUUSD", now)
        assert worker.today_count(now.strftime("%Y-%m-%d")) <= 5
        sid = r["id"]; e = r["entry"]
        t = int(fr["M5"].index[-1].timestamp()) + 300
        db.upsert_candles("XAUUSD", "M5", [(t, e, e + 500, e - 500, e, 0), (t + 300, e, e + 500, e - 500, e, 0)])
        worker.track_all("XAUUSD")
        st = db.q("SELECT status FROM signals WHERE id=%s", (sid,))[0]["status"]
        assert st in ("lost", "won", "stopped", "open", "invalidated"), st
    finally:
        _t.time = real

def test_website_serves():
    import tempfile, json, urllib.request
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/w.db", DATABASE_URL="")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.server as server
    migrate.main()
    srv, port = server.start(8100)
    base = f"http://127.0.0.1:{port}"
    assert b"<canvas" in urllib.request.urlopen(base + "/").read()
    j = json.load(urllib.request.urlopen(base + "/api/dashboard"))   # empty database must not crash
    assert j["price"]["price"] is None and j["signals"] == [] and j["candles"] == []
    srv.shutdown()

def test_news_feed_parse():
    from app.news_feed import parse
    rows = parse([{"title": "CPI m/m", "country": "USD", "date": "2026-12-15T08:30:00-05:00", "impact": "High",
                   "forecast": "0.3%", "previous": "0.2%"},
                  {"title": "Bank Holiday", "country": "JPY", "date": "2026-12-15T00:00:00-05:00", "impact": "Holiday"},
                  {"title": "broken", "country": "USD"}])
    assert len(rows) == 2
    vid, ts, ctry, cur, imp, title, act, fc, prev = rows[0]
    assert vid < 0 and cur == "USD" and imp == 3 and fc == 0.3 and prev == 0.2 and act is None
    assert ts == int(datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc).timestamp())
    assert rows[1][4] == 0

def test_live_price_api():
    import tempfile, time
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/l.db", DATABASE_URL="", DASH_PASSWORD="")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.api as api
    migrate.main()
    now = int(time.time())
    db.upsert_candles("XAUUSD", "M5", [(now - 300, 4000, 4001, 3999, 4000.5, 0)])
    db.upsert_candles("XAUUSD", "D1", [(now - 2 * 86400, 3980, 3990, 3970, 3985, 0), (now - 3600, 3985, 4005, 3984, 4000, 0)])
    p = api.price()
    assert p["price"] == 4000.5 and p["live"] is False and abs(p["change"] - 15.5) < 1e-9
    db.set_state("live_tick", {"bid": 4002.25, "ask": 4002.55, "time": now})
    p = api.price()
    assert p["live"] is True and p["price"] == 4002.25 and abs(p["change"] - 17.25) < 1e-9

def test_env_file_values():
    from dotenv import dotenv_values
    root = pathlib.Path(__file__).resolve().parent.parent
    v = dotenv_values(root / ".env.example")
    assert v["EMAIL_TO"] == "abdirahmanmmali@gmail.com" and v["GMAIL_USER"] == "abdirahmanmmali@gmail.com"
    for k in ("GMAIL_APP_PASSWORD", "DASH_PASSWORD", "DATABASE_URL", "NTFY_TOPIC", "TELEGRAM_BOT_TOKEN"):
        assert not v[k], f"{k} should be blank, got {v[k]!r}"
    import subprocess
    out = subprocess.run([sys.executable, "-c", "import os;os.environ['X_T']='abc   # note';"
        "os.environ['Y_T']='# only a note';import app.config;print(os.environ['X_T'],'|',os.environ['Y_T'],'|')"],
        cwd=root, capture_output=True, text=True).stdout
    assert out.split() == ["abc", "|", "|"], out

def test_project_files_present():
    root = pathlib.Path(__file__).resolve().parent.parent
    for f in (".env.example", "setup.bat", "start.bat", "dashboard/index.html", "dashboard/manifest.json",
              "dashboard/icon-180.png", "db/migrations/001_init.sql", "requirements.txt"):
        assert (root / f).exists(), f"missing {f}"

def test_login_sessions():
    import tempfile, json, urllib.request, urllib.error
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/p.db", DATABASE_URL="", DASH_PASSWORD="correct-horse-battery")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.server as server
    migrate.main()
    srv, port = server.start(8200)
    base = f"http://127.0.0.1:{port}"
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k): return None
    op = urllib.request.build_opener(NoRedirect)
    def call(path, data=None, cookie=None):
        req = urllib.request.Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                                     headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
        try:
            r = op.open(req); return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()
    assert call("/api/dashboard")[0] == 401
    assert call("/")[0] == 303                                         # redirected to the login page
    assert call("/login")[0] == 200 and b"Sign in" in call("/login")[2]
    for p in ("/manifest.json", "/sw.js", "/icon-192.png", "/icon-512.png"):
        assert call(p)[0] == 200, p                                     # installable without signing in
    assert call("/api/login", {"user": "gold", "password": "wrong"})[0] == 401
    code, h, _ = call("/api/login", {"user": "gold", "password": "correct-horse-battery"})
    assert code == 200
    ck = h["Set-Cookie"]; assert "HttpOnly" in ck and "SameSite=Strict" in ck
    cookie = ck.split(";")[0]
    assert call("/api/dashboard", cookie=cookie)[0] == 200
    assert call("/", cookie=cookie)[0] == 200
    assert call("/api/dashboard", cookie="gold_session=forged")[0] == 401
    call("/api/logout", {}, cookie=cookie)
    assert call("/api/dashboard", cookie=cookie)[0] == 401              # session ended
    for _ in range(4):
        call("/api/login", {"user": "gold", "password": "nope"})
    assert call("/api/login", {"user": "gold", "password": "correct-horse-battery"})[0] == 429   # locked out
    srv.shutdown()
    os.environ["DASH_PASSWORD"] = ""
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.server as server2
    try: server2.start(8300, host="0.0.0.0"); raise SystemExit("opened to network without password!")
    except RuntimeError as e: assert "DASH_PASSWORD" in str(e)

def _bars15(rows):
    idx = pd.date_range("2026-01-01", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)

def _walk(closes):
    return _bars15([(closes[i - 1] if i else c, max(closes[i - 1] if i else c, c) + .5, min(closes[i - 1] if i else c, c) - .5, c)
                    for i, c in enumerate(closes)])

def test_smc_detection():
    from app.engine import smc
    up = [100, 102, 104, 106, 108, 110, 108, 106, 104, 102, 100, 102, 104, 106, 108, 111, 113, 112]
    ev, tr = smc.structure(_walk(up), 2)
    assert [(e["kind"], e["dir"]) for e in ev] == [("BOS", "up")] and tr == "up"
    ob = smc.order_blocks(_walk(up), ev)
    assert ob and ob[0]["dir"] == "up" and ob[0]["bottom"] == 99.5 and ob[0]["top"] == 102.5
    ev2, tr2 = smc.structure(_walk(up + [110, 108, 106, 104, 102, 99, 97]), 2)
    assert ("CHOCH", "down") in [(e["kind"], e["dir"]) for e in ev2] and tr2 == "down"
    g = smc.fvgs(_bars15([(100, 101, 99, 100.5), (100.5, 104, 100.4, 103.8), (103.8, 106, 102.5, 105.5), (105.5, 106, 104.8, 105.2)]))
    assert any(x["dir"] == "up" and x["bottom"] == 101 and x["top"] == 102.5 for x in g)
    filled = smc.fvgs(_bars15([(100, 101, 99, 100.5), (100.5, 104, 100.4, 103.8), (103.8, 106, 102.5, 105.5), (105, 105, 100.5, 101)]))
    assert not any(x["bottom"] == 101 for x in filled)                 # price went back through the gap
    s = [(100, 101, 99, 100), (100, 100.5, 97, 97.5), (97.5, 98, 95, 96), (96, 98, 95.5, 97.8), (97.8, 99, 97, 98.5),
         (98.5, 99.5, 98, 99), (99, 99.2, 97, 97.5), (97.5, 97.8, 94, 96.5)]
    assert smc.sweeps(_bars15(s), k=2, recent=1) == [{"i": 7, "dir": "up", "level": 95.0}]

def test_analysis_and_scoring():
    from app.engine.analysis import analyze, news_view
    from app.engine.setups import candidates, WEIGHTS
    fr = synth_frames(6, days=60)
    a = analyze(fr, tick={"bid": float(fr["M5"].Close.iloc[-1]), "spread": 0.3})
    assert set(a["views"]) == {"M1", "M5", "M15", "H1", "H4"} and a["regime"] in ("trending", "ranging", "breakout", "reversal", "mixed")
    for c in candidates(a, fr):
        buy = c["side"] == "BUY"
        assert 0 <= c["quality"] <= 100 and c["grade"] in "ABCD"
        assert c["entry_low"] <= c["entry_high"] and ((c["sl"] < c["entry"] < c["tp1"] < c["tp2"] < c["tp3"]) if buy
                                                      else (c["sl"] > c["entry"] > c["tp1"] > c["tp2"] > c["tp3"]))
        assert {x["name"] for x in c["confirmations"]} == set(WEIGHTS)
        assert c["quality"] == round(sum(x["weight"] for x in c["confirmations"] if x["ok"]) * 100 / sum(WEIGHTS.values()))
        assert c["timeframe"] and c["invalidation"] and c["expires_h"] > 0
    wide = analyze(fr, tick={"bid": float(fr["M5"].Close.iloc[-1]), "spread": 3.0})
    assert any("spread" in p for p in wide["poor_conditions"])          # poor conditions block signals
    now = 1_800_000_000
    hot = news_view([{"ts": now - 600, "title": "CPI m/m", "currency": "USD", "importance": 3, "actual": 0.5, "forecast": 0.3}], now)
    assert hot["blocked"] and hot["gold_bias"] == "bearish"             # hotter CPI = stronger USD = bearish gold
    soft = news_view([{"ts": now - 7200, "title": "Non-Farm Employment Change", "currency": "USD", "importance": 3,
                       "actual": 90, "forecast": 180}], now)
    assert not soft["blocked"] and soft["gold_bias"] == "bullish"

def test_tracker_expiry_invalidation():
    s = dict(sig(), expires_at=pd.Timestamp("2026-06-01 10:20", tz="UTC").timestamp(), invalid_level=1990)
    s = track(s, bars([(2005, 2006, 2002, 2003)] * 8), cost=0)
    assert s["status"] == "expired"
    s = dict(sig(), invalid_level=1990)
    s = track(s, bars([(2005, 2011, 2002, 2010)]), cost=0)              # TP1 reached before the limit filled
    assert s["status"] == "invalidated"
    s = dict(sig(), invalid_level=1990)
    s = track(s, bars([(2002, 2031, 1999, 2030)]), cost=0)
    assert s["status"] == "open" and s["tp_hit"] == 0                    # no targets counted in the fill candle
    s = track(s, bars([(2030, 2031, 2029, 2030)], "2026-06-01 10:10"), cost=0)
    assert s["status"] == "won"

def test_engine_replay_no_lookahead():
    from app.engine.replay import _upto
    fr = synth_frames(2, days=45)
    t = fr["H1"].index[-5] + pd.Timedelta(minutes=30)
    got = _upto(fr["H1"], t, 50, "H1")
    assert got.index[-1] + pd.Timedelta(hours=1) <= t                   # only closed candles are visible

def test_learning_and_stats():
    from app.engine.learn import train, setup_report
    from app.engine.setups import WEIGHTS
    from app.engine.stats import perf
    p = perf([1, -1, 2, -1, -1, 3])
    assert p == {"n": 6, "win_rate": 50.0, "profit_factor": 2.0, "expectancy": 0.5, "total_r": 3.0, "max_dd": 2.0}
    rng = np.random.default_rng(1)
    def data(effect):
        out = []
        for _ in range(400):
            conf = [{"name": k, "ok": bool(rng.random() < .5)} for k in WEIGHTS]
            pr = (.3 + .35 * conf[0]["ok"]) if effect else .4
            out.append({"confirmations": conf, "quality": 60, "setup": "SMC pullback", "side": "BUY",
                        "r": 2.0 if rng.random() < pr else -1.0})
        return out
    assert train(data(True))["status"] == "active"
    assert train(data(False))["status"] != "active"
    assert train(data(True)[:50])["status"] == "not enough data"
    rep = setup_report([{"setup": "Range reversion", "r": -1}] * 20, [{"setup": "Range reversion", "r": -1}] * 15)
    assert rep["Range reversion"]["paused"] and not rep["SMC pullback"]["paused"]

def test_yahoo_default_path():
    """Yahoo is the default source: parse yfinance-shaped frames for every timeframe and run the analysis on them."""
    import tempfile, types
    calls = []
    def download(sym, period, interval, auto_adjust, progress):
        calls.append((sym, period, interval))
        step = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "1d": "1D"}[interval]
        n = {"1m": 2000, "5m": 6000, "15m": 3000, "1h": 3000, "1d": 600}[interval]
        idx = pd.date_range(end=pd.Timestamp("2026-12-11 21:55", tz="America/New_York"), periods=n, freq=step)
        c = 3700 + np.cumsum(np.random.default_rng(len(calls)).normal(0, 1, n))
        cols = pd.MultiIndex.from_product([["Close", "High", "Low", "Open", "Volume"], [sym]])   # yfinance layout
        return pd.DataFrame(np.c_[c, c + 1, c - 1, c, np.full(n, 100.0)], index=idx, columns=cols)
    sys.modules["yfinance"] = types.SimpleNamespace(download=download)
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/y.db", DATABASE_URL="")
    os.environ.pop("DATA_SOURCE", None)
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.collector as col
    from app.readers import make_reader
    migrate.main()
    r = make_reader()
    assert r.kind == "yahoo" and r.symbol == "GC=F"
    col.collect_once(r)
    for tf in ("M1", "M5", "M15", "H1", "H4", "D1"):
        assert db.candle_count("GC=F", tf) >= 210, tf
    assert any(i == "1m" for _, _, i in calls) and all(sym == "GC=F" for sym, _, _ in calls)
    h4 = db.candles_df("GC=F", "H4", 5)
    assert (h4.index.hour % 4 == 0).all() if len(h4) else False
    n_calls = len(calls); col.collect_once(r)
    assert len(calls) == n_calls                                     # throttled: nothing refetched within a minute
    db.set_state("data_source", "yahoo"); assert db.fresh_limit_s() == 45 * 60
    from app.engine.analysis import analyze
    fr = {tf: db.candles_df("GC=F", tf, 600) for tf in ("M1", "M5", "M15", "H1", "H4")}
    a = analyze(fr)
    assert a["spread"] is None and not any("spread" in p for p in a["poor_conditions"])   # no spread on Yahoo: filter skipped
    del sys.modules["yfinance"]

def test_sessions_and_validation():
    from app.engine.sessions import session_view, location, displacement, labelled_swings
    from app.engine.validate import validate
    fr = synth_frames(3, days=30)
    now = int(pd.Timestamp("2026-12-11 08:30", tz="UTC").timestamp())
    m15 = fr["M15"][fr["M15"].index <= pd.Timestamp(now, unit="s", tz="UTC")]
    h1 = fr["H1"][fr["H1"].index <= pd.Timestamp(now, unit="s", tz="UTC")]
    sv = session_view(m15, h1, now)
    assert sv["active"] == ["Asia", "London"] and sv["asian_complete"] and sv["asian_low"] < sv["asian_high"]
    day = m15[(m15.index >= "2026-12-11") & (m15.index < "2026-12-11 07:00")]
    assert sv["asian_high"] == float(day.High.max()) and sv["pdh"] == float(h1[(h1.index >= "2026-12-10") & (h1.index < "2026-12-11")].High.max())
    assert len(sv["heatmap"]) == 5 and len(sv["heatmap"][0]) == 24
    loc = location(h1, float(h1.Low.tail(50).min()))
    assert loc["zone"] == "discount" and loc["position"] == 0
    up = pd.DataFrame({"Open": [100, 100, 104, 108, 112], "High": [101, 105, 109, 113, 113], "Low": [99, 99, 103, 107, 111],
                       "Close": [100, 104, 108, 112, 112]}, index=pd.date_range("2026-01-01", periods=5, freq="15min", tz="UTC"))
    assert displacement(up, atr15=4.0)["dir"] == "up" and displacement(up, atr15=10.0)["dir"] is None
    labs = [z["label"] for z in labelled_swings(_walk([100, 102, 104, 106, 108, 110, 108, 106, 104, 102, 100, 102, 104, 106, 108, 111, 113, 112, 110, 108]), k=2)]
    assert labs[:2] == ["HH", "HL"]
    rng = np.random.default_rng(1)
    good = validate(list(np.where(rng.random(150) < .45, 2.0, -1.0)))
    bad = validate(list(np.where(rng.random(150) < .30, 2.0, -1.0)))
    assert good["verdict"].startswith("passes") and not bad["verdict"].startswith("passes")
    assert validate([1, -1])["verdict"] == "not enough trades"
    assert len(good["fan"]["p50"]) == len(good["fan"]["actual"]) and good["wf_total"] == 10

def test_risk_controls_and_kill_switch():
    import tempfile, json, urllib.request
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/r.db", DATABASE_URL="", DASH_PASSWORD="", DAILY_LOSS_LIMIT_R="2", MAX_OPEN_SIGNALS="2")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.worker as worker, app.server as server
    migrate.main()
    day = "2026-12-14"
    assert not worker.risk_status(day)["halted"]
    for i, r in enumerate((-1.0, -1.03)):
        db.q("INSERT INTO signals (id, day, created_at, name, side, order_type, status, r) VALUES (%s,%s,0,'x','BUY','limit','lost',%s)", (f"L{i}", day, r))
    rs = worker.risk_status(day)
    assert rs["halted"] and "daily loss" in rs["why"] and rs["day_r"] == -2.03
    db.q("DELETE FROM signals")
    for i in range(2):
        db.q("INSERT INTO signals (id, day, created_at, name, side, order_type, status) VALUES (%s,%s,0,'x','BUY','limit','pending')", (f"P{i}", day))
    assert "open or waiting" in worker.risk_status(day)["why"]
    db.q("DELETE FROM signals")
    srv, port = server.start(8400)
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/kill-switch", data=json.dumps({"on": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req))
    assert r["kill_switch"] and r["halted"] and db.get_state("kill_switch") is True
    assert worker.risk_status(day)["why"] == "kill switch on"
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/kill-switch", data=json.dumps({"on": False}).encode(),
                                 headers={"Content-Type": "application/json"})
    assert not json.load(urllib.request.urlopen(req))["kill_switch"]
    b = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/dashboard"))
    assert len(b["agents"]) == 13 and len(b["strategies"]) == 5 and set(b["mtf"]) == {"H4", "H1", "M15", "M5"} and "risk" in b
    srv.shutdown()
    for k in ("DAILY_LOSS_LIMIT_R", "MAX_OPEN_SIGNALS"):
        os.environ.pop(k)

def test_github_run_once():
    """Two fresh GitHub-style runs: state survives between runs through files, dashboard is exported."""
    import tempfile, types, json, subprocess, textwrap
    root = pathlib.Path(__file__).resolve().parent.parent
    work = pathlib.Path(tempfile.mkdtemp())
    script = textwrap.dedent(f"""
        import os, sys, json, types, pathlib
        sys.path.insert(0, {str(root)!r}); sys.path.insert(0, {str(root / 'tests')!r})
        import numpy as np, pandas as pd
        from test_core import synth_frames
        end = pd.Timestamp.now(tz="UTC").floor("5min")
        fr = synth_frames(34, days=60, end=end, wave=0.0)
        MAP = {{"1m": "M1", "5m": "M5", "15m": "M15", "1h": "H1", "1d": "D1"}}
        def download(sym, period, interval, auto_adjust, progress):
            d = fr["H1" if sym in ("DX-Y.NYB", "^TNX") else MAP[interval]].copy()
            d.columns = pd.MultiIndex.from_product([d.columns, [sym]]); return d
        sys.modules["yfinance"] = types.SimpleNamespace(download=download)
        os.environ.update(TELEGRAM_BOT_TOKEN="1:x", TELEGRAM_CHAT_ID="1", MIN_QUALITY="40", NTFY_TOPIC="", GMAIL_USER="",
                          DAY_TRADING="0", REPORT_WEEKDAY="9", BRIEF_AT="23:59",
                          SIGNAL_SLOTS=(pd.Timestamp.now() - pd.Timedelta(minutes=2)).strftime("%H:%M"))
        from app import notify, news_feed, runonce
        sent = []; notify._telegram = lambda subject, text, *a: sent.append(text)
        notify.tg_api = lambda method, payload: {{"result": []}}
        news_feed.fetch = lambda: []
        work = pathlib.Path({str(work)!r})
        runonce.STATE, runonce.LEARN, runonce.DOCS = work / "state.json", work / "learning.json", work / "docs"
        runonce.main(retrain=False)
        print(json.dumps(sent))
    """)
    outs = []
    for _ in range(2):
        r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=root, timeout=600)
        assert r.returncode == 0, r.stderr[-2000:]
        outs.append(json.loads(r.stdout.strip().splitlines()[-1]))
    assert len(outs[0]) == 1 and ("XAUUSD" in outs[0][0] or "no trade" in outs[0][0]), outs[0]   # one scheduled-check message
    assert outs[1] == []                                              # second run: slot already done, nothing repeated
    st = json.loads((work / "state.json").read_text())
    assert st["signals"] and any(k.startswith("slot:") for k in st["state"])
    docs = work / "docs"
    for f in ("index.html", "data.json", "manifest.json", "icon-192.png", ".nojekyll"):
        assert (docs / f).exists(), f
    html = (docs / "index.html").read_text()
    assert "GOLD_STATIC" in html and 'href="manifest.json"' in html and 'href="/manifest.json"' not in html
    d = json.loads((docs / "data.json").read_text())
    assert d["signals"] and d["health"]["static"] and d["mtf"]["M15"]

def test_oanda_reader():
    import tempfile, json, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    seen = []
    class Fake(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            if "/pricing" in self.path:
                body = {"prices": [{"time": "2026-12-11T21:59:58.123456789Z", "tradeable": True,
                                    "bids": [{"price": "3729.80"}], "asks": [{"price": "3730.15"}]}]}
            else:
                body = {"candles": [{"complete": True, "volume": 812, "time": "2026-12-11T21:50:00.000000000Z",
                                     "mid": {"o": "3725.10", "h": "3731.00", "l": "3724.50", "c": "3729.95"}}]}
            b = json.dumps(body).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
        def do_POST(self): seen.append(("POST", self.path, None)); self.send_response(405); self.end_headers()
    srv = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ.update(OANDA_TOKEN="tok123", OANDA_ACCOUNT="101-004-1-001", OANDA_URL=f"http://127.0.0.1:{srv.server_port}",
                      GOLD_DB_PATH=tempfile.mkdtemp() + "/o.db", DATA_SOURCE="auto")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    from app.readers import make_reader
    r = make_reader()
    assert r.kind == "oanda"
    tk = r.tick()
    assert tk["bid"] == 3729.80 and tk["spread"] == 0.35 and tk["time"] == int(datetime(2026, 12, 11, 21, 59, 58, tzinfo=timezone.utc).timestamp())
    c = r.rates("H4", 9000)[0]
    assert c == (int(datetime(2026, 12, 11, 21, 50, tzinfo=timezone.utc).timestamp()), 3725.10, 3731.00, 3724.50, 3729.95, 812)
    assert all(m == "GET" and a == "Bearer tok123" for m, _, a in seen)          # read-only, authenticated
    assert any("count=5000" in p and "granularity=H4" in p and "alignmentTimezone=UTC" in p for _, p, _ in seen)
    srv.shutdown()
    for k in ("OANDA_TOKEN", "OANDA_ACCOUNT", "OANDA_URL"):
        os.environ.pop(k)


def test_strategy_lab():
    """Every lab strategy: no look-ahead (signals up to bar k never change when later bars are added),
    runs end to end, finds nothing 'approved' on a pure random walk, and the live hook fires on the last closed bar."""
    import json, tempfile
    from app.lab.features import F
    from app.lab.strategies import LIBRARY
    from app.lab.run import run
    from app.lab import live
    fr = synth_frames(seed=3, days=40, wave=0.0)
    for tf in ("M5", "M15", "H1"):
        df = fr[tf].iloc[-2500:]
        for name, (fn, fam, tfs, desc) in LIBRARY.items():
            if tf not in tfs:
                continue
            full = {(i, d, round(st, 6)) for i, d, st in fn(F(df, tf))}
            for cut in (len(df) // 2, len(df) - 300):
                part = {(i, d, round(st, 6)) for i, d, st in fn(F(df.iloc[:cut + 1], tf))}
                assert {x for x in full if x[0] <= cut} == part, f"look-ahead in {name} {tf}"
    lab = run({k: fr[k] for k in ("M5", "M15", "H1", "H4")})
    assert lab["tests"] > 60 and lab["combos"] > 3000 and not any("error" in r for r in lab["results"])
    assert not lab["approved"], lab["approved"]                       # random walk: nothing should pass
    r = lab["results"][0]
    assert {"all", "out_of_sample", "verdict", "curve", "rr"} <= set(r)
    # live hook: pretend 'Turtle soup' on M15 is approved and check it fires exactly on the last closed candle
    df = fr["M15"]; f = F(df, "M15")
    sig = [s for s in LIBRARY["Turtle soup"][0](f)][-1]
    cut = df.iloc[:sig[0] + 1]
    now = int(cut.index[-1].timestamp()) + 900
    hit = live.fired("Turtle soup", "M15", cut, now)
    fl = 0.5 * F(cut, "M15").atr()[-1]                               # live applies the same 0.5 ATR stop floor
    want = sig[2] if (cut.Close.iloc[-1] - sig[2]) * sig[1] >= fl else cut.Close.iloc[-1] - sig[1] * fl
    assert hit and hit[0] == sig[1] and abs(hit[1] - want) < 1e-6
    p = tempfile.mktemp(suffix=".json")
    with open(p, "w") as fh:
        json.dump({"approved": [{"strategy": "Turtle soup", "tf": "M15", "rr": 2.0}]}, fh)
    a = {"now": now, "price": float(cut.Close.iloc[-1])}
    made = live.lab_candidates(a, {"M15": cut}, lambda *x: {"setup": x[2], "side": x[3], "sl": x[7]}, 10000, 1.0, path=p)
    assert made and made[0]["setup"] == "Lab: Turtle soup" and made[0]["side"] == ("BUY" if sig[1] == 1 else "SELL")


def test_dukascopy_parse():
    """Dukascopy day file: big-endian (time, open, close, low, high, volume), prices x1000, LZMA-compressed."""
    import lzma, struct
    from datetime import date
    from app.lab.dukascopy import _parse, frames_from_m1
    recs = b"".join(struct.pack(">5if", 60 * i, 4055375 + i, 4058765 + i, 4054670 + i, 4060148 + i, 0.0 if i == 2 else 0.15)
                    for i in range(1440))
    df = _parse(lzma.compress(recs, format=lzma.FORMAT_ALONE), date(2026, 11, 9), 1000.0)
    assert len(df) == 1439                                            # zero-volume minute dropped
    r = df.iloc[0]
    assert (r.Open, r.High, r.Low, r.Close) == (4055.375, 4060.148, 4054.670, 4058.765)
    assert str(df.index[1]) == "2026-11-09 00:01:00+00:00"
    fr = frames_from_m1(df)
    assert len(fr["H1"]) == 24 and fr["H1"].High.iloc[0] >= fr["H1"].Low.iloc[0]
    from app.lab.dukascopy import recent_block
    idx = pd.date_range("2026-01-01", periods=30, freq="1D", tz="UTC").delete([5, 6, 7, 8, 9])   # 6-day hole
    assert str(recent_block(pd.DataFrame({"c": range(25)}, index=idx)).index[0])[:10] == "2026-01-11"


def test_swissquote_spot_parse():
    from app.spot import parse
    txt = ('[{"topo":{"platform":"SwissquoteLtd","server":"Live5"},"spreadProfilePrices":[{"spreadProfile":"premium","bidSpread":25.6,'
           '"askSpread":25.6,"bid":3728.949,"ask":3729.611},{"spreadProfile":"prime","bidSpread":24.2,"askSpread":24.2,"bid":3728.963,'
           '"ask":3729.597}],"ts":1797112799000},{"topo":{"platform":"AT","server":"AT"},"spreadProfilePrices":[{"spreadProfile":"prime",'
           '"bid":3728.99,"ask":3729.61}],"ts":1797112798000},{"topo":{"platform":"MT5","server":"Live2"},"spreadProfilePrices":'
           '[{"spreadProfile":"prime","bid":3728.95,"ask":3729.60}],"ts":1797112797000}]')
    q = parse(txt)
    assert q == {"bid": 3728.96, "ask": 3729.6, "spread": 0.64, "time": 1797112799, "source": "Swissquote"}


def test_day_trading():
    """Day-trading rules: profit target, losing streak, give-back, late cut-off; end of day closes trades at market,
    cancels unfilled orders and sends one summary."""
    import tempfile
    from datetime import datetime, timezone, timedelta
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/d.db", DATABASE_URL="", DAY_END="23:45")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.worker as worker, app.notify as notify
    migrate.main()
    sent = []
    notify.send = lambda text, subject=None, **kw: sent.append((subject, text)) or {}
    tz = timezone(timedelta(hours=4))
    noon = datetime(2026, 12, 14, 12, 0, tzinfo=tz); day = "2026-12-14"
    ins = lambda i, r, t: db.q("INSERT INTO signals (id, day, created_at, closed_at, name, side, order_type, status, r) "
                               "VALUES (%s,%s,%s,%s,'x','BUY','market','won',%s)", (i, day, t, t, r))
    assert not worker.risk_status(day, noon)["halted"]
    assert "end of the trading day" in worker.risk_status(day, noon.replace(hour=22, minute=30))["why"]
    ins("a", 2.0, 1); ins("b", 1.2, 2)
    assert "profit target" in worker.risk_status(day, noon)["why"]
    db.q("DELETE FROM signals"); ins("a", -1.0, 1); ins("b", -0.5, 2)
    assert "in a row" in worker.risk_status(day, noon)["why"]
    db.q("DELETE FROM signals"); ins("a", 2.5, 1); ins("b", -1.0, 2); ins("c", 0.4, 3); ins("d", -1.0, 4)
    rs = worker.risk_status(day, noon)
    assert "gave back" in rs["why"] and rs["peak_r"] == 2.5
    db.q("DELETE FROM signals")
    # an open trade with TP1 already hit, and an order that never filled
    t0 = int(noon.timestamp())
    for i, st, hit in (("o", "open", 1), ("p", "pending", 0)):
        db.q("INSERT INTO signals (id, day, created_at, filled_at, name, side, order_type, status, entry, sl, tp1, tp2, tp3, tp_hit, notified) "
             "VALUES (%s,%s,%s,%s,'x','BUY','market',%s,4000,3990,4010,4020,4030,%s,'open:1')", (i, day, t0, t0 if st == "open" else None, st, hit))
    db.set_state("live_tick", {"bid": 4015.0, "ask": 4015.5, "time": int(__import__("time").time())})
    worker.manage_day("GOLD", noon.replace(hour=23, minute=20))
    assert any("30 min" in (s or "") for s, _ in sent)
    worker.manage_day("GOLD", noon.replace(hour=23, minute=46))
    rows = {r["id"]: r for r in db.q("SELECT id, status, r, closed_at FROM signals")}
    assert rows["p"]["status"] == "expired" and rows["o"]["status"] == "timeout"
    assert rows["o"]["r"] == round((1 + 1.5 + 1.5) / 3 - 0.05, 2) and rows["o"]["closed_at"] > 1.7e9
    summaries = [t for s, t in sent if s and s.startswith("GOLD day summary")]
    assert len(summaries) == 1 and "1 trades: 1 won" in summaries[0]
    worker.manage_day("GOLD", noon.replace(hour=23, minute=55))
    assert len([1 for s, _ in sent if s and s.startswith("GOLD day summary")]) == 1     # only once
    os.environ.pop("DAY_END")


def test_new_features():
    """Telegram journal buttons/commands, CFTC parsing, SMT divergence, health check, live-vs-backtest pause,
    demo-only auto-trading guard."""
    import tempfile, types, time as _time
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/n.db", DATABASE_URL="", TELEGRAM_BOT_TOKEN="1:x", TELEGRAM_CHAT_ID="42",
                      AUTO_TRADE="1")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.notify as notify, app.inbox as inbox
    migrate.main()
    sent = []
    notify.send = lambda text, subject=None, **kw: sent.append(text) or {}
    db.q("INSERT INTO signals (id, day, created_at, name, side, order_type, status, entry, sl, r) "
         "VALUES ('S1','2026-12-14',1,'x','BUY','market','won',4000,3990,1.5)")
    updates = {"result": [
        {"update_id": 5, "callback_query": {"id": "c", "data": "took:S1", "from": {"id": 42}, "message": {"chat": {"id": 42}}}},
        {"update_id": 6, "message": {"chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "4001 0.3"}},
        {"update_id": 7, "message": {"chat": {"id": 999, "type": "private"}, "from": {"id": 999}, "text": "/pause"}},  # stranger
        {"update_id": 8, "message": {"chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/balance 25,000"}},
        # you add the bot to a group -> registered; someone else adding it elsewhere -> ignored
        {"update_id": 9, "my_chat_member": {"chat": {"id": -100, "type": "supergroup", "title": "Gold group"}, "from": {"id": 42},
                                            "new_chat_member": {"status": "member"}}},
        {"update_id": 10, "my_chat_member": {"chat": {"id": -200, "type": "group", "title": "Other"}, "from": {"id": 7},
                                             "new_chat_member": {"status": "member"}}},
        {"update_id": 11, "message": {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 7}, "text": "/pause@GoldAiProBot"}},
        {"update_id": 12, "message": {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 7}, "text": "/status@GoldAiProBot"}}]}
    calls, msgs = [], []
    def fake_api(method, payload):
        calls.append(method)
        if method == "sendMessage":
            msgs.append((str(payload["chat_id"]), payload["text"], "reply_markup" in payload))
        return updates if method == "getUpdates" else {}
    notify.tg_api = fake_api
    assert inbox.poll() == 6
    row = db.q("SELECT taken, my_entry, my_lots FROM signals WHERE id='S1'")[0]
    assert row == {"taken": "yes", "my_entry": 4001.0, "my_lots": 0.3}
    assert not db.get_state("kill_switch") and inbox.account() == 25000 and db.get_state("tg_offset") == 12
    assert [g["id"] for g in db.get_state("tg_groups")] == [-100] and notify.groups() == ["-100"]
    assert db.get_state("tg_groups")[0]["welcomed"] and any(c == "-100" and "Gold AI Pro connected" in t for c, t, _ in msgs)
    assert any(c == "-100" and "Only the owner" in t for c, t, _ in msgs) and any(c == "-100" and "Today:" in t for c, t, _ in msgs)
    msgs.clear()
    notify._telegram("s", "signal text", [[("✅ I took it", "took:S1")]], False, "short signal")
    assert msgs == [("42", "signal text", True), ("-100", "short signal", False)]     # buttons only in your chat
    msgs.clear(); notify._telegram("s", "GOLD 08:00 check: no trade")
    assert msgs == [("42", "GOLD 08:00 check: no trade", False)]                     # status never goes to the group
    msgs.clear(); notify._telegram("s", "private", None, True); assert msgs == [("42", "private", False)]
    from app.messages import group_signal_text
    g = group_signal_text({"side": "SELL", "order_type": "limit", "entry": 3630.53, "sl": 3640.81, "tp1": 3620.2, "tp2": 3610.0,
                           "tp3": 3599.7, "expires_at": 1797450000, "quality": 70}, "red alert")
    assert len(g.splitlines()) == 5 and g.startswith("🚨🚨🚨 RED ALERT: 🔴 SELL LIMIT GOLD at 3630.53")
    j = inbox.journal_stats()
    assert j["taken"] == 1 and j["total_r"] == 1.4                           # filled $1 worse = -0.1R
    # CFTC
    from app.cot import parse
    rows = [{"report_date_as_yyyy_mm_dd": f"2026-{1 + i // 4:02d}-{1 + 7 * (i % 4):02d}T00:00:00.000",
             "m_money_positions_long_all": str(200000 + 1000 * i), "m_money_positions_short_all": "50000",
             "open_interest_all": "500000"} for i in range(40)]
    c = parse(rows)
    assert c["net"] == 189000 and c["change"] == 1000 and c["pctile"] == 100.0
    from app.engine.setups import _positioning
    assert _positioning(c, 1)[0] is False and _positioning(c, -1)[0] is True
    # SMT: gold makes a lower low, silver does not
    from app.engine.analysis import smt_view
    idx = pd.date_range("2026-12-01", periods=24, freq="1h", tz="UTC")
    g = pd.DataFrame({"High": 4010.0, "Low": 4000.0, "Close": 4005.0}, index=idx); g.iloc[-2, 1] = 3990
    sv = pd.DataFrame({"High": 51.0, "Low": 50.0, "Close": 50.5}, index=idx)
    assert smt_view(g, {"SILVER": sv})["dir"] == "up"
    # health
    from app.health import problems, gold_is_open
    from datetime import datetime as _dt
    now = _time.time()
    fail = [{"status": "completed", "conclusion": "failure", "updated_at": "2026-12-14T10:00:00Z"}] * 3
    assert any("failed" in p for p in problems(fail, {}, now, market_open=True))
    ok = [{"status": "completed", "conclusion": "success",
           "updated_at": _dt.fromtimestamp(now - 300, timezone.utc).isoformat().replace("+00:00", "Z")}]
    assert problems(ok, {"health": {"candle": now - 600}}, now) == []
    assert "minutes old" in problems(ok, {"health": {"candle": now - 3600}}, now)[0]
    assert not gold_is_open(_dt(2026, 12, 12, 12, tzinfo=timezone.utc)) and gold_is_open(_dt(2026, 12, 14, 12, tzinfo=timezone.utc))
    # live results far below the backtest -> paused
    from app.engine.learn import setup_report
    live = [{"setup": "SMC pullback", "r": -1.0}] * 10 + [{"setup": "SMC pullback", "r": 1.0}] * 6
    bt = [{"setup": "SMC pullback", "r": 1.0}] * 12 + [{"setup": "SMC pullback", "r": -1.0}] * 8
    rep = setup_report(live, bt)
    assert rep["SMC pullback"]["paused"] and "below backtest" in rep["SMC pullback"]["why"]
    # auto-trading: refuses a real-money account, places 3 orders on demo
    import app.autotrade as at
    db.set_state("data_source", "mt5")
    orders = []
    fake = types.SimpleNamespace(ACCOUNT_TRADE_MODE_DEMO=0, ACCOUNT_TRADE_MODE_REAL=2, ORDER_FILLING_IOC=1, ORDER_FILLING_RETURN=2,
                                 TRADE_ACTION_DEAL=1, TRADE_ACTION_PENDING=5, ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1,
                                 ORDER_TYPE_BUY_LIMIT=2, ORDER_TYPE_SELL_LIMIT=3, ORDER_TIME_SPECIFIED=2,
                                 symbol_info=lambda s: types.SimpleNamespace(volume_step=0.01, volume_min=0.01, digits=2),
                                 symbol_info_tick=lambda s: types.SimpleNamespace(ask=4000.5, bid=4000.0),
                                 order_send=lambda r: orders.append(r) or types.SimpleNamespace(retcode=10009))
    sys.modules["MetaTrader5"] = fake
    rec = {"id": "S9", "side": "BUY", "lots": 0.9, "sl": 3990, "tp1": 4010, "tp2": 4020, "tp3": 4030, "entry": 4000,
           "order_type": "market", "expires_at": 0}
    fake.account_info = lambda: types.SimpleNamespace(trade_mode=2)
    assert at.on_signal(rec) == [] and not orders and any("refused" in x for x in sent)
    fake.account_info = lambda: types.SimpleNamespace(trade_mode=0)
    assert at.on_signal(rec) == [10009] * 3 and [o["volume"] for o in orders] == [0.3] * 3 and orders[2]["tp"] == 4030
    del sys.modules["MetaTrader5"]
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "AUTO_TRADE"):
        os.environ.pop(k)


def test_fast_engine():
    """Live candles from price updates, delayed history merged without wiping them, PC/GitHub hand-over."""
    import tempfile, time as _time
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/f.db", DATABASE_URL="")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.live_candles as lc, app.statefile as sf, app.sync as sync
    migrate.main()
    now = int(_time.time()); t0 = now - now % 60
    for i, px in enumerate((4000.0, 4003.0, 3998.5, 4001.0)):
        assert lc.update("XAUUSD", {"bid": px, "ask": px + 0.5, "time": t0 + 5 + i})
    m1 = db.candles_df("XAUUSD", "M1", 1).iloc[-1]
    assert (m1.Open, m1.High, m1.Low, m1.Close) == (4000.0, 4003.0, 3998.5, 4001.0) and lc.active()
    assert not lc.update("XAUUSD", {"bid": 1.0, "time": now - 3600})          # stale quote ignored
    m5s = t0 - t0 % 300
    lc.merge_history("XAUUSD", "M5", [(m5s, 3999.0, 4002.0, 3995.0, 3996.0, 10),          # delayed source, same candle
                                       (m5s - 3600, 3990.0, 3991.0, 3989.0, 3990.5, 5)], now=now)
    m5 = db.candles_df("XAUUSD", "M5", 5)
    last = m5.iloc[-1]
    assert (last.Open, last.High, last.Low, last.Close) == (3999.0, 4003.0, 3995.0, 4001.0)   # live close kept
    assert m5.Close.iloc[0] == 3990.5
    db.q("INSERT INTO signals (id, day, created_at, name, side, order_type, status) VALUES ('A','d',1,'x','BUY','market','open')")
    doc = sf.dump()
    db.q("UPDATE signals SET status='won' WHERE id='A'")
    sf.load(doc); assert db.q("SELECT status FROM signals")[0]["status"] == "won"           # backup never overwrites
    sf.load(doc, overwrite=True); assert db.q("SELECT status FROM signals")[0]["status"] == "open"
    assert sync.pc_alive({"pc_engine": {"heartbeat": now - 60}}) and not sync.pc_alive({"pc_engine": {"heartbeat": now - 3600}})
    assert not sync.enabled()


def test_red_alert_after_daily_cap():
    import tempfile
    from datetime import datetime, timezone, timedelta
    os.environ.update(GOLD_DB_PATH=tempfile.mkdtemp() + "/ra.db", DATABASE_URL="")
    for m in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[m]
    import app.migrate as migrate, app.db as db, app.worker as worker
    migrate.main()
    sent = []
    worker.notify.send = lambda text, subject=None, **kw: sent.append((subject, text)) or {}
    now = datetime(2026, 12, 14, 15, 0, tzinfo=timezone(timedelta(hours=4))); day = "2026-12-14"
    for i in range(5):
        db.q("INSERT INTO signals (id, day, created_at, name, side, order_type, status, source) "
             "VALUES (%s,%s,%s,'x','BUY','market','won','slot')", (f"{day}-{i}", day, int(now.timestamp()) - 20000 + i))
    worker.market_open = lambda sym, ts: True
    sig = dict(name="x", setup="SMC pullback", side="BUY", order_type="market", timeframe="M15", entry=4000.0, entry_low=3999.0,
               entry_high=4001.0, sl=3990.0, tp=4030.0, tp1=4010.0, tp2=4020.0, tp3=4030.0, rr=3.0, lots=0.1, confidence=5,
               quality=88, grade="A", confirmations=[], regime="trend", why="test", trend="up", invalidation="none",
               invalid_level=None, expires_h=2, measured="-", model_prob=None)
    worker.best_signal = lambda sym, nl, q: (dict(sig, quality=88, grade="A") if q >= 85 else None, "")
    worker.current_analysis = lambda sym, ts: (None, None)
    worker.scan_opportunity("XAUUSD", now)
    assert len(sent) == 1 and sent[0][0].startswith("🚨🚨🚨 RED ALERT") and "EXCEPTIONAL SETUP" in sent[0][1]
    worker.scan_opportunity("XAUUSD", now + timedelta(hours=3))
    worker.scan_opportunity("XAUUSD", now + timedelta(hours=6))
    assert len(sent) == 2                                                 # at most 2 red alerts a day
    worker.best_signal = lambda sym, nl, q: (dict(sig, quality=80, grade="B"), "")
    db.q("DELETE FROM signals WHERE source='red alert'")
    worker.scan_opportunity("XAUUSD", now + timedelta(hours=1))
    assert len(sent) == 2                                                 # grade B is not enough after the cap

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("pass", name)
