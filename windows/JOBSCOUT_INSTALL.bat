@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
set "DIR=%USERPROFILE%\Desktop\jobscout-vps"
echo Sending JobScout to the server...
scp "%DIR%\install.sh" root@%VPS%:/root/jobscout-install.sh
if errorlevel 1 goto failed
scp "%DIR%\JobScout-src.zip" root@%VPS%:/root/
if errorlevel 1 goto failed
if exist "%DIR%\jobscout-cv.zip" (
  scp "%DIR%\jobscout-cv.zip" root@%VPS%:/root/
  if errorlevel 1 goto failed
)
echo.
echo Installing / updating JobScout (WaBotEve keeps running unchanged)...
ssh -t root@%VPS% "bash /root/jobscout-install.sh"
echo.
echo Done. If something looks wrong, copy the last lines of this window.
pause
exit /b 0
:failed
echo.
echo Sending failed. Copy this window to see what went wrong.
pause
exit /b 1
