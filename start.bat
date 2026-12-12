@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.bat first. & pause & exit /b 1)
echo Starting Gold AI Pro. Keep this window open. The website opens by itself.
.venv\Scripts\python -m app.main
echo.
echo The program stopped. Read any error above.
pause
