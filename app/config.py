import os, pathlib
import re
from dotenv import load_dotenv
load_dotenv()
for _k, _v in list(os.environ.items()):
    if re.search(r"\s#", _v or ""):
        os.environ[_k] = re.split(r"\s+#", _v, 1)[0].strip()   # drop inline notes after a value
    elif (_v or "").lstrip().startswith("#"):
        os.environ[_k] = ""

def _int(k, d): return int(os.getenv(k) or d)
def _flt(k, d): return float(os.getenv(k) or d)

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB_URL = os.getenv("DATABASE_URL", "").strip()            # blank -> SQLite
SQLITE_PATH = os.getenv("GOLD_DB_PATH") or str(ROOT / "data" / "gold.db")
DATA_SOURCE = (os.getenv("DATA_SOURCE") or "yahoo").lower()  # yahoo (default) / auto / oanda / mt5
OANDA_TOKEN = os.getenv("OANDA_TOKEN", "").strip()
OANDA_ACCOUNT = os.getenv("OANDA_ACCOUNT", "").strip()
OANDA_ENV = (os.getenv("OANDA_ENV") or "practice").strip().lower()
OANDA_INSTRUMENT = os.getenv("OANDA_INSTRUMENT") or "XAU_USD"
OANDA_URL = os.getenv("OANDA_URL", "").strip()            # tests only
SYMBOL = os.getenv("SYMBOL") or "XAUUSD"
YAHOO_SYMBOL = os.getenv("YAHOO_SYMBOL") or "GC=F"
SPOT_ADJUST = (os.getenv("SPOT_ADJUST") or "1").strip() not in ("0", "false", "no")   # shift Yahoo futures onto live spot (Swissquote)
MT5_PATH = os.getenv("MT5_PATH") or None
OFFSET_SETTING = os.getenv("BROKER_UTC_OFFSET_HOURS") or "auto"
ACCOUNT = _flt("ACCOUNT_BALANCE", 10000)                 # can be changed from Telegram with /balance 12500
CONTRACT_OZ = _flt("CONTRACT_OZ", 100)                   # ounces per 1.00 lot at your broker (most: 100)
MIN_LOT = _flt("MIN_LOT", 0.01)
LOT_STEP = _flt("LOT_STEP", 0.01)
BRIEF_AT = (os.getenv("BRIEF_AT") or "07:30").strip()    # local time of the morning briefing
REPORT_DAY = _int("REPORT_WEEKDAY", 6)                   # weekly report card: 6 = Sunday (Mon=0)
AUTO_TRADE = (os.getenv("AUTO_TRADE") or "0").strip() in ("1", "true", "yes")   # MT5 DEMO accounts only
AUTO_LOT_SCALE = _flt("AUTO_LOT_SCALE", 1.0)
RISK_PCT = _flt("RISK_PCT", 1.0)

SLOTS = [x.strip() for x in (os.getenv("SIGNAL_SLOTS") or "08:00,14:00,21:00").split(",") if x.strip()]
MAX_PER_DAY = _int("MAX_SIGNALS_PER_DAY", 5)
MIN_GAP_MIN = _int("MIN_GAP_MINUTES", 90)
SLOT_MIN_CONF = _int("SLOT_MIN_CONFIDENCE", 2)
OPP_MIN_CONF = _int("OPPORTUNITY_MIN_CONFIDENCE", 4)
SLOT_WAIT_MIN = 120          # a slot check is dropped if news/market closure delays it this long
SCAN_SECONDS = _int("SCAN_SECONDS", 60)  # how often the opportunity scan runs (PC / server engine)
FAST_SECONDS = 10           # trade tracking and end-of-day checks on live prices
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()   # PC engine: lets it share state with the GitHub backup
GITHUB_REPO = (os.getenv("GITHUB_REPO") or "").strip()   # e.g. abdirahmanmmali-hash/gold-ai-pro
NEWS_BLOCK_MIN = _int("NEWS_BLOCK_MINUTES", 30)

TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TG_GROUPS = os.getenv("TELEGRAM_GROUP_IDS", "").strip()     # optional extra group chats for alerts
GMAIL_USER = os.getenv("GMAIL_USER", "").strip()
GMAIL_PASS = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
EMAIL_TO = os.getenv("EMAIL_TO", "").strip() or GMAIL_USER
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "").strip()

DASH_HOST = (os.getenv("DASH_HOST") or "127.0.0.1").strip()   # 0.0.0.0 = reachable from your phone
DASH_PORT = _int("DASH_PORT", 8000)
TRUST_PROXY = (os.getenv("TRUST_PROXY") or "").strip() in ("1", "true", "yes")   # behind Caddy in the cloud
DASH_USER = (os.getenv("DASH_USER") or "gold").strip()
DASH_PASSWORD = os.getenv("DASH_PASSWORD", "").strip()

CALENDAR_CSV = os.getenv("CALENDAR_CSV") or os.path.join(
    os.getenv("APPDATA", ""), "MetaQuotes", "Terminal", "Common", "Files", "gold_calendar.csv")
TIMEFRAMES = ["M1", "M5", "M15", "H1", "H4", "D1"]
BACKFILL = {"M1": 20000, "M5": 20000, "M15": 15000, "H1": 20000, "H4": 10000, "D1": 5000}
MACRO = {"DXY": "DX-Y.NYB", "US10Y": "^TNX", "SILVER": "SI=F"}      # US dollar index, 10-year Treasury yield (Yahoo, hourly)
MAX_SPREAD = _flt("MAX_SPREAD", 0.80)             # USD; no new signals when the live spread is wider
MIN_QUALITY = _int("MIN_QUALITY", 60)
DAILY_LOSS_R = _flt("DAILY_LOSS_LIMIT_R", 2.0)          # stop issuing signals for the day after losing this many R
# Day trading: every trade is closed by DAY_END (local time), nothing is held overnight.
RED_ALERT_Q = _int("RED_ALERT_QUALITY", 85)               # after the daily cap, only setups this strong get through
RED_ALERT_MAX = _int("RED_ALERT_MAX", 2)                 # ... and at most this many extra per day
DAY_TRADING = (os.getenv("DAY_TRADING") or "1").strip() not in ("0", "false", "no")
DAY_END = (os.getenv("DAY_END") or "23:45").strip()       # local time: close everything, send the day summary
NO_NEW_MIN = _int("NO_NEW_BEFORE_END_MIN", 90)           # no new signals this close to DAY_END
DAILY_TARGET_R = _flt("DAILY_TARGET_R", 3.0)             # done for the day once this much R is banked
MAX_CONSEC_LOSSES = _int("MAX_CONSEC_LOSSES", 2)         # stop for the day after this many losses in a row
GIVEBACK_R = _flt("GIVEBACK_R", 1.5)                      # after reaching +2R, stop if the day falls this far from its best
MAX_OPEN = _int("MAX_OPEN_SIGNALS", 3)                  # max signals pending or open at once             # 0-100; scheduled checks need this, opportunities need +15
LOOP_SECONDS = 30          # full candle refresh (MT5)
TICK_SECONDS = 5           # live price refresh
PENDING_HRS, MAX_HOLD_HRS, COST = 24, 72, 0.5   # COST = USD/oz round trip
