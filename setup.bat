@echo off
cd /d "%~dp0"
echo === Gold AI Pro setup ===
python --version >nul 2>&1 || (echo Python not found. Install Python 3.11 or 3.12 from python.org and tick "Add Python to PATH". & pause & exit /b 1)
python -m venv .venv || goto :err
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
echo Installing MetaTrader5 (optional, only needed for broker data)...
pip install -r requirements-mt5.txt || echo MT5 package not installed. That is OK: the app will use Yahoo data instead.
if not exist .env copy .env.example .env >nul
python -m app.migrate || goto :err
echo.
echo Setup done.
echo 1. Open .env in Notepad and add your Gmail / Telegram / ntfy details.
echo 2. (Optional, best data) open MetaTrader 5 and log into a DEMO account.
echo 3. Double-click start.bat
pause
exit /b 0
:err
echo Setup failed. Read the message above and send it to me.
pause
