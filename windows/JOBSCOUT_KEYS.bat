@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Save free API keys on the server. Leave a line empty to skip that site.
echo   Adzuna: https://developer.adzuna.com
echo   Jooble: https://jooble.org/api/about (the key comes by e-mail)
echo.
set K1=
set K2=
set K3=
set /p K1=Adzuna app id: 
set /p K2=Adzuna app key: 
set /p K3=Jooble key: 
if not "%K1%"=="" ssh root@%VPS% "jobscout-cli set-key adzuna %K1% %K2%"
if not "%K3%"=="" ssh root@%VPS% "jobscout-cli set-key jooble %K3%"
ssh root@%VPS% "systemctl restart jobscout"
echo.
echo If it says "key saved", that site is on. Its first scan starts within a minute.
pause
