@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
set "DIR=%USERPROFILE%\Desktop\jobscout-vps"
echo Wysylam JobScout na serwer...
if exist "%DIR%\jobscout-cv.zip" (
  scp "%DIR%\install.sh" "%DIR%\JobScout-src.zip" "%DIR%\jobscout-cv.zip" root@%VPS%:/root/
) else (
  scp "%DIR%\install.sh" "%DIR%\JobScout-src.zip" root@%VPS%:/root/
)
if errorlevel 1 (
  echo.
  echo Wysylanie nie powiodlo sie. Skopiuj to okno, zeby zobaczyc blad.
  pause
  exit /b 1
)
ssh root@%VPS% "mv -f /root/install.sh /root/jobscout-install.sh"
echo.
echo Instaluje / aktualizuje JobScout (WaBotEve dziala dalej bez zmian)...
ssh -t root@%VPS% "bash /root/jobscout-install.sh"
echo.
echo Koniec. Skopiuj ostatnie linijki z tego okna, jesli cos nie gra.
pause
