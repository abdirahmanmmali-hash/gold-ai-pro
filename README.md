# Gold AI Pro: AI gold signals platform (XAUUSD)

**Fast engine:** see PC-FAST-ENGINE.md to run real-time on your Windows PC with GitHub as the backup.

**Three ways to run it:**
1. **GitHub (free, no server, no card):** see **GITHUB-SETUP.md**. Every 15 minutes, Telegram alerts, dashboard web page.
2. **Your own cloud server (every 5 minutes, login, kill switch button):** see **DEPLOY-CLOUD.md**.
3. **Your Windows PC:** `setup.bat`, then `start.bat` (PC must stay on).

Collects gold prices, creates 3-5 signals a day, tracks each one against real candles, and alerts you by
**Gmail, Telegram and/or phone push (ntfy)**. Everything shows on one private website at http://127.0.0.1:8000.
It never places orders (a test fails if any trading call appears in the code).

Educational tool, not financial advice. The rules are unproven until you backtest them. Demo / paper trade only.

## Install on your Windows PC (10 minutes)
1. Install **Python 3.11** from python.org (tick "Add Python to PATH").
2. Double-click **setup.bat**. No database install is needed (it uses a built-in SQLite file).
3. Open **.env** in Notepad and set up alerts (below).
4. Double-click **start.bat**. The website opens by itself. Keep that window open.
5. Optional: double-click **autostart-on-login.bat** so it starts whenever you log in.
The PC must be on and awake for alerts. Turn off sleep in Windows power settings.

## Use it on your iPhone (Safari), even away from home
Your PC runs the program, so the PC must be on, awake and online. Your phone only views it.
**Simplest for alerts:** the ntfy app already pushes every signal to your iPhone anywhere. The steps below are for opening the chart and history.

1. In `.env` set `DASH_HOST=0.0.0.0` and a long `DASH_PASSWORD` (8+ characters). The program refuses to start in phone mode without one.
2. **At home (same Wi-Fi):** run start.bat. The window prints an address like `http://192.168.1.20:8000`. Open it in Safari, log in with user `gold` and your password. If Windows asks about the firewall, allow Private networks.
3. **Away from home (private and free): Tailscale.** Install Tailscale on the PC (tailscale.com) and the Tailscale app on your iPhone, sign in to the same account, and keep it connected. Run start.bat; the window prints a `100.x.x.x` address. Open it in Safari from anywhere. Nothing is exposed to the public internet.
4. **Install it as an app:** in Safari tap Share, then "Add to Home Screen". It opens full screen with a gold icon.
Do not forward port 8000 on your router. Plain http is fine inside Tailscale because the connection is already encrypted.

## If the website does not open
- Keep the **start.bat** window open. It prints the address (usually http://127.0.0.1:8000, or 8001 if busy).
- If the page says "Downloading price history", wait 1-2 minutes. If it shows a "Data problem" line, read it: usually no internet or Yahoo is temporarily unavailable.
- If setup.bat fails, send me the last lines it printed.
- Run `.venv\Scripts\python tests\test_core.py` to check the install.

## Alerts (set at least one)
- **Phone, easiest:** install the free **ntfy** app, subscribe to a long random name (e.g. `gold-k8x2m9qz4v7`), put the same name in `NTFY_TOPIC`.
- **Gmail:** Google Account > Security > 2-Step Verification > App passwords. Create one, put your address in `GMAIL_USER` and the 16-character code in `GMAIL_APP_PASSWORD`. Mail goes to yourself (or `EMAIL_TO`).
- **Telegram:** message @BotFather, `/newbot`, put the token in `TELEGRAM_BOT_TOKEN`; message your bot once, open `https://api.telegram.org/bot<TOKEN>/getUpdates`, copy chat > id into `TELEGRAM_CHAT_ID`.
Use several at once if you like. Test with **test-alert.bat** or the "Send test alert" button on the website.

## What the platform does
1. **Live market data**: OANDA broker API (cloud), MT5 (Windows) or Yahoo (delayed fallback). Bid/ask, spread, tick volume, M1-D1 candles.
2. **Multi-timeframe analysis**: M1, M5, M15, H1, H4 trend, weighted alignment score.
3. **Smart Money Concepts**: swing structure, BOS and CHOCH, order blocks, fair value gaps, liquidity sweeps, equal highs/lows.
4. **Indicators**: RSI, MACD, EMA 9/20/50/200, session VWAP, ATR, ADX, Bollinger width (same formulas as TA-Lib, no compiler needed).
5. **Market intelligence**: trending / ranging / breakout / reversal detection; poor conditions (wide spread, dead or extreme volatility, news) block signals.
6. **News and macro**: CPI, NFP, FOMC, PPI, retail sales and more from the calendar, with actual-vs-forecast surprise bias; US dollar index (DXY) and 10-year Treasury yield trend.
7. **Signal scoring**: a 0-100 quality score from 13 independent confirmations, graded A-D. It is not a win probability: measured win rates are shown separately.
8. **Risk management**: entry zone, stop beyond structure (never tighter than normal noise), TP1/TP2/TP3 at 1:1/1:2/1:3, lot size from your balance and risk %.
9. **Backtesting and tracking**: `python -m app.backtest --engine --days 120` replays the live engine bar by bar with no look-ahead. Live and backtest win rate, profit factor, expectancy and max drawdown on the dashboard. Retrains daily.
10. **Notifications**: Telegram, Gmail, ntfy push, and the live dashboard (installable on iPhone and PC).
11. **Risk controls**: `DAILY_LOSS_LIMIT_R` (default 3R) and `MAX_OPEN_SIGNALS` (default 3) in `.env`, plus the kill switch on the dashboard.
12. **Robustness verdict**: a strategy "passes" only with in-sample PF >= 1.2, out-of-sample PF >= 1.1, 6/10 positive walk-forward windows, Monte Carlo 95% drawdown <= 20R and 60+ trades.

Learning from results: setups with negative measured expectancy over 30+ trades are paused automatically, and a
small model learns which confirmations actually led to winners. It is only used once it beats the plain base rate
on unseen data, and is always labelled as an estimate.

## The dashboard (black-and-gold trading terminal)
One page, installable on iPhone and PC, with these modules, all fed by the live engine:
Trading desk (13 agents: scanner, analyst, structure, liquidity, macro, news, entry, exit, risk, budget, time machine,
alerts, data desk) · Macro intelligence (DXY, US 10Y yield, CPI, next FOMC, data surprises, event risk) ·
Multi-timeframe charts H4/H1/M15/M5 · Market structure (HH/HL/LH/LL, BOS, CHoCH) · Liquidity map (PDH/PDL, Asian range,
equal highs/lows, sweeps) · Setup analyzer (16 confirmations) · Session clocks and volatility heatmap · News calendar
with pause windows · Strategy blueprints (SMC pullback, liquidity sweep reversal, breakout retest, range reversion,
London breakout) · Backtest robustness (in/out-of-sample, walk-forward, Monte Carlo) · Risk gateway (position sizing,
daily loss limit, max open signals, kill switch that halts new signals) · Signal history and performance.

## What every signal shows
BUY/SELL XAUUSD, entry zone, stop loss, TP1/TP2/TP3, quality score and grade, measured performance of that setup,
risk/reward, timeframe, market trend summary, reason, the list of confirmations for and against, expiry time and
invalidation rules (cancel if TP1 is reached first, if a candle closes beyond the stop, or if not filled in time).
Suggested plan: close 1/3 at each TP and move the stop to entry after TP1. The tracker scores results the same way.

## Run it 24/7 in the cloud
See **DEPLOY-CLOUD.md**: a small Linux server, OANDA practice account, Telegram bot, one command. Works with your PC and iPhone switched off.

## When you get signals
- Scheduled checks at `SIGNAL_SLOTS` (default 08:00, 14:00, 21:00 your PC's time). Each sends the best setup, or says "no clean setup".
- Extra mid-day signals when a strong setup appears that matches the daily trend (every 5 minutes it looks; at least `MIN_GAP_MINUTES` apart).
- Hard cap `MAX_SIGNALS_PER_DAY` (default 5). Quality comes first, so some days you will get fewer than 3.
- Nothing is sent while the market is closed, and signals wait while high-impact USD news is within 30 minutes (needs MT5 calendar).
- Follow-up alerts: entry filled, target hit, stop hit, order expired.

## Live price and news
- With MT5 the price on the website is the live broker bid, refreshed every 5 seconds. With Yahoo it is the latest 5-minute candle (about 10 minutes delayed).
- Real USD economic news comes from MT5's calendar (CalendarBridge) and from a free public calendar feed, refreshed every 30 minutes, so news works without MT5 too.
- You get an alert about 30 minutes before each high-impact USD release, and new signals pause around it.

## Data source: Yahoo Finance (default)
Prices come from Yahoo Finance gold futures (GC=F): free, no account, about 10 minutes delayed. Spot XAUUSD at
your broker can differ by a few dollars, so place orders using your broker's chart and the signal's distances
(stop and targets in dollars from entry). M15 and H1 setups are the most reliable on delayed data; treat M1/M5 timing as approximate.
To switch later: `DATA_SOURCE=oanda` (real-time broker feed, free practice account) or `DATA_SOURCE=mt5` (Windows PC with MT5 open).

## MT5 news calendar (optional)
Copy `mql5/CalendarBridge.mq5` to MT5's `MQL5/Experts` folder (File > Open Data Folder), compile in MetaEditor (F7), drag it onto any chart, and turn on Algo Trading. It only exports news.

## Is it accurate? Test it
After a few days of data: `.venv\Scripts\python -m app.backtest --engine --days 120` (in the cloud: see DEPLOY-CLOUD.md).
It replays the real signal engine on your broker's candles with no look-ahead and costs included, and the results
appear on the dashboard. Then forward test: run alert-only on a demo account for 4-8 weeks and compare the live
numbers with the backtest. No platform can guarantee accuracy or profits.

## Check the code
`python tests/test_core.py` covers timestamps, signals, scheduling, duplicates, daily cap, alerts, trade tracking and the read-only rule.

## Notes
- Optional PostgreSQL: set `DATABASE_URL` and run `docker compose up -d`.
- Keep the website on 127.0.0.1. Do not expose it to the internet without a password.
- The dashboard loads React and the chart library from the internet, so it needs a connection.
