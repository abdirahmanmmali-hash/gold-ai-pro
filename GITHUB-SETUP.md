# Run Gold AI Pro free on GitHub (no server, no card)

GitHub runs the app every 5 minutes (Sunday to Friday), sends signals to your Telegram bot,
and publishes your dashboard as a web page. Your PC and phone can be off.
Easiest on a PC with Chrome or Edge. About 20 minutes.

You need: your Telegram bot token and your chat ID (you already have them).

## 1. Create a GitHub account
Go to github.com, click **Sign up**, use your email, choose a username and password, confirm the email.
No card is needed.

## 2. Create the repository (the folder that holds the app)
1. Click the **+** at the top right, then **New repository**.
2. Repository name: `gold-ai-pro`
3. Choose **Public**. (Free accounts need Public for the free dashboard page and unlimited run time.
   Your code and signal history are visible; your Telegram token stays secret.)
4. Tick **Add a README file**, then click **Create repository**.

## 3. Upload the app
1. Unzip `gold-ai-pro.zip` on your PC and open the `gold-ai-pro` folder.
2. In your new repository click **Add file**, then **Upload files**.
3. Select **everything inside** the `gold-ai-pro` folder (Ctrl+A) and drag it onto the GitHub page,
   including the `.github` folder.
4. Wait until all files are listed, then click **Commit changes**.
5. Check the repository now shows a `.github` folder. If it doesn't, see "If the .github folder is missing" below.

## 4. Add your Telegram details as secrets
1. In the repository click **Settings**, then **Secrets and variables**, then **Actions**.
2. Click **New repository secret**. Name: `TELEGRAM_BOT_TOKEN`, Secret: your token. Click **Add secret**.
3. Click **New repository secret** again. Name: `TELEGRAM_CHAT_ID`, Secret: your chat ID. Click **Add secret**.

## 5. Turn on the dashboard page
1. Click **Settings**, then **Pages** (left menu).
2. Under **Build and deployment**, set **Source** to **GitHub Actions**.

## 6. Test and start
1. Click the **Actions** tab. If GitHub asks, click **I understand my workflows, go ahead and enable them**.
2. Click **Test alert** on the left, then **Run workflow**, then the green **Run workflow** button.
   Within a minute your Telegram bot should say "Gold AI Pro test: alerts are working."
3. Click **Gold AI Pro** on the left, then **Run workflow**. The first run takes about 2 minutes
   (it downloads history and runs the first backtest).
4. When it shows a green tick, go to **Settings**, then **Pages**: your dashboard address is shown at the top,
   like `https://YOUR-NAME.github.io/gold-ai-pro/`.
5. Open that address on your iPhone in Safari, tap **Share**, then **Add to Home Screen**.
   On PC, use the **Install app** icon in Chrome or Edge.

From now on it runs by itself every 5 minutes while gold is trading.

## Day to day
- **Signals** arrive in Telegram. Scheduled checks at 08:00, 14:00 and 21:00 Dubai time, plus strong setups in between (max 5 a day).
- **Kill switch:** Settings, Secrets and variables, Actions, **Variables** tab, New variable `KILL_SWITCH` = `1`. Delete it to resume.
- **Account size / risk:** add variables `ACCOUNT_BALANCE` (e.g. `5000`) and `RISK_PCT` (e.g. `0.5`).
- **Email as well (optional):** add secrets `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `EMAIL_TO`.
- **Something wrong?** Actions tab: a red X means a run failed. Click it, then the failed step, and send the last lines to Claude.

## Good to know
- GitHub's timer can run a few minutes late, so signals come within about 15-20 minutes of a setup forming.
- Prices are from Yahoo (gold futures, about 10 minutes delayed). Place trades using the signal's distances
  (stop and targets in dollars from entry) on your broker's chart.
- GitHub pauses scheduled runs in repositories with no activity for 60 days. The app saves its signal history
  regularly, which counts as activity, so this normally never happens. If it does, the Actions tab shows a button to re-enable.
- Paper trade first. No system can guarantee results.

## If the .github folder is missing
Some uploads skip folders whose names start with a dot. Create the two files by hand:
1. **Add file**, then **Create new file**. Name: `.github/workflows/gold.yml`
2. Open `.github/workflows/gold.yml` from the zip in Notepad, copy everything, paste it into GitHub, **Commit changes**.
3. Repeat for `.github/workflows/test-alert.yml`.

## Optional: live minute-by-minute prices for the engine (OANDA, free demo)

By default the engine reads Yahoo Finance gold futures, which can lag a few minutes.
For live XAU/USD prices, add a free OANDA demo (practice) account. Nothing is ever traded; the app only reads prices.

1. Open a free **demo** account at oanda.com.
2. In the OANDA hub, open **Manage API Access** and click **Generate** to get your API token.
3. Note your demo account ID (looks like `101-004-1234567-001`).
4. On GitHub, add two repository secrets (Settings > Secrets and variables > Actions):
   - `OANDA_TOKEN` = the API token
   - `OANDA_ACCOUNT` = the account ID
5. The next run switches to OANDA automatically. If OANDA fails, it falls back to Yahoo.

The dashboard's **Live** section shows a real-time TradingView chart either way.

## Telegram buttons and commands

Every signal has two buttons: **✅ I took it** and **❌ Skipped**. After "I took it", send your fill price
(optionally your lots), e.g. `4012.5 0.3`. The app keeps your personal journal from this.

Commands (send them to your bot): `/status`, `/stats`, `/balance 12500`, `/pause`, `/resume`, `/help`.
On GitHub the app reads Telegram every 5 minutes, so replies can take up to ~5 minutes.

## Backup alerts by Gmail (optional, 5 minutes)

1. Turn on 2-Step Verification for your Google account (myaccount.google.com > Security).
2. Open myaccount.google.com/apppasswords, create an app password called "Gold AI", copy the 16 letters.
3. Add three repository secrets: `GMAIL_USER` = your Gmail address, `GMAIL_APP_PASSWORD` = the 16 letters,
   `EMAIL_TO` = where alerts should go (can be the same address).

## Settings you can change (Settings > Secrets and variables > Actions > Variables)

`DAY_END` (default 23:45 Dubai), `DAILY_TARGET_R` (3), `DAILY_LOSS_LIMIT_R` (2), `ACCOUNT_BALANCE`, `RISK_PCT`,
`KILL_SWITCH` (1 = no new signals).

## Health check

The "Health check" workflow runs every hour and messages you if the signal runs fail, stop, or the price data
freezes while gold is trading.
