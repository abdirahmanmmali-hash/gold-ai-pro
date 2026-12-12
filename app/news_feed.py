"""Free economic calendar (ForexFactory weekly JSON feed). Used when MT5's calendar isn't available.
Feed rows look like: {"title","country","date":"2026-12-12T08:30:00-05:00","impact":"High","forecast","previous"}"""
import json, re, time, urllib.request, zlib
from datetime import datetime, timezone

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
IMPACT = {"high": 3, "medium": 2, "low": 1, "holiday": 0, "non-economic": 0}

def _num(x):
    m = re.search(r"-?\d+(\.\d+)?", str(x or "").replace(",", ""))
    return float(m.group()) if m else None

def parse(items):
    rows = []
    for e in items:
        try:
            ts = int(datetime.fromisoformat(str(e["date"]).replace("Z", "+00:00")).astimezone(timezone.utc).timestamp())
        except (KeyError, ValueError):
            continue
        title, cur = str(e.get("title", "")).strip(), str(e.get("country", "")).upper()
        vid = -(zlib.crc32(f"{cur}|{title}|{ts}".encode()) + 1)      # negative ids never clash with MT5 ids
        rows.append((vid, ts, cur, cur, IMPACT.get(str(e.get("impact", "")).lower(), 0), title,
                     _num(e.get("actual")), _num(e.get("forecast")), _num(e.get("previous"))))
    return rows

def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 GoldAIPro"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))

def import_feed():
    from app import db
    rows = parse(fetch())
    now = int(time.time())
    db.many("""INSERT INTO calendar_events (value_id, ts, country, currency, importance, title,
                                            actual, forecast, previous, imported_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (value_id) DO UPDATE SET ts=EXCLUDED.ts, importance=EXCLUDED.importance,
                 actual=EXCLUDED.actual, forecast=EXCLUDED.forecast, previous=EXCLUDED.previous,
                 imported_at=EXCLUDED.imported_at""", [r + (now,) for r in rows])
    return len(rows)
