@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo JobScout status on the server (read only)...
ssh root@%VPS% "systemctl is-active jobscout; jobscout-cli stats; journalctl -u jobscout -n 30 --no-pager" > "%USERPROFILE%\Desktop\jobscout-vps\diagnosis.txt" 2>&1
type "%USERPROFILE%\Desktop\jobscout-vps\diagnosis.txt"
echo.
echo Saved to Desktop\jobscout-vps\diagnosis.txt. Open it if something is wrong.
pause
