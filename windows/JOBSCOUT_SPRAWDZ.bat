@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Stan JobScout na serwerze (tylko odczyt)...
ssh root@%VPS% "systemctl is-active jobscout; jobscout-cli stats; journalctl -u jobscout -n 30 --no-pager" > "%USERPROFILE%\Desktop\jobscout-vps\diagnoza.txt" 2>&1
type "%USERPROFILE%\Desktop\jobscout-vps\diagnoza.txt"
echo.
echo Zapisane w Desktop\jobscout-vps\diagnoza.txt. Otworz go, jesli cos nie dziala.
pause
