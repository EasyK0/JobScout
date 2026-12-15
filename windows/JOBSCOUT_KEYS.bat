@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
echo Save free API keys on the server. Leave a line empty to skip that site.
echo   Adzuna: https://developer.adzuna.com
echo   Jooble: https://jooble.org/api/about (the key comes by e-mail)
echo   Careerjet: https://www.careerjet.ch/partners (free publisher account, API key in it)
echo   Tavily (LinkedIn + Indeed search): https://app.tavily.com (free, starts with tvly-)
echo.
set K1=
set K2=
set K3=
set K4=
set K5=
set /p K1=Adzuna app id: 
set /p K2=Adzuna app key: 
set /p K3=Jooble key: 
set /p K4=Tavily key: 
set /p K5=Careerjet key: 
if not "%K1%"=="" ssh root@%VPS% "jobscout-cli set-key adzuna %K1% %K2%"
if not "%K3%"=="" ssh root@%VPS% "jobscout-cli set-key jooble %K3%"
if not "%K5%"=="" ssh root@%VPS% "jobscout-cli set-key careerjet %K5%"
if not "%K4%"=="" ssh root@%VPS% "jobscout-cli set-key websearch %K4%"
ssh root@%VPS% "systemctl restart jobscout"
echo.
echo If it says "key saved", that site is on. Its first scan starts within a minute.
pause
