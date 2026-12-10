@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Save a free API key for a job site on the server.
echo   jooble: get a key at https://jooble.org/api/about (one key)
echo   adzuna: get keys at https://developer.adzuna.com (app id + app key)
echo.
set /p SITE=Site (jooble or adzuna): 
set /p K1=Key (adzuna: app id): 
set "K2="
if /i "%SITE%"=="adzuna" set /p K2=App key: 
ssh root@%VPS% "jobscout-cli set-key %SITE% %K1% %K2% && systemctl restart jobscout"
echo.
echo If it says "key saved", the site is on. Its first scan starts within a minute.
pause
