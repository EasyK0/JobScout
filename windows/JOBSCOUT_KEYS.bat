@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Save the free Adzuna API keys on the server (get them at https://developer.adzuna.com).
echo.
set /p K1=App id: 
set /p K2=App key: 
ssh root@%VPS% "jobscout-cli set-key adzuna %K1% %K2% && systemctl restart jobscout"
echo.
echo If it says "key saved", Adzuna is on. Its first scan starts within a minute.
pause
