# Run Gold AI Pro in the cloud (24/7, works with your PC and iPhone switched off)

You need: a small Linux server (about US$5-7 a month) and Telegram for instant alerts. Allow about 30 minutes.
Prices come from Yahoo Finance by default: free, no account, about 10 minutes delayed (gold futures, GC=F).
A broker feed (OANDA) is optional and can be added later for real-time prices.

## 1. Optional, later: real-time prices with an OANDA practice account (free)
1. Sign up for a **practice / demo** account at oanda.com (availability depends on your country;
   skip this whole step to use Yahoo).
2. In the account area open **Manage API Access** and generate a token.
3. Note your **account ID** (looks like `101-004-1234567-001`), then set `DATA_SOURCE=oanda` in `.env`.
The app only *reads* prices with this token. It contains no code that places orders.

## 2. Telegram alerts
1. In Telegram message **@BotFather**, send `/newbot`, copy the token.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates`
   and copy `chat` > `id`.

## 3. Create the server
Any provider works (Hetzner, DigitalOcean, Vultr, AWS Lightsail). Choose **Ubuntu 24.04**, the smallest plan
with at least 1 GB RAM, and note its public IP address, e.g. `203.0.113.25`.

## 4. Install and start (copy-paste on the server)
```bash
curl -fsSL https://get.docker.com | sh
# upload this folder to the server first, e.g. from your PC:  scp -r gold-ai-pro root@203.0.113.25:/root/
cd /root/gold-ai-pro
cp .env.example .env
nano .env        # fill in the values listed below, then Ctrl+O, Enter, Ctrl+X
docker compose -f docker-compose.cloud.yml up -d --build
```
Values to set in `.env`:
```
DATA_SOURCE=yahoo
TELEGRAM_BOT_TOKEN=...     TELEGRAM_CHAT_ID=...
DASH_PASSWORD=a-long-password-you-will-remember
POSTGRES_PASSWORD=another-long-random-password
DOMAIN=203-0-113-25.sslip.io      # your IP with dashes + .sslip.io (free), or your own domain
```
Caddy gets a free HTTPS certificate for that address automatically.

## 5. Open it everywhere
- **iPhone:** Safari > `https://203-0-113-25.sslip.io` > sign in > Share > **Add to Home Screen**.
- **PC:** Chrome or Edge > same address > sign in > the **Install app** icon in the address bar.
- **Telegram:** signals arrive on their own; press "Send test alert" on the dashboard to check.
All devices see the same signals, because everything lives on the server.

## Day to day
- Update: upload the new folder, then `docker compose -f docker-compose.cloud.yml up -d --build`
- Logs: `docker compose -f docker-compose.cloud.yml logs -f app`
- Engine backtest: `docker compose -f docker-compose.cloud.yml exec app python -m app.backtest --engine --days 120`
- Stop: `docker compose -f docker-compose.cloud.yml down` (data is kept)

Paper trade and forward test first. No platform can guarantee accuracy or profits.
