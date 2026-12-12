"""Imports the CSV written by mql5/CalendarBridge.mq5 into calendar_events."""
import csv, io, os, re, time
from datetime import datetime, timedelta, timezone

def parse_ts(raw, offset_hours=0):
    """Accepts server epoch (s or ms), 'YYYY.MM.DD HH:MM[:SS]', 'YYYY-MM-DD HH:MM[:SS]',
    ISO 8601 with T/Z/offset. Naive and epoch values are broker server time -> subtract offset.
    Values carrying an explicit zone (Z or +hh:mm) are already absolute."""
    s = str(raw).strip().strip('"')
    if not s:
        raise ValueError("empty timestamp")
    if re.fullmatch(r"-?\d{9,13}(\.\d+)?", s):
        v = float(s)
        v = v / 1000 if v > 1e11 else v
        return datetime.fromtimestamp(v - offset_hours * 3600, tz=timezone.utc)
    t = s.replace("T", " ")
    zone = None
    m = re.search(r"(Z|[+-]\d{2}:?\d{2})$", t)
    if m:
        zone, t = m.group(1), t[:m.start()].strip()
    t = t.replace(".", "-", 2) if re.match(r"\d{4}\.\d{2}\.\d{2}", t) else t
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(t, fmt)
            break
        except ValueError:
            dt = None
    if dt is None:
        raise ValueError(f"unrecognised timestamp: {raw!r}")
    if zone is None:
        return (dt - timedelta(hours=offset_hours)).replace(tzinfo=timezone.utc)
    if zone == "Z":
        return dt.replace(tzinfo=timezone.utc)
    sign = 1 if zone[0] == "+" else -1
    hh, mm = int(zone[1:3]), int(zone[-2:])
    return (dt - sign * timedelta(hours=hh, minutes=mm)).replace(tzinfo=timezone.utc)

def _num(x):
    try:
        return float(str(x).replace(",", ".")) if str(x).strip() != "" else None
    except ValueError:
        return None

def _decode(b):
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"): return b.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try: return b.decode(enc)
        except UnicodeDecodeError: pass
    return b.decode("latin-1")

def read_rows(path, offset_hours=0):
    rows = []
    reader = csv.DictReader(io.StringIO(_decode(open(path, "rb").read())), delimiter=";")
    for r in reader:
        try:
            rows.append((int(r["value_id"]), int(parse_ts(r["server_epoch"], offset_hours).timestamp()), r["country"],
                         r["currency"], int(r["importance"]), r["title"],
                         _num(r["actual"]), _num(r["forecast"]), _num(r["previous"])))
        except (KeyError, ValueError) as e:
            print("[calendar] skipped row:", e)
    return rows

def import_calendar(path, offset_hours=0):
    from app import db
    if not os.path.exists(path):
        return 0
    now = int(time.time())
    rows = [r + (now,) for r in read_rows(path, offset_hours)]
    db.many("""INSERT INTO calendar_events (value_id, ts, country, currency, importance, title,
                                            actual, forecast, previous, imported_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (value_id) DO UPDATE SET ts=EXCLUDED.ts, importance=EXCLUDED.importance,
                 title=EXCLUDED.title, actual=EXCLUDED.actual, forecast=EXCLUDED.forecast,
                 previous=EXCLUDED.previous, imported_at=EXCLUDED.imported_at""", rows)
    return len(rows)
