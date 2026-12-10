@echo off
set /p VPS=<"%~dp0server.txt"
chcp 65001 >nul
set "DIR=%USERPROFILE%\Desktop\jobscout-vps"
echo Wysylam JobScout na serwer...
scp "%DIR%\install.sh" root@%VPS%:/root/jobscout-install.sh
if errorlevel 1 goto blad
scp "%DIR%\JobScout-src.zip" root@%VPS%:/root/
if errorlevel 1 goto blad
if exist "%DIR%\jobscout-cv.zip" (
  scp "%DIR%\jobscout-cv.zip" root@%VPS%:/root/
  if errorlevel 1 goto blad
)
echo.
echo Instaluje / aktualizuje JobScout (WaBotEve dziala dalej bez zmian)...
ssh -t root@%VPS% "bash /root/jobscout-install.sh"
echo.
echo Koniec. Skopiuj ostatnie linijki z tego okna, jesli cos nie gra.
pause
exit /b 0
:blad
echo.
echo Wysylanie nie powiodlo sie. Skopiuj to okno, zeby zobaczyc blad.
pause
exit /b 1
