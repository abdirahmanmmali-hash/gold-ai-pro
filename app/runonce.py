"""One scheduled run for GitHub Actions (no server needed).
Each run: download Yahoo data, restore saved signals and state from state/state.json, run the scheduled
checks / opportunity scan / tracking / news alerts, send Telegram or email, save state, and export the
dashboard to docs/ (served by GitHub Pages).   python -m app.runonce"""
import json, os, pathlib, shutil, sys, tempfile, time, traceback
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "state.json"          # signals and small state: changes only when something happens
LEARN = ROOT / "state" / "learning.json"       # daily backtest, measured stats, model: changes once a day
LEARN_KEYS = {"backtest_trades", "engine_backtest", "model"}
DOCS = ROOT / "docs"
SKIP_STATE = {"analysis", "live_tick", "worker_heartbeat", "sessions", "last_error", "spot_basis"}
os.environ.setdefault("GOLD_DB_PATH", str(pathlib.Path(tempfile.mkdtemp()) / "gold.db"))
os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("DATA_SOURCE", "yahoo")

from app import config, db, migrate, api, news_feed            # noqa: E402  (env must be set first)
from app import worker                                          # noqa: E402
from app.collector import collect_once, collect_macro           # noqa: E402

def restore():
    if LEARN.exists():
        for k, v in (json.loads(LEARN.read_text() or "{}")).items():
            db.set_state(k, v)
    if not STATE.exists():
        return 0
    s = json.loads(STATE.read_text() or "{}")
    for row in s.get("signals", []):
        cols = list(row)
        db.q(f"INSERT INTO signals ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) ON CONFLICT (id) DO NOTHING",
             [row[c] for c in cols])
    for k, v in s.get("state", {}).items():
        db.set_state(k, v)
    for e in s.get("calendar", []):
        cols = list(e)
        db.q(f"INSERT INTO calendar_events ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) ON CONFLICT (value_id) DO NOTHING",
             [e[c] for c in cols])
    return len(s.get("signals", []))

def save():
    now = int(time.time())
    state = {}
    old_day = datetime.fromtimestamp(now - 3 * 86400, timezone.utc).strftime("%Y-%m-%d")
    for r in db.q("SELECT key, value FROM app_state"):
        k = r["key"]
        if k in SKIP_STATE or k in LEARN_KEYS or (k.split(":")[0] in ("slot", "dayend", "daywarn", "dayhalt", "brief") and k.split(":")[1][:10] < old_day):
            continue                                  # transient, or old scheduled-check markers
        state[k] = json.loads(r["value"])
    out = {"signals": db.q("SELECT * FROM signals ORDER BY created_at DESC LIMIT 400"),
           "state": state,
           "calendar": [{k: v for k, v in e.items() if k != "imported_at"}            # stable between runs
                        for e in db.q("SELECT * FROM calendar_events WHERE ts >= %s ORDER BY value_id", (now - 2 * 86400,))]}
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(out, default=float, indent=0, sort_keys=True))

def save_learning():
    learn = {k: db.get_state(k) for k in LEARN_KEYS if db.get_state(k) is not None}
    if "backtest_trades" in learn:
        learn["backtest_trades"] = learn["backtest_trades"][-600:]
    LEARN.parent.mkdir(exist_ok=True)
    LEARN.write_text(json.dumps(learn, default=float, separators=(",", ":"), sort_keys=True))

def export():
    """Static dashboard for GitHub Pages."""
    DOCS.mkdir(exist_ok=True)
    b = api.dashboard_bundle("M15")
    b["health"]["exported_at"] = int(time.time())
    b["health"]["static"] = True
    (DOCS / "data.json").write_text(json.dumps(b, default=float, separators=(",", ":")))
    html = (ROOT / "dashboard" / "index.html").read_text()
    html = html.replace('href="/manifest.json"', 'href="manifest.json"').replace('href="/icon-180.png"', 'href="icon-180.png"')
    static = '''<script>
window.GOLD_STATIC = {
  test: "Alerts are sent by GitHub every 5 minutes. To test Telegram: GitHub > Actions > Test alert > Run workflow.",
  kill: "To halt new signals: GitHub > Settings > Secrets and variables > Actions > Variables > New variable KILL_SWITCH = 1 (delete it to resume)."
};
window.GOLD_SOURCE = () => fetch("data.json?t=" + Date.now(), {cache: "no-store"}).then(r => { if (!r.ok) throw new Error("data.json " + r.status); return r.json(); })
  .then(d => { const age = Date.now() / 1000 - (d.health.exported_at || 0);
    d.health.worker_alive = age < 45 * 60;
    if (age > 25 * 60) d.health.last_error = "Last update " + Math.round(age / 60) + " min ago. GitHub runs every 5 minutes on weekdays; check the Actions tab if this keeps growing.";
    return d; });
</script>
'''
    i = html.rindex("<script>")
    html = html[:i] + static + html[i:]
    (DOCS / "index.html").write_text(html)
    for f in ("icon-180.png", "icon-192.png", "icon-512.png"):
        shutil.copy(ROOT / "dashboard" / f, DOCS / f)
    (DOCS / "manifest.json").write_text(json.dumps({
        "name": "Gold AI Pro", "short_name": "Gold AI", "start_url": "./", "scope": "./", "display": "standalone",
        "background_color": "#07090c", "theme_color": "#07090c",
        "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}]}))
    (DOCS / ".nojekyll").write_text("")

def main(retrain=True):
    t0 = time.time()
    migrate.main()
    print(f"[run] restored {restore()} signals")
    db.set_state("kill_switch", (os.getenv("KILL_SWITCH") or "").strip().lower() in ("1", "true", "yes", "on"))
    try:
        reader = worker.make_reader()
        db.set_state("data_source", reader.kind)
        tk = reader.tick()
        if tk:
            db.set_state("live_tick", tk)
            print(f"[spot] live XAU/USD {tk['bid']:.2f}/{tk['ask']:.2f} from {tk.get('source', reader.kind)}")
        if hasattr(reader, "basis"):
            print(f"[spot] futures-to-spot shift {reader.basis():+.2f}")
        collect_once(reader)
        collect_macro()
        try: print(f"[news] {news_feed.import_feed()} calendar events")
        except Exception as e: print("[news] feed unavailable:", e)
        now_local = datetime.now().astimezone()
        from app import inbox, cot, briefing
        print(f"[telegram] {inbox.poll()} button presses / commands handled")
        cot.refresh()
        briefing.morning_brief(reader.symbol, now_local)
        worker.run_slots(reader.symbol, now_local)
        worker.scan_opportunity(reader.symbol, now_local)
        worker.track_all(reader.symbol)
        worker.manage_day(reader.symbol, now_local)
        worker.news_heads_up(int(time.time()))
        briefing.weekly_report(now_local)
        m5 = db.candles_df(reader.symbol, "M5", 1)
        db.set_state("health", {"run": int(time.time()), "candle": int(m5.index[-1].timestamp()) if len(m5) else None,
                                "price": round(float(m5.Close.iloc[-1]), 2) if len(m5) else None})
        if retrain and db.get_state("retrained_on") != datetime.now(timezone.utc).strftime("%Y-%m-%d"):
            db.set_state("retrained_on", datetime.now(timezone.utc).strftime("%Y-%m-%d"))
            try:
                from app.backtest import run_engine
                run_engine(days=60, min_quality=config.MIN_QUALITY, quiet=True)
                save_learning()
                print("[learn] daily engine backtest done")
            except Exception as e:
                print("[learn] skipped:", e)
        if not db.get_state("analysis"):
            a, _ = worker.current_analysis(reader.symbol, int(time.time()))
            if a: worker.publish_analysis(a, None)
        db.set_state("last_error", "")
    except Exception as e:
        traceback.print_exc()
        db.set_state("last_error", f"{type(e).__name__}: {e}"[:300])
    db.set_state("worker_heartbeat", int(time.time()))
    save()
    export()
    print(f"[run] done in {time.time() - t0:.0f}s")

if __name__ == "__main__":
    main(retrain="--no-retrain" not in sys.argv)
