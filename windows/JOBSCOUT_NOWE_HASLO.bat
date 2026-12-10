@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Serwer zapyta dwa razy o NOWE haslo do strony JobScout. Podczas pisania nic nie widac, to normalne.
ssh -t root@%VPS% "jobscout-cli set-password && systemctl restart jobscout && systemctl is-active jobscout"
echo.
echo Gotowe, jesli wyzej jest "Password saved." i "active".
pause
