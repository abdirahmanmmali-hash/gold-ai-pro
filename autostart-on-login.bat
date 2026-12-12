@echo off
rem Runs Gold AI Pro automatically when you log in to Windows.
schtasks /create /tn "GoldAIPro" /tr "\"%~dp0start.bat\"" /sc onlogon /f
echo Done. To remove: schtasks /delete /tn GoldAIPro /f
pause
