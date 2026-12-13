# Fast engine on your Windows PC (real-time, free)

The GitHub version checks gold every 5 minutes. The PC engine reads the live gold price every 5 seconds,
builds its own live candles, tracks your stop-loss and take-profits on live prices and looks for setups every
minute, so alerts arrive within seconds. When the PC is off or asleep, GitHub takes over automatically.

## One-time setup (about 15 minutes)

1. **Install Python**: python.org > Downloads > Python 3.12 for Windows. In the installer tick
   **"Add python.exe to PATH"**, then Install.
2. **Get the app**: on github.com/abdirahmanmmali-hash/gold-ai-pro click the green **Code** button >
   **Download ZIP**. Unzip it to a folder such as `Documents\gold-ai-pro`.
3. **Install**: double-click **setup.bat** in that folder and wait for "Setup done".
4. **Settings**: open the file **.env** in Notepad and fill in:
   - `TELEGRAM_BOT_TOKEN=` your bot token, `TELEGRAM_CHAT_ID=` your chat ID (same as the GitHub secrets)
   - `GITHUB_TOKEN=` a token so the PC and GitHub share signals:
     github.com > your photo > **Settings** > **Developer settings** > **Personal access tokens** >
     **Fine-grained tokens** > **Generate new token**. Name: Gold AI PC. Repository access: **Only select
     repositories** > gold-ai-pro. Permissions > Repository permissions > **Contents: Read and write**.
     Generate, copy the token, paste it after `GITHUB_TOKEN=`.
   - Save the file.
5. **Start**: double-click **start.bat**. Keep the black window open (you can minimise it).
   The dashboard opens at http://localhost:8000.
6. **Start with Windows** (optional): double-click **autostart-on-login.bat** once.
7. **Stop the PC sleeping**: Settings > System > Power & battery > Screen and sleep >
   "When plugged in, put my device to sleep after" > **Never** (the screen may still turn off).

## How the PC and GitHub work together

- PC running: GitHub sees the PC's heartbeat and only refreshes your online dashboard. Alerts come from the PC.
- PC off or asleep for ~10 minutes: GitHub takes over and sends alerts every 5 minutes.
- PC back on: it loads what GitHub did meanwhile and continues.

Never share your tokens with anyone, including me. They only go in the .env file on your PC and in GitHub secrets.
