@echo off
rem ===== NERP network server - several PCs work on one database =====
rem Run this on ONE computer (the server). The other PCs open the address shown below
rem in their browser. Logon is always on. Close this window (or press Ctrl+C) to stop.
rem HTTPS: put server.crt and server.key (PEM) into the data folder - then the traffic is encrypted.
cd /d "%~dp0.."
set CERT=
if exist "data\server.crt" if exist "data\server.key" set CERT=--cert data\server.crt --key data\server.key
where python >nul 2>nul && (python run.py --server --port 8443 %CERT% %* & pause & exit /b 0)
where py >nul 2>nul && (py -3 run.py --server --port 8443 %CERT% %* & pause & exit /b 0)
echo.
echo  Python was not found on this computer.
echo  Install Python 3 from python.org and tick "Add python.exe to PATH".
echo.
pause
